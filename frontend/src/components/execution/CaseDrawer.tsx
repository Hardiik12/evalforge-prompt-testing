import React, { useEffect, useState } from 'react';
import { X, CheckCircle, XCircle, Clock, DollarSign, Layers, ShieldCheck, Terminal, Copy, Check } from 'lucide-react';
import { ExecutionsApi } from '../../api/executions';
import { AssertionResultResponse, ExecutionCaseResultResponse, ProviderAttemptResponse } from '../../types/execution';
import { Badge } from '../common/Badge';
import { formatCost, formatNumber } from '../../utils/formatters';
import { LoadingSpinner } from '../common/LoadingSpinner';

interface CaseDrawerProps {
  executionId: string;
  caseResult: ExecutionCaseResultResponse | null;
  onClose: () => void;
}

type DrawerTab = 'prompt' | 'response' | 'attempts' | 'assertions';

export const CaseDrawer: React.FC<CaseDrawerProps> = ({ executionId, caseResult, onClose }) => {
  const [activeTab, setActiveTab] = useState<DrawerTab>('response');
  const [attempts, setAttempts] = useState<ProviderAttemptResponse[]>([]);
  const [assertions, setAssertions] = useState<AssertionResultResponse[]>([]);
  const [isLoadingDetails, setIsLoadingDetails] = useState<boolean>(false);
  const [copied, setCopied] = useState<boolean>(false);

  useEffect(() => {
    if (caseResult) {
      setIsLoadingDetails(true);
      Promise.all([
        ExecutionsApi.listAttempts(executionId, caseResult.id).catch(() => []),
        ExecutionsApi.listAssertions(executionId, caseResult.id).catch(() => []),
      ])
        .then(([attData, asrData]) => {
          setAttempts(attData);
          setAssertions(asrData);
        })
        .finally(() => setIsLoadingDetails(false));
    }
  }, [executionId, caseResult]);

  if (!caseResult) return null;

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const cost = formatCost(caseResult.actual_cost_usd);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-sm">
      <div className="w-full max-w-2xl bg-slate-900 border-l border-slate-800 h-full flex flex-col shadow-2xl animate-in slide-in-from-right duration-200">
        {/* Drawer Header */}
        <div className="px-6 py-4 border-b border-slate-800 flex items-center justify-between bg-slate-950/80">
          <div className="flex items-center gap-3">
            <span className="w-8 h-8 rounded-lg bg-slate-800 flex items-center justify-center font-mono text-sm font-bold text-slate-300">
              #{caseResult.case_order + 1}
            </span>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-base font-bold text-slate-100">Case Result Details</h3>
                <Badge status={caseResult.status} />
              </div>
              <p className="text-xs font-mono text-slate-400 mt-0.5">
                Source ID: {caseResult.test_case_source_id}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Quick Stats Bar */}
        <div className="px-6 py-3 border-b border-slate-800 bg-slate-950/40 grid grid-cols-4 gap-2 text-xs">
          <div>
            <span className="text-slate-400 block text-[11px]">Latency</span>
            <span className="font-mono text-slate-200 font-semibold">
              {caseResult.latency_ms ? `${caseResult.latency_ms}ms` : '—'}
            </span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Tokens</span>
            <span className="font-mono text-slate-200 font-semibold">
              {formatNumber((caseResult.input_tokens || 0) + (caseResult.output_tokens || 0))}
            </span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Cost</span>
            <span className="font-mono text-slate-200 font-semibold">{cost.formatted}</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Attempts</span>
            <span className="font-mono text-slate-200 font-semibold">{attempts.length || 1}</span>
          </div>
        </div>

        {/* Failure Summary if present */}
        {caseResult.failure_code && (
          <div className="px-6 py-3 bg-rose-950/30 border-b border-rose-900/40 text-xs text-rose-300">
            <span className="font-semibold uppercase tracking-wider text-rose-400 mr-2">
              [{caseResult.failure_code}]:
            </span>
            {caseResult.failure_summary}
          </div>
        )}

        {/* Tabs Bar */}
        <div className="flex border-b border-slate-800 bg-slate-950/60 px-6 gap-2 pt-2">
          {[
            { id: 'response' as DrawerTab, label: 'Model Output', icon: Terminal },
            { id: 'prompt' as DrawerTab, label: 'Rendered Prompt', icon: Layers },
            { id: 'assertions' as DrawerTab, label: `Assertions (${assertions.length})`, icon: ShieldCheck },
            { id: 'attempts' as DrawerTab, label: `Attempts (${attempts.length})`, icon: Clock },
          ].map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-1.5 px-3 py-2 text-xs font-medium border-b-2 transition-colors ${
                  isActive
                    ? 'border-brand-500 text-brand-300'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* Tab Contents */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {isLoadingDetails ? (
            <LoadingSpinner message="Fetching case details & telemetry..." />
          ) : (
            <>
              {activeTab === 'response' && (
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-300 uppercase tracking-wider">
                      Model Response Output
                    </span>
                    {caseResult.response_content && (
                      <button
                        onClick={() => copyToClipboard(caseResult.response_content || '')}
                        className="flex items-center gap-1 text-xs text-slate-400 hover:text-slate-200"
                      >
                        {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                        {copied ? 'Copied' : 'Copy Output'}
                      </button>
                    )}
                  </div>
                  <div className="p-4 rounded-xl bg-slate-950 border border-slate-800/80 font-mono text-xs text-slate-200 whitespace-pre-wrap leading-relaxed max-h-[60vh] overflow-y-auto">
                    {caseResult.response_content || (
                      <span className="text-slate-500 italic">No output recorded (case may have failed before generation).</span>
                    )}
                  </div>
                </div>
              )}

              {activeTab === 'prompt' && (
                <div className="space-y-4">
                  <span className="text-xs font-semibold text-slate-300 uppercase tracking-wider block">
                    Rendered Prompt Messages ({caseResult.rendered_prompt?.length || 0})
                  </span>
                  {caseResult.rendered_prompt && caseResult.rendered_prompt.length > 0 ? (
                    caseResult.rendered_prompt.map((msg, idx) => (
                      <div key={idx} className="rounded-xl border border-slate-800 bg-slate-950/60 overflow-hidden">
                        <div className="px-3 py-1.5 bg-slate-900 border-b border-slate-800/80 flex items-center justify-between text-[11px]">
                          <span className="font-semibold uppercase tracking-wider text-brand-400">
                            Role: {msg.role}
                          </span>
                          <span className="text-slate-500 font-mono">Message #{idx + 1}</span>
                        </div>
                        <div className="p-3 font-mono text-xs text-slate-300 whitespace-pre-wrap leading-relaxed">
                          {msg.content}
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="text-xs text-slate-500 italic">No rendered messages available.</p>
                  )}
                </div>
              )}

              {activeTab === 'assertions' && (
                <div className="space-y-3">
                  <span className="text-xs font-semibold text-slate-300 uppercase tracking-wider block">
                    Evaluated Assertions ({assertions.length})
                  </span>
                  {assertions.length === 0 ? (
                    <p className="text-xs text-slate-500 italic">No assertions configured or evaluated for this test case.</p>
                  ) : (
                    assertions.map((asr) => {
                      const isPassed = asr.status === 'PASSED';
                      return (
                        <div
                          key={asr.id}
                          className={`p-4 rounded-xl border ${
                            isPassed
                              ? 'bg-emerald-950/20 border-emerald-800/40'
                              : 'bg-rose-950/20 border-rose-800/40'
                          } space-y-2`}
                        >
                          <div className="flex items-center justify-between">
                            <div className="flex items-center gap-2">
                              {isPassed ? (
                                <CheckCircle className="w-4 h-4 text-emerald-400" />
                              ) : (
                                <XCircle className="w-4 h-4 text-rose-400" />
                              )}
                              <span className="text-sm font-semibold text-slate-200">
                                {asr.assertion_specification?.name || asr.assertion_type}
                              </span>
                            </div>
                            <span className="text-[11px] font-mono text-slate-400">
                              {asr.execution_time_ms.toFixed(1)}ms
                            </span>
                          </div>

                          {asr.failure_message && (
                            <p className="text-xs text-rose-300 bg-rose-950/50 p-2.5 rounded-lg border border-rose-900/50">
                              {asr.failure_message}
                            </p>
                          )}

                          <details className="text-[11px] text-slate-400">
                            <summary className="cursor-pointer hover:text-slate-300">
                              View Specification
                            </summary>
                            <pre className="mt-2 p-2 rounded bg-slate-950 border border-slate-800 font-mono text-[10px] text-slate-300 overflow-x-auto">
                              {JSON.stringify(asr.assertion_specification, null, 2)}
                            </pre>
                          </details>
                        </div>
                      );
                    })
                  )}
                </div>
              )}

              {activeTab === 'attempts' && (
                <div className="space-y-3">
                  <span className="text-xs font-semibold text-slate-300 uppercase tracking-wider block">
                    Provider Invocation Telemetry ({attempts.length})
                  </span>
                  {attempts.length === 0 ? (
                    <p className="text-xs text-slate-500 italic">No network attempts recorded.</p>
                  ) : (
                    attempts.map((att) => (
                      <div
                        key={att.id}
                        className="p-3.5 rounded-xl border border-slate-800 bg-slate-950/60 space-y-2 text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-slate-200">
                            Attempt #{att.attempt_number} ({att.provider} / {att.model})
                          </span>
                          <Badge status={att.status} />
                        </div>
                        <div className="grid grid-cols-3 gap-2 text-[11px] font-mono text-slate-400">
                          <span>Latency: {att.latency_ms}ms</span>
                          <span>HTTP: {att.http_status || '200'}</span>
                          <span>Cost: ${att.cost_usd || '0.000000'}</span>
                        </div>
                        {att.provider_request_id && (
                          <div className="text-[10px] font-mono text-slate-500">
                            Req ID: {att.provider_request_id}
                          </div>
                        )}
                        {att.error_message && (
                          <p className="text-xs text-rose-300 bg-rose-950/40 p-2 rounded border border-rose-900/50">
                            [{att.error_category}]: {att.error_message}
                          </p>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

