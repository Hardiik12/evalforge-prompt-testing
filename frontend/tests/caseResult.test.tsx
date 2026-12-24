import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { CaseDrawer } from '../src/components/execution/CaseDrawer';
import { ExecutionsApi } from '../src/api/executions';
import { ExecutionCaseResultResponse } from '../src/types/execution';

describe('CaseDrawer Component', () => {
  const mockCase: ExecutionCaseResultResponse = {
    id: 'case_drawer_1',
    execution_run_id: 'exe_test_100',
    test_case_source_id: 'tc_case_order_0',
    case_order: 0,
    rendered_prompt: [
      { role: 'system', content: 'You are a translator.' },
      { role: 'user', content: 'Translate Hello to French.' },
    ],
    response_content: 'Bonjour',
    status: 'SUCCESS',
    latency_ms: 120,
    input_tokens: 15,
    output_tokens: 5,
    estimated_cost_usd: '0.020000',
    actual_cost_usd: '0.000100',
    created_at: '2026-11-10T12:00:00Z',
    updated_at: '2026-11-10T12:00:01Z',
  };

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(ExecutionsApi, 'listAttempts').mockResolvedValue([
      {
        id: 'att_drawer_1',
        case_result_id: 'case_drawer_1',
        attempt_number: 1,
        provider: 'mock',
        model: 'mock-model',
        status: 'SUCCESS',
        latency_ms: 120,
        provider_request_id: 'req_xyz_123',
        created_at: '2026-11-10T12:00:01Z',
      },
    ]);
    vi.spyOn(ExecutionsApi, 'listAssertions').mockResolvedValue([
      {
        id: 'asr_drawer_1',
        case_result_id: 'case_drawer_1',
        assertion_type: 'exact_match',
        status: 'PASSED',
        assertion_specification: { name: 'FrenchCheck', expected: 'Bonjour' },
        execution_time_ms: 1.2,
        created_at: '2026-11-10T12:00:01Z',
      },
    ]);
  });

  it('renders case output and switches tabs to view rendered prompt, assertions, and attempts', async () => {
    render(
      <CaseDrawer executionId="exe_test_100" caseResult={mockCase} onClose={vi.fn()} />
    );

    // Default tab is model output
    await waitFor(() => {
      expect(screen.getByText(/Bonjour/i)).toBeInTheDocument();
    });

    // Switch to Rendered Prompt tab
    fireEvent.click(screen.getByText(/Rendered Prompt/i));
    expect(screen.getByText(/Translate Hello to French\./i)).toBeInTheDocument();
    expect(screen.getByText(/You are a translator\./i)).toBeInTheDocument();

    // Switch to Assertions tab
    fireEvent.click(screen.getByText(/Assertions \(1\)/i));
    await waitFor(() => {
      expect(screen.getAllByText(/FrenchCheck/i).length).toBeGreaterThanOrEqual(1);
    });

    // Switch to Attempts tab
    fireEvent.click(screen.getByText(/Attempts \(1\)/i));
    await waitFor(() => {
      expect(screen.getByText(/Attempt #1/i)).toBeInTheDocument();
      expect(screen.getByText(/req_xyz_123/i)).toBeInTheDocument();
    });
  });
});
