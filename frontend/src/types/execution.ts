/**
 * Execution Run, Summary, Case Results, and Attempts TypeScript types.
 */

export type ExecutionStatus =
  | 'QUEUED'
  | 'RUNNING'
  | 'COMPLETED'
  | 'COMPLETED_WITH_FAILURES'
  | 'CANCELLED'
  | 'FAILED';

export interface LatencyMetrics {
  min_ms: number;
  p50_ms?: number;
  median_ms?: number;
  p90_ms: number;
  p95_ms: number;
  p99_ms: number;
  max_ms: number;
  mean_ms: number;
}

export interface CaseMetrics {
  total_cases: number;
  passed: number;
  failed: number;
  errored: number;
  cancelled: number;
  pass_rate_pct: number;
}

export interface TokenMetrics {
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: string;
  actual_cost_usd: string;
}

export interface AssertionMetrics {
  total_assertions_evaluated: number;
  passed: number;
  failed: number;
  errored: number;
  failure_breakdown_by_evaluator: Record<string, number>;
}

export interface ProviderAttemptMetrics {
  total_attempts: number;
  initial_attempts: number;
  retried_attempts: number;
  rate_limits_encountered: number;
  ambiguous_timeouts_encountered: number;
}

export interface AssertionSummary {
  total_assertions: number;
  passed: number;
  failed: number;
  pass_rate_percent: number;
  by_type: Record<string, { total: number; passed: number; failed: number }>;
}

export interface ExecutionPricingSnapshot {
  provider: string;
  model: string;
  currency: string;
  effective_date: string;
  pricing_version: string;
  pricing_source: string;
  input_rate_per_1k: string;
  output_rate_per_1k: string;
  is_simulated_cost: boolean;
}

export interface ExecutionRunResponse {
  id: string;
  prompt_version_id: string;
  snapshot_id: string;
  prompt_fingerprint: string;
  dataset_fingerprint: string;
  provider: string;
  model: string;
  status: ExecutionStatus;
  total_cases?: number;
  completed_cases?: number;
  passed_cases?: number;
  failed_cases?: number;
  cancelled_cases?: number;
  failure_code?: string | null;
  failure_summary?: string | null;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens?: number;
  max_budget_usd?: string | null;
  actual_cost_usd: string;
  reserved_budget_usd: string;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
  execution_config?: {
    idempotency_key?: string;
    max_concurrency?: number;
    per_request_timeout_seconds?: number;
    max_retries?: number;
    allow_ambiguous_retries?: boolean;
    is_simulated_cost?: boolean;
    pricing_snapshot?: ExecutionPricingSnapshot;
    [key: string]: any;
  } | null;
  idempotency_key?: string | null;
}

export interface ExecutionSummaryResponse {
  execution_id: string;
  status: ExecutionStatus;
  duration_seconds?: number | null;
  case_metrics?: CaseMetrics;
  token_metrics?: TokenMetrics;
  latency_metrics?: LatencyMetrics;
  assertion_metrics?: AssertionMetrics;
  provider_attempt_metrics?: ProviderAttemptMetrics;
  estimated_cost_usd?: string;
  actual_cost_usd?: string;
  reserved_budget_usd?: string;
  is_simulated_cost?: boolean;
  pricing_snapshot?: ExecutionPricingSnapshot | null;
  // Legacy / convenience flattened fields
  total_cases?: number;
  completed_cases?: number;
  passed_cases?: number;
  failed_cases?: number;
  cancelled_cases?: number;
  pass_rate_percent?: number;
  total_tokens?: number;
  total_input_tokens?: number;
  total_output_tokens?: number;
  latency_ms?: LatencyMetrics;
  assertions?: AssertionSummary;
  failure_breakdown?: Record<string, number>;
}

export interface ExecutionCaseResultResponse {
  id: string;
  execution_run_id: string;
  test_case_source_id: string;
  case_order: number;
  rendered_prompt: Array<{ role: string; content: string }>;
  response_content?: string | null;
  status: 'PENDING' | 'RUNNING' | 'SUCCESS' | 'PASSED' | 'FAILED' | 'ERROR' | 'CANCELLED';
  failure_code?: string | null;
  failure_summary?: string | null;
  latency_ms?: number | null;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: string;
  actual_cost_usd: string;
  created_at: string;
  updated_at: string;
}

export interface ProviderAttemptResponse {
  id: string;
  case_result_id: string;
  attempt_number: number;
  provider: string;
  model: string;
  status: 'SUCCESS' | 'FAILED' | 'RETRY' | 'TIMEOUT';
  http_status?: number | null;
  latency_ms: number;
  input_tokens?: number | null;
  output_tokens?: number | null;
  cost_usd?: string | null;
  error_category?: string | null;
  error_message?: string | null;
  provider_request_id?: string | null;
  created_at: string;
}

export interface AssertionResultResponse {
  id: string;
  case_result_id: string;
  assertion_type: string;
  status: 'PASSED' | 'FAILED' | 'ERROR';
  assertion_specification: Record<string, any>;
  observed_value?: any;
  failure_message?: string | null;
  execution_time_ms: number;
  created_at: string;
}

export interface ExecutionRunCreate {
  prompt_version_id: string;
  snapshot_id: string;
  provider: 'mock' | 'openai';
  model: string;
  idempotency_key?: string;
  max_budget_usd?: number | string;
  auto_start?: boolean;
  execution_config?: {
    max_concurrency?: number;
    per_request_timeout_seconds?: number;
    max_retries?: number;
    allow_ambiguous_retries?: boolean;
    [key: string]: any;
  };
  assertion_config?: Record<string, any>;
}

export interface ExecutionCancelResponse {
  id: string;
  status: ExecutionStatus;
  message: string;
  cases_completed_before_cancellation: number;
  cases_cancelled: number;
}

