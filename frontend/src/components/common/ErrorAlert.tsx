import React from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';
import { ProblemDetails, ApiError } from '../../types/common';

interface ErrorAlertProps {
  error: ProblemDetails | ApiError | string | null;
  onRetry?: () => void;
  className?: string;
}

export const ErrorAlert: React.FC<ErrorAlertProps> = ({ error, onRetry, className = '' }) => {
  if (!error) return null;

  const problem: ProblemDetails | null =
    error instanceof ApiError
      ? error.problem
      : typeof error === 'object' && error !== null && 'error_code' in error
      ? (error as ProblemDetails)
      : null;

  const message = problem ? problem.message : error instanceof Error ? error.message : String(error);
  const errorCode = problem?.error_code;
  const remediation = problem?.remediation;
  const correlationId = problem?.correlation_id;

  return (
    <div
      className={`p-4 rounded-xl bg-rose-950/40 border border-rose-800/60 text-rose-200 ${className}`}
      role="alert"
    >
      <div className="flex items-start gap-3">
        <AlertCircle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
        <div className="flex-1 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-rose-300">
              {errorCode ? `Error: ${errorCode}` : 'An error occurred'}
            </h4>
            {correlationId && (
              <span className="text-[10px] font-mono text-rose-400/80 bg-rose-900/40 px-2 py-0.5 rounded">
                Ref: {correlationId}
              </span>
            )}
          </div>
          <p className="text-sm text-rose-200 leading-relaxed">{message}</p>
          {remediation && (
            <p className="text-xs text-rose-300/80 italic mt-1">
              Tip: {remediation}
            </p>
          )}
        </div>
        {onRetry && (
          <button
            onClick={onRetry}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-rose-900/60 hover:bg-rose-800 text-rose-200 transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Retry
          </button>
        )}
      </div>
    </div>
  );
};
