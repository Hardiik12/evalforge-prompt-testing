/**
 * Common RFC 7807 Problem Details and API Error types.
 */

export interface ProblemDetails {
  error_code: string;
  message: string;
  details?: Record<string, any>;
  remediation?: string;
  correlation_id?: string;
  status_code?: number;
}

export class ApiError extends Error {
  public problem: ProblemDetails;
  public status: number;

  constructor(status: number, problem: ProblemDetails) {
    super(problem.message || `API Error (${status})`);
    this.name = 'ApiError';
    this.status = status;
    this.problem = problem;
  }
}

