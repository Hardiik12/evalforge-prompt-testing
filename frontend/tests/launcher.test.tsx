import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { LauncherPage } from '../src/pages/LauncherPage';
import { PromptsApi } from '../src/api/prompts';
import { DatasetsApi } from '../src/api/datasets';
import { ExecutionsApi } from '../src/api/executions';
import { ApiError } from '../src/types/common';

describe('LauncherPage Component & Idempotency Conflicts', () => {
  beforeEach(() => {
    vi.restoreAllMocks();

    vi.spyOn(PromptsApi, 'listFamilies').mockResolvedValue([
      {
        id: 'fam_1',
        name: 'Greeting Family',
        slug: 'greeting-family',
        description: 'Test greetings',
        created_at: '2026-11-10T00:00:00Z',
        updated_at: '2026-11-10T00:00:00Z',
      },
    ]);

    vi.spyOn(PromptsApi, 'listVersions').mockResolvedValue([
      {
        id: 'ver_1',
        prompt_family_id: 'fam_1',
        version_number: '1.0.0',
        status: 'PUBLISHED',
        prompt_fingerprint: 'PROMPT_V1:test_fingerprint_hash_abc',
        messages: [{ role: 'user', template: 'Hello {{ name }}' }],
        variable_definitions: [{ name: 'name', type: 'string', required: true }],
        created_at: '2026-11-10T00:00:00Z',
        published_at: '2026-11-10T00:00:00Z',
      },
    ]);

    vi.spyOn(DatasetsApi, 'listSuites').mockResolvedValue([
      {
        id: 'ste_1',
        name: 'Greeting Benchmark Suite',
        case_count: 5,
        created_at: '2026-11-10T00:00:00Z',
        updated_at: '2026-11-10T00:00:00Z',
      },
    ]);

    vi.spyOn(DatasetsApi, 'listSuiteSnapshots').mockResolvedValue([
      {
        id: 'snp_1',
        suite_id: 'ste_1',
        snapshot_version: 1,
        snapshot_fingerprint: 'DATASET_V1:test_snapshot_hash_xyz',
        case_count: 5,
        snapshot_content: { suite_id: 'ste_1', suite_name: 'Greeting Benchmark Suite', cases: [] },
        created_at: '2026-11-10T00:00:00Z',
      },
    ]);
  });

  it('renders published targets, opens preflight modal, and submits execution', async () => {
    const onLaunched = vi.fn();
    const mockCreate = vi.spyOn(ExecutionsApi, 'create').mockResolvedValue({
      id: 'exe_created_123',
      prompt_version_id: 'ver_1',
      snapshot_id: 'snp_1',
      prompt_fingerprint: 'PROMPT_V1:test_fingerprint_hash_abc',
      dataset_fingerprint: 'DATASET_V1:test_snapshot_hash_xyz',
      provider: 'mock',
      model: 'mock-model',
      status: 'QUEUED',
      total_cases: 5,
      completed_cases: 0,
      passed_cases: 0,
      failed_cases: 0,
      cancelled_cases: 0,
      total_input_tokens: 0,
      total_output_tokens: 0,
      actual_cost_usd: '0.000000',
      reserved_budget_usd: '0.000000',
      created_at: '2026-11-10T00:00:00Z',
    });

    render(<LauncherPage onExecutionLaunched={onLaunched} />);

    await waitFor(() => {
      expect(screen.getByText(/Review Preflight & Submit Run/i)).toBeInTheDocument();
      expect(screen.getByText(/Review Preflight & Submit Run/i)).not.toBeDisabled();
    });

    // Click Preflight button
    fireEvent.click(screen.getByText(/Review Preflight & Submit Run/i));

    // Preflight modal should be visible
    expect(screen.getByText(/Preflight Execution Summary/i)).toBeInTheDocument();
    expect(screen.getByText(/Confirm & Dispatch Execution/i)).toBeInTheDocument();

    // Confirm dispatch
    fireEvent.click(screen.getByText(/Confirm & Dispatch Execution/i));

    await waitFor(() => {
      expect(mockCreate).toHaveBeenCalled();
      expect(onLaunched).toHaveBeenCalledWith('exe_created_123');
    });
  });

  it('handles HTTP 409 idempotency conflict and shows direct link to conflicting run', async () => {
    const onLaunched = vi.fn();
    vi.spyOn(ExecutionsApi, 'create').mockRejectedValue(
      new ApiError(409, {
        error_code: 'IDEMPOTENCY_PAYLOAD_CONFLICT',
        message: 'Idempotency key was previously used with a different execution payload.',
        details: {
          idempotency_key: 'duplicate-key-1',
          existing_execution_id: 'exe_existing_conflicted_456',
        },
      })
    );

    render(<LauncherPage onExecutionLaunched={onLaunched} />);

    await waitFor(() => {
      expect(screen.getByText(/Review Preflight & Submit Run/i)).toBeInTheDocument();
      expect(screen.getByText(/Review Preflight & Submit Run/i)).not.toBeDisabled();
    });

    fireEvent.click(screen.getByText(/Review Preflight & Submit Run/i));
    await waitFor(() => {
      expect(screen.getByText(/Confirm & Dispatch Execution/i)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText(/Confirm & Dispatch Execution/i));

    await waitFor(() => {
      expect(screen.getByText(/Idempotency Key Conflict/i)).toBeInTheDocument();
      expect(screen.getByText(/exe_existing_conflicted_456/i)).toBeInTheDocument();
      expect(screen.getByText(/View Existing Run/i)).toBeInTheDocument();
    });

    // Clicking 'View Existing Run' should navigate
    fireEvent.click(screen.getByText(/View Existing Run/i));
    expect(onLaunched).toHaveBeenCalledWith('exe_existing_conflicted_456');
  });
});
