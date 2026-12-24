/**
 * Custom hook for smart execution polling that automatically halts upon reaching terminal states.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { ExecutionsApi } from '../api/executions';
import { ApiError } from '../types/common';
import { ExecutionRunResponse, ExecutionStatus, ExecutionSummaryResponse } from '../types/execution';

const TERMINAL_STATUSES: Set<ExecutionStatus> = new Set([
  'COMPLETED',
  'COMPLETED_WITH_FAILURES',
  'CANCELLED',
  'FAILED',
]);

interface UseExecutionPollingOptions {
  intervalMs?: number;
  enabled?: boolean;
}

export function useExecutionPolling(
  executionId: string | null,
  options: UseExecutionPollingOptions = {}
) {
  const { intervalMs = 2000, enabled = true } = options;

  const [execution, setExecution] = useState<ExecutionRunResponse | null>(null);
  const [summary, setSummary] = useState<ExecutionSummaryResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isPolling, setIsPolling] = useState<boolean>(false);
  const [error, setError] = useState<ApiError | null>(null);

  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isMountedRef = useRef<boolean>(true);

  const fetchStatusAndSummary = useCallback(
    async (id: string, isInitial: boolean = false) => {
      try {
        if (isInitial) setIsLoading(true);
        const [execData, summaryData] = await Promise.all([
          ExecutionsApi.get(id),
          ExecutionsApi.getSummary(id).catch(() => null),
        ]);

        if (!isMountedRef.current) return;

        setExecution(execData);
        if (summaryData) {
          setSummary(summaryData);
        }
        setError(null);

        // Check if run is in terminal status
        if (TERMINAL_STATUSES.has(execData.status)) {
          setIsPolling(false);
          if (timerRef.current) {
            clearTimeout(timerRef.current);
            timerRef.current = null;
          }
        } else if (enabled) {
          setIsPolling(true);
          timerRef.current = setTimeout(() => {
            if (isMountedRef.current) {
              fetchStatusAndSummary(id, false);
            }
          }, intervalMs);
        }
      } catch (err: any) {
        if (!isMountedRef.current) return;
        setError(err instanceof ApiError ? err : new ApiError(500, { error_code: 'POLL_ERROR', message: err.message }));
        setIsPolling(false);
      } finally {
        if (isMountedRef.current && isInitial) {
          setIsLoading(false);
        }
      }
    },
    [enabled, intervalMs]
  );

  useEffect(() => {
    isMountedRef.current = true;
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }

    if (executionId && enabled) {
      fetchStatusAndSummary(executionId, true);
    } else {
      setIsLoading(false);
      setIsPolling(false);
    }

    return () => {
      isMountedRef.current = false;
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [executionId, enabled, fetchStatusAndSummary]);

  const refetch = useCallback(() => {
    if (executionId) {
      fetchStatusAndSummary(executionId, false);
    }
  }, [executionId, fetchStatusAndSummary]);

  return {
    execution,
    summary,
    isLoading,
    isPolling,
    error,
    refetch,
    isTerminal: execution ? TERMINAL_STATUSES.has(execution.status) : false,
  };
}
