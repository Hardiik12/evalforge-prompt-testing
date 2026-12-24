import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { request } from '../src/api/client';
import { ApiError } from '../src/types/common';
import { ExecutionsApi } from '../src/api/executions';

describe('API Client & RFC 7807 Error Handling', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it('successfully returns JSON on 200 OK', async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: new Headers({ 'content-type': 'application/json' }),
      json: async () => ({ id: 'exe_123', status: 'COMPLETED' }),
    });

    const res = await request<{ id: string; status: string }>('/executions/exe_123');
    expect(res.id).toBe('exe_123');
    expect(res.status).toBe('COMPLETED');
  });

  it('parses RFC 7807 ProblemDetails on HTTP 409 Conflict', async () => {
    const problemPayload = {
      error_code: 'IDEMPOTENCY_PAYLOAD_CONFLICT',
      message: "Idempotency key 'idemp_key_1' was previously used with a different execution payload.",
      details: {
        idempotency_key: 'idemp_key_1',
        existing_execution_id: 'exe_existing_999',
      },
      remediation: 'Ensure requests using the same idempotency key provide identical configuration parameters.',
      correlation_id: 'corr_test_123',
    };

    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      statusText: 'Conflict',
      headers: new Headers({
        'content-type': 'application/json',
        'X-Correlation-ID': 'corr_test_123',
      }),
      json: async () => problemPayload,
    });

    try {
      await ExecutionsApi.create({
        prompt_version_id: 'pv_1',
        snapshot_id: 'snp_1',
        provider: 'mock',
        model: 'mock-model',
        idempotency_key: 'idemp_key_1',
      });
      expect.fail('Should have thrown ApiError');
    } catch (err: any) {
      expect(err).toBeInstanceOf(ApiError);
      expect(err.status).toBe(409);
      expect(err.problem.error_code).toBe('IDEMPOTENCY_PAYLOAD_CONFLICT');
      expect(err.problem.details?.existing_execution_id).toBe('exe_existing_999');
      expect(err.problem.correlation_id).toBe('corr_test_123');
    }
  });

  it('handles client timeout via AbortController', async () => {
    globalThis.fetch = vi.fn().mockImplementation(() => {
      const err = new Error('The operation was aborted');
      err.name = 'AbortError';
      return Promise.reject(err);
    });

    try {
      await request('/test-timeout', { timeoutMs: 50 });
      expect.fail('Should have thrown timeout error');
    } catch (err: any) {
      expect(err).toBeInstanceOf(ApiError);
      expect(err.status).toBe(408);
      expect(err.problem.error_code).toBe('CLIENT_TIMEOUT');
    }
  });

  it('includes Idempotency-Key header when supplied', async () => {
    let capturedHeaders: Record<string, string> | null = null;

    globalThis.fetch = vi.fn().mockImplementation((url, config) => {
      capturedHeaders = config.headers;
      return Promise.resolve({
        ok: true,
        status: 201,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () => ({ id: 'exe_new_1', status: 'QUEUED' }),
      });
    });

    await ExecutionsApi.create({
      prompt_version_id: 'pv_1',
      snapshot_id: 'snp_1',
      provider: 'mock',
      model: 'mock-model',
      idempotency_key: 'custom-uuid-key-xyz',
    });

    expect(capturedHeaders).not.toBeNull();
    expect(capturedHeaders!['Idempotency-Key']).toBe('custom-uuid-key-xyz');
  });
});
