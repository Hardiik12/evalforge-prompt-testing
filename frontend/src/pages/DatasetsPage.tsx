import React, { useEffect, useState } from 'react';
import { Database, ShieldCheck, Lock, CheckCircle, XCircle, FileSpreadsheet, Eye, PlayCircle, Layers, Fingerprint } from 'lucide-react';
import { DatasetsApi } from '../api/datasets';
import { SnapshotVerificationResult, SuiteCaseItemResponse, SuiteSnapshotResponse, TestSuiteResponse } from '../types/dataset';
import { formatDate } from '../utils/formatters';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { ErrorAlert } from '../components/common/ErrorAlert';
import { Modal } from '../components/common/Modal';
import { EmptyState } from '../components/common/EmptyState';

interface DatasetsPageProps {
  onSelectSnapshotForExecution: (suiteId: string, snapshotId: string) => void;
}

export const DatasetsPage: React.FC<DatasetsPageProps> = ({ onSelectSnapshotForExecution }) => {
  const [suites, setSuites] = useState<TestSuiteResponse[]>([]);
  const [selectedSuite, setSelectedSuite] = useState<TestSuiteResponse | null>(null);
  const [snapshots, setSnapshots] = useState<SuiteSnapshotResponse[]>([]);
  const [selectedSnapshot, setSelectedSnapshot] = useState<SuiteSnapshotResponse | null>(null);
  const [suiteCases, setSuiteCases] = useState<SuiteCaseItemResponse[]>([]);

  const [isLoadingSuites, setIsLoadingSuites] = useState<boolean>(true);
  const [isLoadingSnapshots, setIsLoadingSnapshots] = useState<boolean>(false);
  const [isLoadingCases, setIsLoadingCases] = useState<boolean>(false);
  const [error, setError] = useState<any>(null);

  // Verification state
  const [isVerifying, setIsVerifying] = useState<boolean>(false);
  const [verifyResult, setVerifyResult] = useState<SnapshotVerificationResult | null>(null);
  const [verifyError, setVerifyError] = useState<any>(null);

  // Inspect Snapshot Content Modal
  const [inspectContentOpen, setInspectContentOpen] = useState<boolean>(false);

  const fetchSuites = async () => {
    try {
      setIsLoadingSuites(true);
      setError(null);
      const data = await DatasetsApi.listSuites({ limit: 100 });
      setSuites(data);
      if (data.length > 0 && !selectedSuite) {
        setSelectedSuite(data[0]);
      }
    } catch (err) {
      setError(err);
    } finally {
      setIsLoadingSuites(false);
    }
  };

  useEffect(() => {
    fetchSuites();
  }, []);

  useEffect(() => {
    if (selectedSuite) {
      setIsLoadingSnapshots(true);
      setIsLoadingCases(true);
      setVerifyResult(null);

      Promise.all([
        DatasetsApi.listSuiteSnapshots(selectedSuite.id),
        DatasetsApi.listSuiteCases(selectedSuite.id),
      ])
        .then(([snapData, caseData]) => {
          setSnapshots(snapData);
          if (snapData.length > 0) {
            setSelectedSnapshot(snapData[0]);
          } else {
            setSelectedSnapshot(null);
          }
          setSuiteCases(caseData);
        })
        .catch((err) => setError(err))
        .finally(() => {
          setIsLoadingSnapshots(false);
          setIsLoadingCases(false);
        });
    }
  }, [selectedSuite]);

  const handleVerifyFingerprint = async () => {
    if (!selectedSnapshot) return;
    try {
      setIsVerifying(true);
      setVerifyError(null);
      const res = await DatasetsApi.verifySnapshot(selectedSnapshot.id);
      setVerifyResult(res);
    } catch (err) {
      setVerifyError(err);
    } finally {
      setIsVerifying(false);
    }
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white flex items-center gap-2">
            <Database className="w-5 h-5 text-brand-400" />
            Test Dataset Registry
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Editable test suites and immutable, cryptographically fingerprinted dataset snapshots.
          </p>
        </div>
      </div>

      {error && <ErrorAlert error={error} onRetry={fetchSuites} />}

      {isLoadingSuites ? (
        <LoadingSpinner message="Loading test suites..." />
      ) : suites.length === 0 ? (
        <EmptyState
          title="No Test Suites Registered"
          description="Test suites organize cases into evaluation benchmarks. Create one via API or seed data."
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Suites Sidebar */}
          <div className="lg:col-span-4 bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-lg p-2 space-y-1">
            <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Test Suites ({suites.length})
            </div>
            <div className="space-y-1 max-h-[70vh] overflow-y-auto">
              {suites.map((suite) => {
                const isSelected = selectedSuite?.id === suite.id;
                return (
                  <button
                    key={suite.id}
                    onClick={() => setSelectedSuite(suite)}
                    className={`w-full text-left p-3 rounded-lg text-xs transition-colors ${
                      isSelected
                        ? 'bg-brand-600/20 border border-brand-500/40 text-slate-100'
                        : 'hover:bg-slate-800/60 border border-transparent text-slate-300'
                    }`}
                  >
                    <div className="font-semibold text-sm text-slate-100 flex items-center justify-between">
                      <span>{suite.name}</span>
                      <span className="font-mono text-[10px] text-slate-400">
                        {suite.case_count} cases
                      </span>
                    </div>
                    {suite.description && (
                      <p className="text-slate-400 text-xs mt-1 line-clamp-2">{suite.description}</p>
                    )}
                    <div className="flex items-center gap-2 mt-2 text-[10px] text-slate-400">
                      <span>Updated {formatDate(suite.updated_at)}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Snapshots & Suite Details */}
          <div className="lg:col-span-8 space-y-6">
            {!selectedSuite ? null : (
              <div className="space-y-6">
                {/* Suite Info Banner */}
                <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 flex items-center justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-bold text-slate-100">{selectedSuite.name}</h3>
                      <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                        Editable Suite
                      </span>
                    </div>
                    <p className="text-xs text-slate-400 mt-1">
                      {selectedSuite.description || 'No description provided.'}
                    </p>
                  </div>
                  <div className="text-right text-xs">
                    <span className="font-mono font-bold text-slate-200 text-base">
                      {suiteCases.length || selectedSuite.case_count}
                    </span>
                    <span className="text-slate-400 block text-[11px]">Active Cases</span>
                  </div>
                </div>

                {/* Snapshots Section */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-5 shadow-xl">
                  <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                    <div>
                      <h4 className="text-sm font-bold text-slate-100 flex items-center gap-2">
                        <Lock className="w-4 h-4 text-violet-400" />
                        Immutable Suite Snapshots ({snapshots.length})
                      </h4>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Frozen point-in-time test datasets with cryptographic SHA-256 fingerprint verification.
                      </p>
                    </div>
                  </div>

                  {isLoadingSnapshots ? (
                    <LoadingSpinner message="Loading suite snapshots..." />
                  ) : snapshots.length === 0 ? (
                    <EmptyState
                      title="No Frozen Snapshots"
                      description="Create a snapshot from this suite to freeze its test cases for reproducible execution."
                    />
                  ) : (
                    <div className="space-y-4">
                      {/* Snapshot Selector Buttons */}
                      <div className="flex flex-wrap gap-2">
                        {snapshots.map((snap) => {
                          const isSelected = selectedSnapshot?.id === snap.id;
                          return (
                            <button
                              key={snap.id}
                              onClick={() => {
                                setSelectedSnapshot(snap);
                                setVerifyResult(null);
                              }}
                              className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-mono border transition-colors ${
                                isSelected
                                  ? 'bg-slate-800 border-brand-500 text-white shadow'
                                  : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:text-slate-200'
                              }`}
                            >
                              <span>Snapshot v{snap.snapshot_version}</span>
                              <span className="text-[10px] px-1.5 py-0.5 bg-slate-900 rounded text-slate-400">
                                {snap.case_count} cases
                              </span>
                            </button>
                          );
                        })}
                      </div>

                      {selectedSnapshot && (
                        <div className="space-y-4 p-4 rounded-xl bg-slate-950/80 border border-slate-800">
                          {/* Fingerprint & Provenance Details */}
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                            <div className="space-y-1">
                              <span className="text-slate-400 text-[11px] font-semibold uppercase tracking-wider block">
                                Cryptographic Fingerprint
                              </span>
                              <code className="text-brand-300 font-mono text-[11px] break-all block p-2 rounded bg-slate-900 border border-slate-800">
                                {selectedSnapshot.snapshot_fingerprint}
                              </code>
                            </div>

                            <div className="space-y-1">
                              <span className="text-slate-400 text-[11px] font-semibold uppercase tracking-wider block">
                                Provenance & Timestamp
                              </span>
                              <div className="p-2 rounded bg-slate-900 border border-slate-800 space-y-0.5 text-slate-300">
                                <div>Created: {formatDate(selectedSnapshot.created_at)}</div>
                                <div>
                                  Parent Snapshot:{' '}
                                  <code className="text-slate-400 font-mono text-[10px]">
                                    {selectedSnapshot.provenance_metadata?.parent_snapshot_id || 'root (none)'}
                                  </code>
                                </div>
                                <div>Author: {selectedSnapshot.provenance_metadata?.created_by || 'system'}</div>
                              </div>
                            </div>
                          </div>

                          {/* Action Buttons */}
                          <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-800">
                            <div className="flex items-center gap-2">
                              <button
                                onClick={handleVerifyFingerprint}
                                disabled={isVerifying}
                                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition-colors disabled:opacity-50"
                              >
                                {isVerifying ? (
                                  <LoadingSpinner size="sm" message="" />
                                ) : (
                                  <ShieldCheck className="w-4 h-4 text-emerald-400" />
                                )}
                                Verify Fingerprint Integrity
                              </button>

                              <button
                                onClick={() => setInspectContentOpen(true)}
                                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800"
                              >
                                <Eye className="w-3.5 h-3.5" />
                                Inspect Frozen Content
                              </button>
                            </div>

                            <button
                              onClick={() =>
                                onSelectSnapshotForExecution(selectedSuite.id, selectedSnapshot.id)
                              }
                              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white shadow transition-all"
                            >
                              <PlayCircle className="w-3.5 h-3.5" />
                              Select for Execution
                            </button>
                          </div>

                          {/* Verification Outcome */}
                          {verifyResult && (
                            <div
                              className={`p-3 rounded-lg border text-xs flex items-center justify-between ${
                                verifyResult.is_valid
                                  ? 'bg-emerald-950/40 border-emerald-800/60 text-emerald-200'
                                  : 'bg-rose-950/40 border-rose-800/60 text-rose-200'
                              }`}
                            >
                              <div className="flex items-center gap-2">
                                {verifyResult.is_valid ? (
                                  <CheckCircle className="w-4 h-4 text-emerald-400 shrink-0" />
                                ) : (
                                  <XCircle className="w-4 h-4 text-rose-400 shrink-0" />
                                )}
                                <span>
                                  <strong>
                                    {verifyResult.is_valid ? 'Integrity Verified:' : 'Integrity Mismatch:'}
                                  </strong>{' '}
                                  Stored content matches cryptographic digest ({verifyResult.fingerprint_version}).
                                </span>
                              </div>
                              <span className="font-mono text-[10px] text-slate-400">
                                {formatDate(verifyResult.verification_timestamp)}
                              </span>
                            </div>
                          )}

                          {verifyError && <ErrorAlert error={verifyError} />}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Active Test Cases in Suite */}
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4 shadow-xl">
                  <h4 className="text-sm font-bold text-slate-100 flex items-center gap-2">
                    <FileSpreadsheet className="w-4 h-4 text-slate-400" />
                    Suite Cases ({suiteCases.length})
                  </h4>

                  {isLoadingCases ? (
                    <LoadingSpinner message="Loading suite test cases..." />
                  ) : suiteCases.length === 0 ? (
                    <p className="text-xs text-slate-500 italic">No cases currently added to this suite.</p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left border-collapse text-xs">
                        <thead>
                          <tr className="border-b border-slate-800 text-slate-400 font-semibold uppercase tracking-wider text-[11px]">
                            <th className="py-2.5 px-3">Order</th>
                            <th className="py-2.5 px-3">Case Name</th>
                            <th className="py-2.5 px-3">Input Variables</th>
                            <th className="py-2.5 px-3">Tags</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {suiteCases.map((item) => (
                            <tr key={item.id} className="hover:bg-slate-800/30">
                              <td className="py-2.5 px-3 font-mono text-slate-400">
                                #{item.order_index + 1}
                              </td>
                              <td className="py-2.5 px-3 font-semibold text-slate-200">
                                {item.case.name}
                              </td>
                              <td className="py-2.5 px-3 font-mono text-slate-300 text-[11px]">
                                {JSON.stringify(item.case.input_variables)}
                              </td>
                              <td className="py-2.5 px-3">
                                {item.case.tags && item.case.tags.length > 0 ? (
                                  <div className="flex flex-wrap gap-1">
                                    {item.case.tags.map((t) => (
                                      <span
                                        key={t}
                                        className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-400"
                                      >
                                        {t}
                                      </span>
                                    ))}
                                  </div>
                                ) : (
                                  <span className="text-slate-600">—</span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Inspect Frozen Snapshot Content Modal */}
      <Modal
        isOpen={inspectContentOpen}
        onClose={() => setInspectContentOpen(false)}
        title={`Frozen Snapshot Content: v${selectedSnapshot?.snapshot_version}`}
        maxWidth="max-w-4xl"
      >
        <div className="space-y-4 text-xs font-mono">
          <div className="p-3 bg-slate-950 rounded-lg border border-slate-800 flex justify-between items-center text-slate-400 text-xs">
            <span>Snapshot ID: {selectedSnapshot?.id}</span>
            <span>Case Count: {selectedSnapshot?.case_count}</span>
          </div>
          <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 text-slate-300 max-h-[60vh] overflow-y-auto leading-relaxed text-[11px]">
            {JSON.stringify(selectedSnapshot?.snapshot_content, null, 2)}
          </pre>
        </div>
      </Modal>
    </div>
  );
};

