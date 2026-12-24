import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { useExecutionPolling } from '../src/hooks/useExecutionPolling';
import { ExecutionsApi } from '../src/api/executions';
import { ExecutionRunResponse, ExecutionSummaryResponse } from '../src/types/execution';

describe('useExecutionPolling Hook', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('stops polling when execution reaches a terminal status (COMPLETED)', async () => {
    let callCount = 0;

    const runningRun: ExecutionRunResponse = {
      id: 'exe_poll_1',
      prompt_version_id: 'pv_1',
      snapshot_id: 'snp_1',
      prompt_fingerprint: 'PROMPT_V1:fp',
      dataset_fingerprint: 'DATASET_V1:fp',
      provider: 'mock',
      model: 'mock-model',
      status: 'RUNNING',
      total_cases: 2,
      completed_cases: 1,
      passed_cases: 1,
      failed_cases: 0,
      cancelled_cases: 0,
      total_input_tokens: 10,
      total_output_tokens: 10,
      actual_cost_usd: '0.000000',
      reserved_budget_usd: '0.020000',
      created_at: '2026-11-10T00:00:00Z',
    };

    const completedRun: ExecutionRunResponse = {
      ...runningRun,
      status: 'COMPLETED',
      completed_cases: 2,
      passed_cases: 2,
      reserved_budget_usd: '0.000000',
    };

    vi.spyOn(ExecutionsApi, 'get').mockImplementation(async () => {
      callCount += 1;
      if (callCount === 1) return runningRun;
      return completedRun;
    });

    vi.spyOn(ExecutionsApi, 'getSummary').mockResolvedValue({
      execution_id: 'exe_poll_1',
      status: 'COMPLETED',
      total_cases: 2,
      completed_cases: 2,
      passed_cases: 2,
      failed_cases: 0,
      cancelled_cases: 0,
      pass_rate_percent: 100,
      total_tokens: 20,
      total_input_tokens: 10,
      total_output_tokens: 10,
      estimated_cost_usd: '0.040000',
      actual_cost_usd: '0.000000',
      reserved_budget_usd: '0.000000',
      is_simulated_cost: true,
      latency_ms: { min_ms: 10, max_ms: 20, mean_ms: 15, median_ms: 15, p90_ms: 20, p95_ms: 20, p99_ms: 20 },
      assertions: { total_assertions: 2, passed: 2, failed: 0, pass_rate_percent: 100, by_type: {} },
      failure_breakdown: {},
    });

    const { result } = renderHook(() =>
      useExecutionPolling('exe_poll_1', { intervalMs: 50, enabled: true })
    );

    await waitFor(() => {
      expect(result.current.execution?.status).toBe('COMPLETED');
      expect(result.current.isTerminal).toBe(true);
      expect(result.current.isPolling).toBe(false);
    });

    const finalCount = callCount;
    // Wait a bit to ensure no further polling calls are dispatched
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(callCount).toBe(finalCount);
  });
});

