import React, { useEffect, useState } from 'react';
import { ArrowLeft, RefreshCw, StopCircle, CheckCircle2, AlertTriangle, Layers, Clock, DollarSign, Eye, ShieldAlert } from 'lucide-react';
import { ExecutionsApi } from '../api/executions';
import { ExecutionCaseResultResponse } from '../types/execution';
import { useExecutionPolling } from '../hooks/useExecutionPolling';
import { Badge } from '../components/common/Badge';
import { ProviderBadge } from '../components/common/ProviderBadge';
import { CostBadge } from '../components/common/CostBadge';
import { LatencyCard } from '../components/execution/LatencyCard';
import { TokenCostCard } from '../components/execution/TokenCostCard';
import { CaseDrawer } from '../components/execution/CaseDrawer';
import { formatDate, formatDuration, formatNumber } from '../utils/formatters';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { ErrorAlert } from '../components/common/ErrorAlert';
import { Modal } from '../components/common/Modal';

interface ExecutionDetailsPageProps {
  executionId: string;
  onBack: () => void;
}

export const ExecutionDetailsPage: React.FC<ExecutionDetailsPageProps> = ({
  executionId,
  onBack,
}) => {
  const { execution, summary, isLoading, isPolling, error, refetch, isTerminal } =
    useExecutionPolling(executionId, { intervalMs: 1500 });

  // Cases pagination and filters
  const [cases, setCases] = useState<ExecutionCaseResultResponse[]>([]);
  const [casesLoading, setCasesLoading] = useState<boolean>(true);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [pageOffset, setPageOffset] = useState<number>(0);
  const pageSize = 15;

  // Selected case for drawer
  const [selectedCase, setSelectedCase] = useState<ExecutionCaseResultResponse | null>(null);

  // Cancellation modal
  const [cancelModalOpen, setCancelModalOpen] = useState<boolean>(false);
  const [isCancelling, setIsCancelling] = useState<boolean>(false);
  const [cancelMessage, setCancelMessage] = useState<string | null>(null);

  // Fetch paginated cases
  const fetchCases = async () => {
    try {
      setCasesLoading(true);
      const data = await ExecutionsApi.listCases(executionId, {
        status: statusFilter || undefined,
        limit: pageSize,
        offset: pageOffset,
      });
      setCases(data);
    } catch {
      setCases([]);
    } finally {
      setCasesLoading(false);
    }
  };

  useEffect(() => {
    fetchCases();
  }, [executionId, statusFilter, pageOffset, execution?.completed_cases]);

  const handleCancelExecution = async () => {
    try {
      setIsCancelling(true);
      const res = await ExecutionsApi.cancel(executionId);
      setCancelMessage(res.message);
      setCancelModalOpen(false);
      refetch();
    } catch (err: any) {
      alert(`Cancellation failed: ${err.message || 'Unknown error'}`);
    } finally {
      setIsCancelling(false);
    }
  };

  if (isLoading && !execution) {
    return <LoadingSpinner message="Retrieving execution run details..." />;
  }

  if (error && !execution) {
    return (
      <div className="space-y-4">
        <button onClick={onBack} className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-white">
          <ArrowLeft className="w-4 h-4" /> Back to Executions
        </button>
        <ErrorAlert error={error} onRetry={refetch} />
      </div>
    );
  }

  if (!execution) return null;

  const isSimulated = execution.execution_config?.is_simulated_cost ?? (execution.provider.toLowerCase() === 'mock');
  const totalCases = summary?.case_metrics?.total_cases ?? execution.total_cases ?? 0;
  const passedCases = summary?.case_metrics?.passed ?? execution.passed_cases ?? 0;
  const failedCases = summary?.case_metrics?.failed ?? execution.failed_cases ?? 0;
  const cancelledCases = summary?.case_metrics?.cancelled ?? execution.cancelled_cases ?? 0;
  const completedCases = summary?.case_metrics
    ? (summary.case_metrics.passed + summary.case_metrics.failed + summary.case_metrics.errored)
    : (execution.completed_cases ?? 0);
  const passRate = summary?.case_metrics?.pass_rate_pct !== undefined
    ? summary.case_metrics.pass_rate_pct.toFixed(1)
    : (completedCases > 0 ? ((passedCases / completedCases) * 100).toFixed(1) : '0.0');

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Transient Network Disconnection Warning */}
      {error && (
        <div className="p-3 bg-amber-950/40 border border-amber-800/60 rounded-xl text-xs text-amber-200 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0" />
            <span>
              <strong>Network connection interrupted:</strong> Background polling temporarily disconnected ({error.problem?.message || error.message}). The server-side execution state is preserved.
            </span>
          </div>
          <button
            onClick={refetch}
            className="px-2.5 py-1 rounded bg-amber-900/60 hover:bg-amber-800 text-amber-100 font-semibold text-[11px] shrink-0"
          >
            Reconnect
          </button>
        </div>
      )}

      {/* Back button & Title Bar */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <button
            onClick={onBack}
            className="p-2 rounded-lg bg-slate-900 border border-slate-800 text-slate-300 hover:text-white hover:bg-slate-800 transition-colors"
            title="Return to Overview"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-xl font-bold text-white tracking-tight">Execution Run</h2>
              <Badge status={execution.status} />
              {isPolling && (
                <span className="flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-medium bg-sky-950/80 text-sky-300 border border-sky-800/80">
                  <span className="w-1.5 h-1.5 rounded-full bg-sky-400 animate-ping" />
                  Live Polling (1.5s)
                </span>
              )}
            </div>
            <p className="font-mono text-xs text-slate-400 mt-0.5">ID: {execution.id}</p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={refetch}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-800 bg-slate-900 hover:bg-slate-800 text-xs font-medium text-slate-300 transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isPolling ? 'animate-spin' : ''}`} />
            Refresh
          </button>

          {!isTerminal && (
            <button
              onClick={() => setCancelModalOpen(true)}
              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-rose-950/60 hover:bg-rose-900 border border-rose-800/80 text-rose-300 transition-colors"
            >
              <StopCircle className="w-3.5 h-3.5" />
              Cancel Run
            </button>
          )}
        </div>
      </div>

      {cancelMessage && (
        <div className="p-3 bg-amber-950/40 border border-amber-800/60 rounded-xl text-xs text-amber-200">
          {cancelMessage}
        </div>
      )}

      {/* Target Binding & Status Strip */}
      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 text-xs font-mono">
        <div>
          <span className="text-slate-400 font-sans block text-[11px]">Provider & Model</span>
          <div className="mt-1">
            <ProviderBadge
              provider={execution.provider}
              model={execution.model}
              isSimulated={isSimulated}
            />
          </div>
        </div>

        <div>
          <span className="text-slate-400 font-sans block text-[11px]">Prompt Version</span>
          <span className="font-semibold text-slate-200 block mt-1 truncate" title={execution.prompt_fingerprint}>
            {execution.prompt_version_id}
          </span>
          <span className="text-[10px] text-slate-400 truncate block">
            FP: {execution.prompt_fingerprint.slice(0, 18)}...
          </span>
        </div>

        <div>
          <span className="text-slate-400 font-sans block text-[11px]">Suite Snapshot</span>
          <span className="font-semibold text-slate-200 block mt-1 truncate" title={execution.dataset_fingerprint}>
            {execution.snapshot_id}
          </span>
          <span className="text-[10px] text-slate-400 truncate block">
            FP: {execution.dataset_fingerprint.slice(0, 18)}...
          </span>
        </div>

        <div>
          <span className="text-slate-400 font-sans block text-[11px]">Lifecycle Timestamps</span>
          <div className="text-slate-300 mt-1 space-y-0.5 text-[11px]">
            <div>Started: {formatDate(execution.started_at || execution.created_at)}</div>
            <div>Completed: {formatDate(execution.completed_at)}</div>
          </div>
        </div>
      </div>

      {/* Failure code banner if failed */}
      {execution.failure_code && (
        <div className="p-4 rounded-xl bg-rose-950/40 border border-rose-800/60 text-xs text-rose-200">
          <div className="flex items-center gap-2 font-bold text-rose-300 uppercase tracking-wider mb-1">
            <AlertTriangle className="w-4 h-4 text-rose-400" />
            Execution Failure: [{execution.failure_code}]
          </div>
          <p className="leading-relaxed">{execution.failure_summary}</p>
        </div>
      )}

      {/* Progress & Cases Summary Strip */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <div className="p-3.5 rounded-xl bg-slate-900 border border-slate-800">
          <span className="text-slate-400 text-xs">Total Cases</span>
          <div className="text-xl font-bold font-mono text-slate-100 mt-1">{totalCases}</div>
        </div>

        <div className="p-3.5 rounded-xl bg-slate-900 border border-slate-800">
          <span className="text-slate-400 text-xs">Pass Rate</span>
          <div className="text-xl font-bold font-mono text-emerald-400 mt-1">{passRate}%</div>
        </div>

        <div className="p-3.5 rounded-xl bg-slate-900 border border-slate-800">
          <span className="text-slate-400 text-xs">Passed</span>
          <div className="text-xl font-bold font-mono text-emerald-400 mt-1">{passedCases}</div>
        </div>

        <div className="p-3.5 rounded-xl bg-slate-900 border border-slate-800">
          <span className="text-slate-400 text-xs">Failed</span>
          <div className="text-xl font-bold font-mono text-rose-400 mt-1">{failedCases}</div>
        </div>

        <div className="p-3.5 rounded-xl bg-slate-900 border border-slate-800">
          <span className="text-slate-400 text-xs">Cancelled</span>
          <div className="text-xl font-bold font-mono text-zinc-400 mt-1">{cancelledCases}</div>
        </div>
      </div>

      {/* Latency and Financial Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <TokenCostCard
          estimatedCost={summary?.estimated_cost_usd}
          actualCost={execution.actual_cost_usd}
          reservedBudget={execution.reserved_budget_usd}
          isSimulatedCost={isSimulated}
          pricingSnapshot={summary?.pricing_snapshot || execution.execution_config?.pricing_snapshot}
          inputTokens={execution.total_input_tokens}
          outputTokens={execution.total_output_tokens}
          totalTokens={execution.total_input_tokens + execution.total_output_tokens}
        />

        <LatencyCard
          metrics={summary?.latency_metrics || summary?.latency_ms}
          durationSeconds={summary?.duration_seconds}
        />
      </div>

      {/* Case Results Table */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-xl space-y-4 p-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800 pb-4">
          <div className="flex items-center gap-3">
            <h3 className="text-base font-bold text-slate-100 flex items-center gap-2">
              <Layers className="w-4 h-4 text-brand-400" />
              Test Case Results
            </h3>
            <span className="text-xs text-slate-400 font-mono">
              (Page {Math.floor(pageOffset / pageSize) + 1})
            </span>
          </div>

          <div className="flex items-center gap-2">
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPageOffset(0);
              }}
              className="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-300 focus:outline-none"
            >
              <option value="">All Statuses</option>
              <option value="SUCCESS">Success / Passed</option>
              <option value="FAILED">Failed</option>
              <option value="CANCELLED">Cancelled</option>
              <option value="RUNNING">Running</option>
            </select>
          </div>
        </div>

        {casesLoading ? (
          <LoadingSpinner message="Loading case results..." />
        ) : cases.length === 0 ? (
          <p className="text-xs text-slate-500 italic py-6 text-center">No case results match criteria.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-800 bg-slate-950/60 text-slate-400 font-semibold uppercase tracking-wider text-[11px]">
                  <th className="py-2.5 px-3">#</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3">Source Case</th>
                  <th className="py-2.5 px-3">Latency</th>
                  <th className="py-2.5 px-3">Tokens (In/Out)</th>
                  <th className="py-2.5 px-3">Cost</th>
                  <th className="py-2.5 px-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-sans">
                {cases.map((c) => (
                  <tr
                    key={c.id}
                    onClick={() => setSelectedCase(c)}
                    className="hover:bg-slate-800/40 cursor-pointer transition-colors"
                  >
                    <td className="py-2.5 px-3 font-mono text-slate-400 font-semibold">
                      #{c.case_order + 1}
                    </td>

                    <td className="py-2.5 px-3">
                      <Badge status={c.status} />
                    </td>

                    <td className="py-2.5 px-3 font-mono text-slate-300">
                      {c.test_case_source_id}
                    </td>

                    <td className="py-2.5 px-3 font-mono text-slate-300">
                      {c.latency_ms ? `${c.latency_ms}ms` : '—'}
                    </td>

                    <td className="py-2.5 px-3 font-mono text-slate-300">
                      {c.input_tokens} / {c.output_tokens}
                    </td>

                    <td className="py-2.5 px-3 font-mono text-slate-300">
                      ${parseFloat(c.actual_cost_usd || '0').toFixed(6)}
                    </td>

                    <td className="py-2.5 px-3 text-right">
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedCase(c);
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs transition-colors"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination Controls */}
        <div className="flex items-center justify-between border-t border-slate-800 pt-3 text-xs text-slate-400">
          <span>Showing up to {pageSize} items per page</span>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPageOffset(Math.max(0, pageOffset - pageSize))}
              disabled={pageOffset === 0}
              className="px-3 py-1 rounded bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-300 transition-colors"
            >
              Previous
            </button>
            <button
              onClick={() => setPageOffset(pageOffset + pageSize)}
              disabled={cases.length < pageSize}
              className="px-3 py-1 rounded bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-300 transition-colors"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {/* Case Details Drawer */}
      <CaseDrawer
        executionId={executionId}
        caseResult={selectedCase}
        onClose={() => setSelectedCase(null)}
      />

      {/* Cancellation Confirmation Modal */}
      <Modal
        isOpen={cancelModalOpen}
        onClose={() => setCancelModalOpen(false)}
        title="Confirm Execution Cancellation"
        maxWidth="max-w-md"
        footer={
          <div className="flex items-center gap-3">
            <button
              onClick={() => setCancelModalOpen(false)}
              className="px-4 py-2 rounded-lg text-xs font-medium text-slate-400 hover:bg-slate-800"
            >
              Dismiss
            </button>
            <button
              onClick={handleCancelExecution}
              disabled={isCancelling}
              className="flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white transition-all disabled:opacity-50"
            >
              {isCancelling ? <LoadingSpinner size="sm" message="" /> : <StopCircle className="w-4 h-4" />}
              Confirm Cancellation
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs text-slate-300">
          <p>
            Are you sure you want to cancel execution <code className="font-mono text-rose-300">{executionId}</code>?
          </p>
          <p className="text-slate-400">
            Cooperative cancellation will immediately halt any pending test cases. Cases currently completed will remain preserved as successful.
          </p>
        </div>
      </Modal>
    </div>
  );
};

