/**
 * Execution API integration.
 */

import { request } from './client';
import {
  AssertionResultResponse,
  ExecutionCancelResponse,
  ExecutionCaseResultResponse,
  ExecutionRunCreate,
  ExecutionRunResponse,
  ExecutionSummaryResponse,
  ProviderAttemptResponse,
} from '../types/execution';

export const ExecutionsApi = {
  create: (payload: ExecutionRunCreate) => {
    const headers: Record<string, string> = {};
    if (payload.idempotency_key) {
      headers['Idempotency-Key'] = payload.idempotency_key;
    }
    return request<ExecutionRunResponse>('/executions', {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    });
  },

  list: (params?: {
    prompt_version_id?: string;
    snapshot_id?: string;
    status?: string;
    limit?: number;
    offset?: number;
  }) => request<ExecutionRunResponse[]>('/executions', { method: 'GET', params }),

  get: (executionId: string) =>
    request<ExecutionRunResponse>(`/executions/${encodeURIComponent(executionId)}`, {
      method: 'GET',
    }),

  getSummary: (executionId: string) =>
    request<ExecutionSummaryResponse>(`/executions/${encodeURIComponent(executionId)}/summary`, {
      method: 'GET',
    }),

  cancel: (executionId: string) =>
    request<ExecutionCancelResponse>(`/executions/${encodeURIComponent(executionId)}/cancel`, {
      method: 'POST',
    }),

  listCases: (
    executionId: string,
    params?: { status?: string; limit?: number; offset?: number }
  ) =>
    request<ExecutionCaseResultResponse[]>(`/executions/${encodeURIComponent(executionId)}/cases`, {
      method: 'GET',
      params,
    }),

  listAttempts: (executionId: string, caseResultId: string) =>
    request<ProviderAttemptResponse[]>(
      `/executions/${encodeURIComponent(executionId)}/cases/${encodeURIComponent(caseResultId)}/attempts`,
      { method: 'GET' }
    ),

  listAssertions: (executionId: string, caseResultId: string) =>
    request<AssertionResultResponse[]>(
      `/executions/${encodeURIComponent(executionId)}/cases/${encodeURIComponent(caseResultId)}/assertions`,
      { method: 'GET' }
    ),
};

