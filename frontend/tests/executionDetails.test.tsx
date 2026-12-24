import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { ExecutionDetailsPage } from '../src/pages/ExecutionDetailsPage';
import { ExecutionsApi } from '../src/api/executions';
import { ExecutionRunResponse, ExecutionSummaryResponse } from '../src/types/execution';

describe('ExecutionDetailsPage & Cancellation Control', () => {
  const mockRun: ExecutionRunResponse = {
    id: 'exe_details_test_789',
    prompt_version_id: 'ver_sample',
    snapshot_id: 'snp_sample',
    prompt_fingerprint: 'PROMPT_V1:fp_sample',
    dataset_fingerprint: 'DATASET_V1:fp_sample',
    provider: 'mock',
    model: 'mock-model',
    status: 'RUNNING',
    total_cases: 4,
    completed_cases: 2,
    passed_cases: 2,
    failed_cases: 0,
    cancelled_cases: 0,
    total_input_tokens: 100,
    total_output_tokens: 50,
    actual_cost_usd: '0.000300',
    reserved_budget_usd: '0.020000',
    created_at: '2026-11-10T12:00:00Z',
    started_at: '2026-11-10T12:00:01Z',
    execution_config: {
      is_simulated_cost: true,
      pricing_snapshot: {
        provider: 'mock',
        model: 'mock-model',
        currency: 'USD',
        effective_date: '2026-11-10',
        pricing_version: '2026.11.1',
        pricing_source: 'evalforge_official_provider_catalog',
        input_rate_per_1k: '0.001',
        output_rate_per_1k: '0.002',
        is_simulated_cost: true,
      },
    },
  };

  const mockSummary: ExecutionSummaryResponse = {
    execution_id: 'exe_details_test_789',
    status: 'RUNNING',
    total_cases: 4,
    completed_cases: 2,
    passed_cases: 2,
    failed_cases: 0,
    cancelled_cases: 0,
    pass_rate_percent: 100,
    total_tokens: 150,
    total_input_tokens: 100,
    total_output_tokens: 50,
    estimated_cost_usd: '0.040000',
    actual_cost_usd: '0.000300',
    reserved_budget_usd: '0.020000',
    is_simulated_cost: true,
    latency_ms: { min_ms: 10, max_ms: 40, mean_ms: 25, median_ms: 25, p90_ms: 38, p95_ms: 39, p99_ms: 40 },
    assertions: { total_assertions: 2, passed: 2, failed: 0, pass_rate_percent: 100, by_type: {} },
    failure_breakdown: {},
    duration_seconds: 1.5,
  };

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(ExecutionsApi, 'get').mockResolvedValue(mockRun);
    vi.spyOn(ExecutionsApi, 'getSummary').mockResolvedValue(mockSummary);
    vi.spyOn(ExecutionsApi, 'listCases').mockResolvedValue([
      {
        id: 'case_res_1',
        execution_run_id: 'exe_details_test_789',
        test_case_source_id: 'tc_case_order_0',
        case_order: 0,
        rendered_prompt: [{ role: 'user', content: 'Say hello' }],
        response_content: 'Hello, how can I assist you?',
        status: 'SUCCESS',
        latency_ms: 25,
        input_tokens: 50,
        output_tokens: 25,
        estimated_cost_usd: '0.020000',
        actual_cost_usd: '0.000150',
        created_at: '2026-11-10T12:00:01Z',
        updated_at: '2026-11-10T12:00:02Z',
      },
    ]);
  });

  it('renders execution metrics and triggers cancellation modal confirmation', async () => {
    const mockCancel = vi.spyOn(ExecutionsApi, 'cancel').mockResolvedValue({
      id: 'exe_details_test_789',
      status: 'CANCELLED',
      message: 'Execution cancellation initiated. In-flight requests will terminate gracefully.',
      cases_completed_before_cancellation: 2,
      cases_cancelled: 2,
    });

    render(<ExecutionDetailsPage executionId="exe_details_test_789" onBack={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText(/exe_details_test_789/i)).toBeInTheDocument();
      expect(screen.getByText(/Cancel Run/i)).toBeInTheDocument();
      expect(screen.getByText(/Test Case Results/i)).toBeInTheDocument();
    });

    // Open Cancel modal
    fireEvent.click(screen.getByText(/Cancel Run/i));
    expect(screen.getByText(/Confirm Execution Cancellation/i)).toBeInTheDocument();

    // Confirm cancellation
    fireEvent.click(screen.getByText(/Confirm Cancellation/i));

    await waitFor(() => {
      expect(mockCancel).toHaveBeenCalledWith('exe_details_test_789');
    });
  });

  it('opens case drawer when clicking inspect on a case result', async () => {
    vi.spyOn(ExecutionsApi, 'listAttempts').mockResolvedValue([
      {
        id: 'att_1',
        case_result_id: 'case_res_1',
        attempt_number: 1,
        provider: 'mock',
        model: 'mock-model',
        status: 'SUCCESS',
        http_status: 200,
        latency_ms: 25,
        cost_usd: '0.000150',
        created_at: '2026-11-10T12:00:01Z',
      },
    ]);

    vi.spyOn(ExecutionsApi, 'listAssertions').mockResolvedValue([
      {
        id: 'asr_1',
        case_result_id: 'case_res_1',
        assertion_type: 'contains',
        status: 'PASSED',
        assertion_specification: { name: 'GreetingCheck', type: 'contains', expected: 'Hello' },
        execution_time_ms: 0.8,
        created_at: '2026-11-10T12:00:02Z',
      },
    ]);

    render(<ExecutionDetailsPage executionId="exe_details_test_789" onBack={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText(/tc_case_order_0/i)).toBeInTheDocument();
    });

    // Click Inspect button
    fireEvent.click(screen.getByText(/Inspect/i));

    await waitFor(() => {
      expect(screen.getByText(/Case Result Details/i)).toBeInTheDocument();
      expect(screen.getByText(/Hello, how can I assist you\?/i)).toBeInTheDocument();
    });
  });
});

