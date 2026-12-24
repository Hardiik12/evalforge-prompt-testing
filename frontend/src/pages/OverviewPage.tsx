import React, { useEffect, useState } from 'react';
import { PlayCircle, Activity, CheckCircle, XCircle, AlertTriangle, Layers, DollarSign, ArrowRight, RefreshCw } from 'lucide-react';
import { ExecutionsApi } from '../api/executions';
import { ExecutionRunResponse } from '../types/execution';
import { Badge } from '../components/common/Badge';
import { ProviderBadge } from '../components/common/ProviderBadge';
import { CostBadge } from '../components/common/CostBadge';
import { formatDate, formatDuration, formatNumber } from '../utils/formatters';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { ErrorAlert } from '../components/common/ErrorAlert';
import { EmptyState } from '../components/common/EmptyState';

interface OverviewPageProps {
  onSelectExecution: (id: string) => void;
  onNavigateToLauncher: () => void;
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  onSelectExecution,
  onNavigateToLauncher,
}) => {
  const [runs, setRuns] = useState<ExecutionRunResponse[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<any>(null);

  const fetchExecutions = async () => {
    try {
      setIsLoading(true);
      setError(null);
      const data = await ExecutionsApi.list({ limit: 50 });
      setRuns(data);
    } catch (err) {
      setError(err);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchExecutions();
  }, []);

  // Aggregated Stats
  const totalRuns = runs.length;
  const completedRuns = runs.filter((r) => r.status === 'COMPLETED').length;
  const completedWithFailures = runs.filter((r) => r.status === 'COMPLETED_WITH_FAILURES').length;
  const runningRuns = runs.filter((r) => r.status === 'RUNNING' || r.status === 'QUEUED').length;
  const failedRuns = runs.filter((r) => r.status === 'FAILED').length;
  const cancelledRuns = runs.filter((r) => r.status === 'CANCELLED').length;

  // Inclusion rule: Only count cases from runs that reached completion (COMPLETED or COMPLETED_WITH_FAILURES)
  // Incomplete (QUEUED/RUNNING) and CANCELLED runs are NOT silently counted into the evaluation pass rates
  const completedEvalRuns = runs.filter(
    (r) => r.status === 'COMPLETED' || r.status === 'COMPLETED_WITH_FAILURES'
  );
  const totalCasesExecuted = completedEvalRuns.reduce((acc, r) => acc + (r.completed_cases || 0), 0);
  const totalCasesPassed = completedEvalRuns.reduce((acc, r) => acc + (r.passed_cases || 0), 0);
  const globalPassRate = totalCasesExecuted > 0 ? (totalCasesPassed / totalCasesExecuted) * 100 : 0;

  // Provider Distribution
  const mockCount = runs.filter((r) => r.provider.toLowerCase() === 'mock').length;
  const openaiCount = runs.filter((r) => r.provider.toLowerCase() === 'openai').length;

  // Cost Aggregation (Strictly distinguishing real vs simulated)
  const realActualCostUsd = runs
    .filter((r) => r.provider.toLowerCase() !== 'mock')
    .reduce((acc, r) => acc + parseFloat(r.actual_cost_usd || '0'), 0);

  const simulatedCostUsd = runs
    .filter((r) => r.provider.toLowerCase() === 'mock')
    .reduce((acc, r) => acc + parseFloat(r.actual_cost_usd || '0'), 0);

  return (
    <div className="space-y-8 animate-in fade-in duration-200">
      {/* Top Banner */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 p-6 rounded-2xl bg-gradient-to-r from-slate-900 via-slate-900/90 to-brand-950/40 border border-slate-800">
        <div>
          <h2 className="text-2xl font-bold text-white tracking-tight">Evaluation Dashboard</h2>
          <p className="text-sm text-slate-400 mt-1 max-w-2xl">
            Evaluate versioned LLM prompts against frozen test-suite snapshots with deterministic assertions, comprehensive token accounting, and complete provenance tracking.
          </p>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          <button
            onClick={fetchExecutions}
            className="p-2 rounded-lg border border-slate-800 bg-slate-950/60 text-slate-300 hover:text-white hover:bg-slate-800 transition-colors"
            title="Refresh Executions"
          >
            <RefreshCw className={`w-4 h-4 ${isLoading ? 'animate-spin' : ''}`} />
          </button>
          <button
            onClick={onNavigateToLauncher}
            className="flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-semibold bg-brand-600 hover:bg-brand-500 text-white shadow-lg shadow-brand-900/40 transition-all"
          >
            <PlayCircle className="w-4 h-4" />
            Launch Evaluation
          </button>
        </div>
      </div>

      {error && <ErrorAlert error={error} onRetry={fetchExecutions} />}

      {/* Metric Cards Grid */}
      <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
        <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
          <span className="text-xs font-medium text-slate-400">Total Runs</span>
          <div className="text-2xl font-bold text-slate-100 mt-1">{totalRuns}</div>
          <span className="text-[11px] text-slate-400">All recorded executions</span>
        </div>

        <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
          <span className="text-xs font-medium text-slate-400">Pass Rate</span>
          <div className="text-2xl font-bold text-emerald-400 mt-1">
            {totalCasesExecuted > 0 ? `${globalPassRate.toFixed(1)}%` : '—'}
          </div>
          <span className="text-[11px] text-slate-400">{formatNumber(totalCasesPassed)} of {formatNumber(totalCasesExecuted)} cases</span>
        </div>

        <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
          <span className="text-xs font-medium text-slate-400">Completed</span>
          <div className="text-2xl font-bold text-emerald-400 mt-1">
            {completedRuns + completedWithFailures}
          </div>
          <span className="text-[11px] text-slate-400">{completedWithFailures} with test failures</span>
        </div>

        <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
          <span className="text-xs font-medium text-slate-400">In-Flight / Queued</span>
          <div className="text-2xl font-bold text-sky-400 mt-1">{runningRuns}</div>
          <span className="text-[11px] text-slate-400">Active background tasks</span>
        </div>

        <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
          <span className="text-xs font-medium text-slate-400">Failed / Cancelled</span>
          <div className="text-2xl font-bold text-rose-400 mt-1">{failedRuns + cancelledRuns}</div>
          <span className="text-[11px] text-slate-400">{cancelledRuns} cancelled, {failedRuns} errors</span>
        </div>

        <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
          <span className="text-xs font-medium text-slate-400">Provider Usage</span>
          <div className="text-xs font-mono mt-2 space-y-1">
            <div className="flex justify-between text-purple-300">
              <span>Mock:</span> <strong>{mockCount}</strong>
            </div>
            <div className="flex justify-between text-blue-300">
              <span>OpenAI:</span> <strong>{openaiCount}</strong>
            </div>
          </div>
        </div>
      </div>

      {/* Cost Transparency Banner */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 flex items-center justify-between">
          <div>
            <span className="text-xs font-semibold text-slate-400 uppercase tracking-wider block">
              Actual Financial Spend (Live Providers)
            </span>
            <div className="text-xl font-mono font-bold text-emerald-400 mt-1">
              ${realActualCostUsd.toFixed(6)} <span className="text-xs font-normal text-slate-400">USD</span>
            </div>
            <span className="text-[11px] text-slate-400">Real dollar expenditure against live LLM APIs</span>
          </div>
          <span className="px-2.5 py-1 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-800/60 text-xs font-medium">
            Real Billing
          </span>
        </div>

        <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 flex items-center justify-between">
          <div>
            <span className="text-xs font-semibold text-slate-400 uppercase tracking-wider block">
              Simulated Spend (Mock Provider)
            </span>
            <div className="text-xl font-mono font-bold text-amber-400 mt-1">
              ${simulatedCostUsd.toFixed(6)} <span className="text-xs font-normal text-slate-400">Simulated</span>
            </div>
            <span className="text-[11px] text-slate-400">$0.00 actual currency charged (deterministic tests)</span>
          </div>
          <span className="px-2.5 py-1 rounded bg-amber-950/60 text-amber-300 border border-amber-800/60 text-xs font-medium">
            Simulated ($0.00)
          </span>
        </div>
      </div>

      {/* Recent Executions Table */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-bold text-slate-100 flex items-center gap-2">
            <Activity className="w-5 h-5 text-brand-400" />
            Recent Executions
          </h3>
          <span className="text-xs text-slate-400">Showing {runs.length} most recent runs</span>
        </div>

        {isLoading ? (
          <LoadingSpinner message="Loading execution history..." />
        ) : runs.length === 0 ? (
          <EmptyState
            title="No Executions Found"
            description="Launch your first evaluation run by selecting a published prompt and frozen dataset snapshot."
            action={
              <button
                onClick={onNavigateToLauncher}
                className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold bg-brand-600 hover:bg-brand-500 text-white"
              >
                <PlayCircle className="w-4 h-4" />
                Launch First Run
              </button>
            }
          />
        ) : (
          <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-xl">
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-800 bg-slate-950/70 text-slate-400 font-semibold uppercase tracking-wider">
                    <th className="py-3 px-4">Run ID & Status</th>
                    <th className="py-3 px-4">Provider / Model</th>
                    <th className="py-3 px-4">Pass Rate / Cases</th>
                    <th className="py-3 px-4">Tokens</th>
                    <th className="py-3 px-4">Cost (USD)</th>
                    <th className="py-3 px-4">Started</th>
                    <th className="py-3 px-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-sans">
                  {runs.map((run) => {
                    const completed = run.completed_cases ?? 0;
                    const passed = run.passed_cases ?? 0;
                    const total = run.total_cases ?? completed;
                    const failed = run.failed_cases ?? 0;
                    const passRate =
                      completed > 0
                        ? ((passed / completed) * 100).toFixed(0)
                        : '—';
                    const isSimulated = run.execution_config?.is_simulated_cost ?? (run.provider.toLowerCase() === 'mock');

                    return (
                      <tr
                        key={run.id}
                        onClick={() => onSelectExecution(run.id)}
                        className="hover:bg-slate-800/40 cursor-pointer transition-colors"
                      >
                        <td className="py-3 px-4">
                          <div className="flex items-center gap-2.5">
                            <Badge status={run.status} />
                            <span className="font-mono text-slate-300 font-medium">
                              {run.id.slice(0, 16)}...
                            </span>
                          </div>
                        </td>

                        <td className="py-3 px-4">
                          <ProviderBadge
                            provider={run.provider}
                            model={run.model}
                            isSimulated={isSimulated}
                          />
                        </td>

                        <td className="py-3 px-4">
                          <div className="flex items-center gap-2">
                            <span className={`font-mono font-bold ${
                              failed > 0 ? 'text-amber-400' : 'text-emerald-400'
                            }`}>
                              {passRate}%
                            </span>
                            <span className="text-slate-400 text-[11px]">
                              ({passed}/{total})
                            </span>
                          </div>
                        </td>

                        <td className="py-3 px-4 font-mono text-slate-300">
                          {formatNumber(run.total_input_tokens + run.total_output_tokens)}
                        </td>

                        <td className="py-3 px-4">
                          <CostBadge
                            amount={run.actual_cost_usd}
                            isSimulated={isSimulated}
                          />
                        </td>

                        <td className="py-3 px-4 text-slate-400">
                          {formatDate(run.started_at || run.created_at)}
                        </td>

                        <td className="py-3 px-4 text-right">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectExecution(run.id);
                            }}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 transition-colors"
                          >
                            <span>Inspect</span>
                            <ArrowRight className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

