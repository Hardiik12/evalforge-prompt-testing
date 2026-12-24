/**
 * Typed HTTP Client with RFC 7807 error parsing, timeouts, and correlation IDs.
 */

import { ApiError, ProblemDetails } from '../types/common';

const DEFAULT_TIMEOUT_MS = 15000;
const BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api/v1';

export interface RequestOptions extends RequestInit {
  timeoutMs?: number;
  params?: Record<string, string | number | boolean | undefined | null>;
}

export async function request<T>(endpoint: string, options: RequestOptions = {}): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, params, headers = {}, ...customConfig } = options;

  let url = `${BASE_URL}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;

  if (params) {
    const searchParams = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        searchParams.append(key, String(value));
      }
    });
    const queryString = searchParams.toString();
    if (queryString) {
      url += (url.includes('?') ? '&' : '?') + queryString;
    }
  }

  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);

  const defaultHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'application/json',
    'X-Correlation-ID': `web_${Math.random().toString(36).substring(2, 11)}_${Date.now()}`,
  };

  const config: RequestInit = {
    ...customConfig,
    headers: {
      ...defaultHeaders,
      ...(headers as Record<string, string>),
    },
    signal: controller.signal,
  };

  try {
    const response = await fetch(url, config);
    clearTimeout(id);

    // 204 No Content
    if (response.status === 204) {
      return {} as T;
    }

    const contentType = response.headers.get('content-type') || '';
    const isJson = contentType.includes('application/json') || contentType.includes('application/problem+json');

    if (!response.ok) {
      let problem: ProblemDetails;
      if (isJson) {
        try {
          const body = await response.json();
          problem = {
            error_code: body.error_code || `HTTP_${response.status}`,
            message: body.message || body.detail || response.statusText,
            details: body.details,
            remediation: body.remediation,
            correlation_id: body.correlation_id || response.headers.get('X-Correlation-ID') || undefined,
            status_code: response.status,
          };
        } catch {
          problem = {
            error_code: `HTTP_${response.status}`,
            message: response.statusText,
            status_code: response.status,
          };
        }
      } else {
        const text = await response.text();
        problem = {
          error_code: `HTTP_${response.status}`,
          message: text || response.statusText,
          status_code: response.status,
        };
      }
      throw new ApiError(response.status, problem);
    }

    if (isJson) {
      return (await response.json()) as T;
    }

    return (await response.text()) as unknown as T;
  } catch (error: any) {
    clearTimeout(id);
    if (error instanceof ApiError) {
      throw error;
    }
    if (error.name === 'AbortError') {
      throw new ApiError(408, {
        error_code: 'CLIENT_TIMEOUT',
        message: `Request timed out after ${timeoutMs}ms.`,
        remediation: 'Check network connectivity or backend latency.',
      });
    }
    throw new ApiError(0, {
      error_code: 'NETWORK_ERROR',
      message: error.message || 'Unable to connect to EvalForge API backend.',
      remediation: 'Ensure FastAPI server is running on port 8003.',
    });
  }
}

