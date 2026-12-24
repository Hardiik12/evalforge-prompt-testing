import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { OverviewPage } from '../src/pages/OverviewPage';
import { EnvironmentBanner } from '../src/components/layout/EnvironmentBanner';
import { ExecutionsApi } from '../src/api/executions';
import { ExecutionRunResponse } from '../src/types/execution';

describe('OverviewPage & EnvironmentBanner', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders EnvironmentBanner with local development disclosure', () => {
    render(<EnvironmentBanner />);
    expect(screen.getByText(/LOCAL DEVELOPMENT \/ CI MODE/i)).toBeInTheDocument();
    expect(screen.getByText(/Backend Port: 8003/i)).toBeInTheDocument();
  });

  it('correctly aggregates pass rate and distinguishes simulated from real costs', async () => {
    const mockRuns: ExecutionRunResponse[] = [
      {
        id: 'run_mock_1',
        prompt_version_id: 'ver_1',
        snapshot_id: 'snp_1',
        prompt_fingerprint: 'fp1',
        dataset_fingerprint: 'fp2',
        provider: 'mock',
        model: 'mock-model',
        status: 'COMPLETED',
        total_cases: 5,
        completed_cases: 5,
        passed_cases: 4,
        failed_cases: 1,
        cancelled_cases: 0,
        total_input_tokens: 100,
        total_output_tokens: 50,
        actual_cost_usd: '0.000500',
        reserved_budget_usd: '0.000000',
        created_at: '2026-11-10T10:00:00Z',
      },
      {
        id: 'run_openai_2',
        prompt_version_id: 'ver_1',
        snapshot_id: 'snp_1',
        prompt_fingerprint: 'fp1',
        dataset_fingerprint: 'fp2',
        provider: 'openai',
        model: 'gpt-4o-mini',
        status: 'COMPLETED',
        total_cases: 5,
        completed_cases: 5,
        passed_cases: 5,
        failed_cases: 0,
        cancelled_cases: 0,
        total_input_tokens: 200,
        total_output_tokens: 100,
        actual_cost_usd: '0.002000',
        reserved_budget_usd: '0.000000',
        created_at: '2026-11-10T11:00:00Z',
      },
    ];

    vi.spyOn(ExecutionsApi, 'list').mockResolvedValue(mockRuns);

    render(<OverviewPage onSelectExecution={vi.fn()} onNavigateToLauncher={vi.fn()} />);

    await waitFor(() => {
      // 9 passed out of 10 completed cases = 90.0%
      expect(screen.getByText(/90.0%/i)).toBeInTheDocument();
      // Total runs and completed runs both display '2'
      expect(screen.getAllByText('2')).toHaveLength(2);
      // Real spend = $0.002000 USD (in KPI card and table)
      expect(screen.getAllByText(/\$0\.002000/i).length).toBeGreaterThanOrEqual(1);
      // Simulated spend = $0.000500 Simulated (in KPI card and table)
      expect(screen.getAllByText(/\$0\.000500/i).length).toBeGreaterThanOrEqual(1);
    });
  });
});
