import React, { useEffect, useState } from 'react';
import { PlayCircle, ShieldCheck, Cpu, Globe, AlertTriangle, Key, Layers, DollarSign, Settings, CheckCircle2, ArrowRight } from 'lucide-react';
import { PromptsApi } from '../api/prompts';
import { DatasetsApi } from '../api/datasets';
import { ExecutionsApi } from '../api/executions';
import { PromptFamilyResponse, PromptVersionResponse } from '../types/prompt';
import { SuiteSnapshotResponse, TestSuiteResponse } from '../types/dataset';
import { ExecutionRunCreate } from '../types/execution';
import { generateUUID } from '../utils/uuid';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { ErrorAlert } from '../components/common/ErrorAlert';
import { Modal } from '../components/common/Modal';

interface LauncherPageProps {
  initialFamilyId?: string;
  initialVersionId?: string;
  initialSuiteId?: string;
  initialSnapshotId?: string;
  onExecutionLaunched: (executionId: string) => void;
}

export const LauncherPage: React.FC<LauncherPageProps> = ({
  initialFamilyId,
  initialVersionId,
  initialSuiteId,
  initialSnapshotId,
  onExecutionLaunched,
}) => {
  // Catalogs
  const [families, setFamilies] = useState<PromptFamilyResponse[]>([]);
  const [publishedVersions, setPublishedVersions] = useState<PromptVersionResponse[]>([]);
  const [suites, setSuites] = useState<TestSuiteResponse[]>([]);
  const [snapshots, setSnapshots] = useState<SuiteSnapshotResponse[]>([]);

  // Selections
  const [selectedFamilyId, setSelectedFamilyId] = useState<string>(initialFamilyId || '');
  const [selectedVersionId, setSelectedVersionId] = useState<string>(initialVersionId || '');
  const [selectedSuiteId, setSelectedSuiteId] = useState<string>(initialSuiteId || '');
  const [selectedSnapshotId, setSelectedSnapshotId] = useState<string>(initialSnapshotId || '');

  // Provider & Model
  const [provider, setProvider] = useState<'mock' | 'openai'>('mock');
  const [model, setModel] = useState<string>('mock-model');

  // Execution Config
  const [maxBudgetUsd, setMaxBudgetUsd] = useState<string>('1.00');
  const [maxConcurrency, setMaxConcurrency] = useState<number>(5);
  const [perRequestTimeoutSeconds, setPerRequestTimeoutSeconds] = useState<number>(30);
  const [maxRetries, setMaxRetries] = useState<number>(3);
  const [allowAmbiguousRetries, setAllowAmbiguousRetries] = useState<boolean>(false);
  const [autoStart, setAutoStart] = useState<boolean>(true);

  // Idempotency Key
  const [idempotencyKey, setIdempotencyKey] = useState<string>('');

  // UI States
  const [isLoadingCatalogs, setIsLoadingCatalogs] = useState<boolean>(true);
  const [isPreflightModalOpen, setIsPreflightModalOpen] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<any>(null);
  const [conflictRunId, setConflictRunId] = useState<string | null>(null);

  // Initialize catalogs
  useEffect(() => {
    setIsLoadingCatalogs(true);
    setError(null);
    setIdempotencyKey(generateUUID());

    Promise.all([
      PromptsApi.listFamilies({ limit: 100 }),
      DatasetsApi.listSuites({ limit: 100 }),
    ])
      .then(([famData, suiteData]) => {
        setFamilies(famData);
        setSuites(suiteData);

        if (famData.length > 0 && !selectedFamilyId) {
          setSelectedFamilyId(famData[0].id);
        }
        if (suiteData.length > 0 && !selectedSuiteId) {
          setSelectedSuiteId(suiteData[0].id);
        }
      })
      .catch((err) => setError(err))
      .finally(() => setIsLoadingCatalogs(false));
  }, []);

  // Fetch published versions when selected family changes
  useEffect(() => {
    if (selectedFamilyId) {
      PromptsApi.listVersions(selectedFamilyId, 'PUBLISHED')
        .then((data) => {
          setPublishedVersions(data);
          if (data.length > 0) {
            setSelectedVersionId(data[0].id);
          } else {
            setSelectedVersionId('');
          }
        })
        .catch(() => setPublishedVersions([]));
    }
  }, [selectedFamilyId]);

  // Fetch snapshots when selected suite changes
  useEffect(() => {
    if (selectedSuiteId) {
      DatasetsApi.listSuiteSnapshots(selectedSuiteId)
        .then((data) => {
          setSnapshots(data);
          if (data.length > 0) {
            setSelectedSnapshotId(data[0].id);
          } else {
            setSelectedSnapshotId('');
          }
        })
        .catch(() => setSnapshots([]));
    }
  }, [selectedSuiteId]);

  // Adjust model default on provider change
  const handleProviderChange = (newProvider: 'mock' | 'openai') => {
    setProvider(newProvider);
    if (newProvider === 'mock') {
      setModel('mock-model');
    } else {
      setModel('gpt-4o-mini');
    }
  };

  const selectedFamily = families.find((f) => f.id === selectedFamilyId);
  const selectedVersion = publishedVersions.find((v) => v.id === selectedVersionId);
  const selectedSuite = suites.find((s) => s.id === selectedSuiteId);
  const selectedSnapshot = snapshots.find((s) => s.id === selectedSnapshotId);

  const handleLaunchSubmit = async () => {
    if (!selectedVersionId || !selectedSnapshotId) return;

    try {
      setIsSubmitting(true);
      setError(null);
      setConflictRunId(null);

      const payload: ExecutionRunCreate = {
        prompt_version_id: selectedVersionId,
        snapshot_id: selectedSnapshotId,
        provider,
        model,
        idempotency_key: idempotencyKey.trim() || undefined,
        max_budget_usd: maxBudgetUsd ? parseFloat(maxBudgetUsd) : undefined,
        auto_start: autoStart,
        execution_config: {
          max_concurrency: maxConcurrency,
          per_request_timeout_seconds: perRequestTimeoutSeconds,
          max_retries: maxRetries,
          allow_ambiguous_retries: allowAmbiguousRetries,
        },
      };

      const result = await ExecutionsApi.create(payload);
      setIsPreflightModalOpen(false);
      onExecutionLaunched(result.id);
    } catch (err: any) {
      if (err.status === 409 || err.problem?.error_code === 'IDEMPOTENCY_PAYLOAD_CONFLICT') {
        setConflictRunId(err.problem?.details?.existing_execution_id || null);
      }
      setError(err);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-8 animate-in fade-in duration-200">
      {/* Page Title */}
      <div>
        <h2 className="text-xl font-bold text-white flex items-center gap-2">
          <PlayCircle className="w-5 h-5 text-brand-400" />
          Execution Launcher
        </h2>
        <p className="text-xs text-slate-400 mt-0.5">
          Dispatch an automated, reproducible prompt evaluation run binding an immutable prompt version and frozen dataset snapshot.
        </p>
      </div>

      {error && (
        <div className="space-y-3">
          <ErrorAlert error={error} />
          {conflictRunId && (
            <div className="p-4 rounded-xl bg-amber-950/40 border border-amber-800 text-amber-200 text-xs flex items-center justify-between">
              <div>
                <strong className="block font-semibold">Idempotency Key Conflict (HTTP 409):</strong>
                This key was previously used with different parameters. Existing execution ID:{' '}
                <code className="font-mono text-amber-300">{conflictRunId}</code>
              </div>
              <button
                onClick={() => onExecutionLaunched(conflictRunId)}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-800 hover:bg-amber-700 text-white font-semibold transition-colors"
              >
                <span>View Existing Run</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </div>
      )}

      {isLoadingCatalogs ? (
        <LoadingSpinner message="Loading registered prompts and datasets..." />
      ) : (
        <div className="space-y-6">
          {/* Section 1: Immutable Targets */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5 shadow-xl">
            <h3 className="text-sm font-bold uppercase tracking-wider text-slate-400 flex items-center gap-2">
              <Layers className="w-4 h-4 text-brand-400" />
              1. Select Evaluation Targets
            </h3>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              {/* Prompt Selector */}
              <div className="space-y-3">
                <label className="text-xs font-semibold text-slate-200 block">
                  Prompt Family & Published Version
                </label>
                <div className="space-y-2">
                  <select
                    value={selectedFamilyId}
                    onChange={(e) => setSelectedFamilyId(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-200 focus:outline-none focus:border-brand-500"
                  >
                    {families.map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.name} ({f.slug})
                      </option>
                    ))}
                  </select>

                  <select
                    value={selectedVersionId}
                    onChange={(e) => setSelectedVersionId(e.target.value)}
                    disabled={publishedVersions.length === 0}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-200 focus:outline-none focus:border-brand-500 disabled:opacity-50"
                  >
                    {publishedVersions.length === 0 ? (
                      <option value="">No published versions available</option>
                    ) : (
                      publishedVersions.map((v) => (
                        <option key={v.id} value={v.id}>
                          v{v.version_number} (Fingerprint: {v.prompt_fingerprint.slice(0, 16)}...)
                        </option>
                      ))
                    )}
                  </select>
                </div>
                {selectedVersion && (
                  <div className="p-3 bg-slate-950/60 rounded-lg border border-slate-800 text-[11px] text-slate-400 space-y-1">
                    <div>Template Messages: {selectedVersion.messages?.length || 0}</div>
                    <div>Required Variables: {selectedVersion.variable_definitions?.length || 0}</div>
                    <div className="font-mono text-[10px] truncate">FP: {selectedVersion.prompt_fingerprint}</div>
                  </div>
                )}
              </div>

              {/* Dataset Snapshot Selector */}
              <div className="space-y-3">
                <label className="text-xs font-semibold text-slate-200 block">
                  Test Suite & Frozen Snapshot
                </label>
                <div className="space-y-2">
                  <select
                    value={selectedSuiteId}
                    onChange={(e) => setSelectedSuiteId(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-200 focus:outline-none focus:border-brand-500"
                  >
                    {suites.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name} ({s.case_count} cases)
                      </option>
                    ))}
                  </select>

                  <select
                    value={selectedSnapshotId}
                    onChange={(e) => setSelectedSnapshotId(e.target.value)}
                    disabled={snapshots.length === 0}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-200 focus:outline-none focus:border-brand-500 disabled:opacity-50"
                  >
                    {snapshots.length === 0 ? (
                      <option value="">No frozen snapshots available</option>
                    ) : (
                      snapshots.map((s) => (
                        <option key={s.id} value={s.id}>
                          Snapshot v{s.snapshot_version} ({s.case_count} cases)
                        </option>
                      ))
                    )}
                  </select>
                </div>
                {selectedSnapshot && (
                  <div className="p-3 bg-slate-950/60 rounded-lg border border-slate-800 text-[11px] text-slate-400 space-y-1">
                    <div>Frozen Cases: {selectedSnapshot.case_count}</div>
                    <div>Version: v{selectedSnapshot.snapshot_version}</div>
                    <div className="font-mono text-[10px] truncate">FP: {selectedSnapshot.snapshot_fingerprint}</div>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Section 2: Provider Configuration */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5 shadow-xl">
            <h3 className="text-sm font-bold uppercase tracking-wider text-slate-400 flex items-center gap-2">
              <Cpu className="w-4 h-4 text-purple-400" />
              2. Provider & Model Selection
            </h3>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <button
                type="button"
                onClick={() => handleProviderChange('mock')}
                className={`p-4 rounded-xl border text-left transition-all ${
                  provider === 'mock'
                    ? 'bg-purple-950/40 border-purple-500 text-white shadow-lg shadow-purple-950/50'
                    : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                }`}
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="font-bold text-sm text-purple-300 flex items-center gap-2">
                    <Cpu className="w-4 h-4" /> Mock Provider
                  </span>
                  <span className="text-[10px] px-2 py-0.5 rounded bg-purple-900/60 text-purple-200 uppercase font-mono">
                    Deterministic
                  </span>
                </div>
                <p className="text-xs text-slate-400">
                  Zero external network calls. Simulated latency and cost. 100% reproducible for test suites.
                </p>
              </button>

              <button
                type="button"
                onClick={() => handleProviderChange('openai')}
                className={`p-4 rounded-xl border text-left transition-all ${
                  provider === 'openai'
                    ? 'bg-blue-950/40 border-blue-500 text-white shadow-lg shadow-blue-950/50'
                    : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                }`}
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="font-bold text-sm text-blue-300 flex items-center gap-2">
                    <Globe className="w-4 h-4" /> OpenAI Provider
                  </span>
                  <span className="text-[10px] px-2 py-0.5 rounded bg-amber-900/60 text-amber-200 uppercase font-mono">
                    Live / Unverified
                  </span>
                </div>
                <p className="text-xs text-slate-400">
                  Calls official OpenAI Chat Completions API. Requires OPENAI_API_KEY on backend host.
                </p>
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2">
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-200">Target Model Identifier</label>
                <input
                  type="text"
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-200 focus:outline-none focus:border-brand-500"
                  placeholder="e.g. mock-model, gpt-4o-mini"
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-200">Maximum Budget Limit (USD)</label>
                <div className="relative">
                  <span className="absolute left-3 top-2 text-xs font-mono text-slate-500">$</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={maxBudgetUsd}
                    onChange={(e) => setMaxBudgetUsd(e.target.value)}
                    className="w-full pl-7 pr-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-200 focus:outline-none focus:border-brand-500"
                    placeholder="1.00"
                  />
                </div>
              </div>
            </div>
          </div>

          {/* Section 3: Concurrency, Retries & Idempotency */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-5 shadow-xl">
            <h3 className="text-sm font-bold uppercase tracking-wider text-slate-400 flex items-center gap-2">
              <Settings className="w-4 h-4 text-sky-400" />
              3. Execution Concurrency & Idempotency
            </h3>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-200">Max Concurrency Limit</label>
                <input
                  type="number"
                  min="1"
                  max="50"
                  value={maxConcurrency}
                  onChange={(e) => setMaxConcurrency(parseInt(e.target.value) || 1)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-200 focus:outline-none focus:border-brand-500"
                />
                <span className="text-[10px] text-slate-500">Async workers (1 - 50)</span>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-200">Per-Request Timeout (sec)</label>
                <input
                  type="number"
                  min="1"
                  max="300"
                  value={perRequestTimeoutSeconds}
                  onChange={(e) => setPerRequestTimeoutSeconds(parseFloat(e.target.value) || 30)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-200 focus:outline-none focus:border-brand-500"
                />
                <span className="text-[10px] text-slate-500">Provider HTTP timeout</span>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-200">Max Retries</label>
                <input
                  type="number"
                  min="0"
                  max="5"
                  value={maxRetries}
                  onChange={(e) => setMaxRetries(parseInt(e.target.value) || 0)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-200 focus:outline-none focus:border-brand-500"
                />
                <span className="text-[10px] text-slate-500">Exponential backoff (0 - 5)</span>
              </div>
            </div>

            {/* Idempotency Key */}
            <div className="space-y-1.5 pt-2">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                  <Key className="w-3.5 h-3.5 text-brand-400" />
                  Idempotency Key (Database Enforced)
                </label>
                <button
                  type="button"
                  onClick={() => setIdempotencyKey(generateUUID())}
                  className="text-[11px] text-brand-400 hover:text-brand-300 underline"
                >
                  Generate New UUID
                </button>
              </div>
              <input
                type="text"
                value={idempotencyKey}
                onChange={(e) => setIdempotencyKey(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-200 focus:outline-none focus:border-brand-500"
                placeholder="UUID key for exactly-once claiming"
              />
              <span className="text-[10px] text-slate-500">
                Guarantees exactly-once execution run creation and dispatch under network retries.
              </span>
            </div>

            <div className="flex items-center gap-2 pt-2">
              <input
                type="checkbox"
                id="autoStart"
                checked={autoStart}
                onChange={(e) => setAutoStart(e.target.checked)}
                className="rounded border-slate-800 text-brand-600 focus:ring-brand-500"
              />
              <label htmlFor="autoStart" className="text-xs text-slate-300">
                Immediately dispatch background worker task on submission (Auto-Start)
              </label>
            </div>
          </div>

          {/* Launch Button */}
          <div className="flex items-center justify-end gap-3 pt-4">
            <button
              type="button"
              onClick={() => setIsPreflightModalOpen(true)}
              disabled={!selectedVersionId || !selectedSnapshotId}
              className="flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold bg-brand-600 hover:bg-brand-500 text-white shadow-xl shadow-brand-900/40 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <PlayCircle className="w-5 h-5" />
              Review Preflight & Submit Run
            </button>
          </div>
        </div>
      )}

      {/* Preflight Summary Modal */}
      <Modal
        isOpen={isPreflightModalOpen}
        onClose={() => setIsPreflightModalOpen(false)}
        title="Preflight Execution Summary"
        maxWidth="max-w-2xl"
        footer={
          <div className="flex items-center gap-3">
            <button
              onClick={() => setIsPreflightModalOpen(false)}
              className="px-4 py-2 rounded-lg text-xs font-medium text-slate-400 hover:bg-slate-800"
            >
              Back to Edit
            </button>
            <button
              onClick={handleLaunchSubmit}
              disabled={isSubmitting}
              className="flex items-center gap-2 px-5 py-2.5 rounded-lg text-xs font-semibold bg-brand-600 hover:bg-brand-500 text-white transition-all disabled:opacity-50"
            >
              {isSubmitting ? <LoadingSpinner size="sm" message="" /> : <CheckCircle2 className="w-4 h-4" />}
              Confirm & Dispatch Execution
            </button>
          </div>
        }
      >
        <div className="space-y-4 text-xs">
          <p className="text-slate-300">
            Please review the evaluation target parameters. Once submitted, the execution run and its results are immutable.
          </p>

          <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-3 font-mono">
            <div className="flex justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400 font-sans">Prompt Target:</span>
              <span className="text-slate-200">
                {selectedFamily?.name} (v{selectedVersion?.version_number})
              </span>
            </div>

            <div className="flex justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400 font-sans">Dataset Snapshot:</span>
              <span className="text-slate-200">
                {selectedSuite?.name} (v{selectedSnapshot?.snapshot_version}, {selectedSnapshot?.case_count} cases)
              </span>
            </div>

            <div className="flex justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400 font-sans">Provider & Model:</span>
              <span className={provider === 'mock' ? 'text-purple-300' : 'text-blue-300'}>
                {provider.toUpperCase()} / {model}
              </span>
            </div>

            <div className="flex justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400 font-sans">Max Budget Limit:</span>
              <span className="text-emerald-400">${maxBudgetUsd} USD</span>
            </div>

            <div className="flex justify-between border-b border-slate-900 pb-2">
              <span className="text-slate-400 font-sans">Concurrency / Retries:</span>
              <span className="text-slate-200">
                {maxConcurrency} workers • {maxRetries} retries • {perRequestTimeoutSeconds}s timeout
              </span>
            </div>

            <div className="flex justify-between">
              <span className="text-slate-400 font-sans">Idempotency Key:</span>
              <span className="text-slate-300 truncate max-w-[280px]">{idempotencyKey}</span>
            </div>
          </div>

          {provider === 'mock' ? (
            <div className="p-3 rounded-lg bg-purple-950/40 border border-purple-800/40 text-purple-200 text-xs">
              <strong>Mock Provider Notice:</strong> All responses will be generated deterministically in-process. Cost accounting is simulated ($0.00 actual expenditure).
            </div>
          ) : (
            <div className="p-3 rounded-lg bg-amber-950/40 border border-amber-800/40 text-amber-200 text-xs">
              <strong>Live Provider Notice:</strong> Network calls will be routed to OpenAI. If valid credentials are not configured in the host environment, requests will fail with authentication errors.
            </div>
          )}
        </div>
      </Modal>
    </div>
  );
};

