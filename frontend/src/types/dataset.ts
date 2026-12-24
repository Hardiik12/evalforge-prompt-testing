/**
 * Test Case, Test Suite, and Snapshot TypeScript types matching backend Pydantic schemas.
 */

export interface TestCaseResponse {
  id: string;
  name: string;
  description?: string | null;
  input_variables: Record<string, any>;
  expected_outcomes?: Record<string, any> | null;
  tags?: string[];
  category?: string | null;
  metadata?: Record<string, any> | null;
  created_at: string;
  updated_at: string;
}

export interface TestSuiteResponse {
  id: string;
  name: string;
  description?: string | null;
  tags?: string[];
  prompt_family_id?: string | null;
  prompt_version_id?: string | null;
  case_count: number;
  created_at: string;
  updated_at: string;
}

export interface SuiteCaseItemResponse {
  id: string;
  case_id: string;
  order_index: number;
  added_at: string;
  case: TestCaseResponse;
}

export interface SuiteSnapshotResponse {
  id: string;
  suite_id: string;
  snapshot_version: number;
  snapshot_fingerprint: string;
  case_count: number;
  snapshot_content: {
    suite_id: string;
    suite_name: string;
    cases: Array<{
      case_id: string;
      order_index: number;
      name: string;
      input_variables: Record<string, any>;
      expected_outcomes?: Record<string, any>;
      assertions?: any[];
    }>;
  };
  provenance_metadata?: {
    created_by?: string;
    parent_snapshot_id?: string | null;
    fingerprint_algorithm?: string;
    source_suite_name?: string;
    timestamp?: string;
    metadata?: Record<string, any>;
  } | null;
  created_at: string;
}

export interface SnapshotVerificationResult {
  snapshot_id: string;
  is_valid: boolean;
  computed_fingerprint: string;
  stored_fingerprint: string;
  fingerprint_version: string;
  verification_timestamp: string;
  message?: string;
}

export interface SuiteValidationResult {
  suite_id: string;
  is_valid: boolean;
  case_count: number;
  duplicate_cases?: string[];
  missing_variables?: Record<string, string[]>;
  warnings?: string[];
}

