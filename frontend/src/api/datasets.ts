/**
 * Dataset & Test Case Registry API integration.
 */

import { request } from './client';
import {
  SnapshotVerificationResult,
  SuiteCaseItemResponse,
  SuiteSnapshotResponse,
  SuiteValidationResult,
  TestCaseResponse,
  TestSuiteResponse,
} from '../types/dataset';

export const DatasetsApi = {
  listSuites: (params?: { limit?: number; offset?: number }) =>
    request<TestSuiteResponse[]>('/test-suites', { method: 'GET', params }),

  getSuite: (suiteId: string) =>
    request<TestSuiteResponse>(`/test-suites/${encodeURIComponent(suiteId)}`, { method: 'GET' }),

  createSuite: (payload: { name: string; description?: string; tags?: string[] }) =>
    request<TestSuiteResponse>('/test-suites', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listSuiteCases: (suiteId: string) =>
    request<SuiteCaseItemResponse[]>(`/test-suites/${encodeURIComponent(suiteId)}/cases`, {
      method: 'GET',
    }),

  validateSuite: (suiteId: string) =>
    request<SuiteValidationResult>(`/test-suites/${encodeURIComponent(suiteId)}/validate`, {
      method: 'POST',
    }),

  createSnapshot: (
    suiteId: string,
    payload: {
      metadata?: Record<string, any>;
      fingerprint_version?: string;
      created_by?: string;
    } = {}
  ) =>
    request<SuiteSnapshotResponse>(`/test-suites/${encodeURIComponent(suiteId)}/snapshots`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listSuiteSnapshots: (suiteId: string) =>
    request<SuiteSnapshotResponse[]>(`/test-suites/${encodeURIComponent(suiteId)}/snapshots`, {
      method: 'GET',
    }),

  listAllSnapshots: (params?: { suite_id?: string; limit?: number; offset?: number }) =>
    request<SuiteSnapshotResponse[]>('/snapshots', { method: 'GET', params }),

  getSnapshot: (snapshotId: string) =>
    request<SuiteSnapshotResponse>(`/snapshots/${encodeURIComponent(snapshotId)}`, { method: 'GET' }),

  verifySnapshot: (snapshotId: string) =>
    request<SnapshotVerificationResult>(`/snapshots/${encodeURIComponent(snapshotId)}/verify`, {
      method: 'POST',
    }),

  listCases: (params?: { limit?: number; offset?: number; tag?: string; category?: string }) =>
    request<TestCaseResponse[]>('/test-cases', { method: 'GET', params }),

  getCase: (caseId: string) =>
    request<TestCaseResponse>(`/test-cases/${encodeURIComponent(caseId)}`, { method: 'GET' }),

  createCase: (payload: {
    name: string;
    description?: string;
    input_variables: Record<string, any>;
    expected_outcomes?: Record<string, any>;
    tags?: string[];
    category?: string;
  }) =>
    request<TestCaseResponse>('/test-cases', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  addCaseToSuite: (suiteId: string, caseId: string, orderIndex?: number) =>
    request<SuiteCaseItemResponse>(`/test-suites/${encodeURIComponent(suiteId)}/cases`, {
      method: 'POST',
      body: JSON.stringify({ case_id: caseId, order_index: orderIndex }),
    }),
};

