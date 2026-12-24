import React, { useEffect, useState } from 'react';
import { FileCode, Lock, CheckCircle, Plus, Eye, PlayCircle, Layers, Sparkles, Terminal } from 'lucide-react';
import { PromptsApi } from '../api/prompts';
import { PromptFamilyResponse, PromptVersionResponse, RenderResponse } from '../types/prompt';
import { Badge } from '../components/common/Badge';
import { formatDate } from '../utils/formatters';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { ErrorAlert } from '../components/common/ErrorAlert';
import { Modal } from '../components/common/Modal';
import { EmptyState } from '../components/common/EmptyState';

interface PromptsPageProps {
  onSelectPromptForExecution: (familyId: string, versionId: string) => void;
}

export const PromptsPage: React.FC<PromptsPageProps> = ({ onSelectPromptForExecution }) => {
  const [families, setFamilies] = useState<PromptFamilyResponse[]>([]);
  const [selectedFamily, setSelectedFamily] = useState<PromptFamilyResponse | null>(null);
  const [versions, setVersions] = useState<PromptVersionResponse[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<PromptVersionResponse | null>(null);
  const [isLoadingFamilies, setIsLoadingFamilies] = useState<boolean>(true);
  const [isLoadingVersions, setIsLoadingVersions] = useState<boolean>(false);
  const [error, setError] = useState<any>(null);

  // Render modal state
  const [isRenderModalOpen, setIsRenderModalOpen] = useState<boolean>(false);
  const [renderVariables, setRenderVariables] = useState<Record<string, string>>({});
  const [renderResult, setRenderResult] = useState<RenderResponse | null>(null);
  const [isRendering, setIsRendering] = useState<boolean>(false);
  const [renderError, setRenderError] = useState<any>(null);

  const fetchFamilies = async () => {
    try {
      setIsLoadingFamilies(true);
      setError(null);
      const data = await PromptsApi.listFamilies({ limit: 100 });
      setFamilies(data);
      if (data.length > 0 && !selectedFamily) {
        setSelectedFamily(data[0]);
      }
    } catch (err) {
      setError(err);
    } finally {
      setIsLoadingFamilies(false);
    }
  };

  useEffect(() => {
    fetchFamilies();
  }, []);

  useEffect(() => {
    if (selectedFamily) {
      setIsLoadingVersions(true);
      PromptsApi.listVersions(selectedFamily.id)
        .then((data) => {
          setVersions(data);
          if (data.length > 0) {
            // Prefer published version, or latest version
            const pub = data.find((v) => v.status === 'PUBLISHED') || data[0];
            setSelectedVersion(pub);
          } else {
            setSelectedVersion(null);
          }
        })
        .catch((err) => setError(err))
        .finally(() => setIsLoadingVersions(false));
    }
  }, [selectedFamily]);

  const handleOpenRender = () => {
    if (!selectedVersion) return;
    const initialVars: Record<string, string> = {};
    selectedVersion.variable_definitions?.forEach((v) => {
      initialVars[v.name] = v.default_value !== undefined ? String(v.default_value) : 'Sample value';
    });
    setRenderVariables(initialVars);
    setRenderResult(null);
    setRenderError(null);
    setIsRenderModalOpen(true);
  };

  const handleExecuteRender = async () => {
    if (!selectedFamily || !selectedVersion) return;
    try {
      setIsRendering(true);
      setRenderError(null);
      const res = await PromptsApi.renderVersion(selectedFamily.id, selectedVersion.version_number, {
        variables: renderVariables,
      });
      setRenderResult(res);
    } catch (err) {
      setRenderError(err);
    } finally {
      setIsRendering(false);
    }
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white flex items-center gap-2">
            <FileCode className="w-5 h-5 text-brand-400" />
            Prompt Registry
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Cryptographically fingerprinted prompt templates. Published versions are permanently frozen and immutable.
          </p>
        </div>
      </div>

      {error && <ErrorAlert error={error} onRetry={fetchFamilies} />}

      {isLoadingFamilies ? (
        <LoadingSpinner message="Loading prompt families..." />
      ) : families.length === 0 ? (
        <EmptyState
          title="No Prompt Families Registered"
          description="Prompt families group versioned templates. Create one via API or seed script."
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Families Sidebar List */}
          <div className="lg:col-span-4 bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-lg space-y-1 p-2">
            <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Prompt Families ({families.length})
            </div>
            <div className="space-y-1 max-h-[70vh] overflow-y-auto">
              {families.map((fam) => {
                const isSelected = selectedFamily?.id === fam.id;
                return (
                  <button
                    key={fam.id}
                    onClick={() => setSelectedFamily(fam)}
                    className={`w-full text-left p-3 rounded-lg text-xs transition-colors ${
                      isSelected
                        ? 'bg-brand-600/20 border border-brand-500/40 text-slate-100'
                        : 'hover:bg-slate-800/60 border border-transparent text-slate-300'
                    }`}
                  >
                    <div className="font-semibold text-sm text-slate-100 flex items-center justify-between">
                      <span>{fam.name}</span>
                      <span className="font-mono text-[10px] text-slate-400">/{fam.slug}</span>
                    </div>
                    {fam.description && (
                      <p className="text-slate-400 text-xs mt-1 line-clamp-2">{fam.description}</p>
                    )}
                    <div className="flex items-center gap-2 mt-2 text-[10px] text-slate-400">
                      <span>Created {formatDate(fam.created_at)}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Versions and Content Detail */}
          <div className="lg:col-span-8 space-y-5">
            {isLoadingVersions ? (
              <LoadingSpinner message="Loading versions for family..." />
            ) : !selectedFamily ? null : versions.length === 0 ? (
              <EmptyState
                title="No Versions Registered"
                description={`Prompt family "${selectedFamily.name}" contains no versions.`}
              />
            ) : (
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-6 shadow-xl">
                {/* Version Selector Tabs */}
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
                  <div className="flex flex-wrap items-center gap-2">
                    {versions.map((ver) => {
                      const isSelected = selectedVersion?.id === ver.id;
                      return (
                        <button
                          key={ver.id}
                          onClick={() => setSelectedVersion(ver)}
                          className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-mono font-medium border transition-colors ${
                            isSelected
                              ? 'bg-slate-800 border-brand-500 text-white shadow'
                              : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:text-slate-200'
                          }`}
                        >
                          <span>v{ver.version_number}</span>
                          <Badge status={ver.status} showDot={false} />
                        </button>
                      );
                    })}
                  </div>

                  {selectedVersion?.status === 'PUBLISHED' && (
                    <button
                      onClick={() => onSelectPromptForExecution(selectedFamily.id, selectedVersion.id)}
                      className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white shadow transition-all"
                    >
                      <PlayCircle className="w-3.5 h-3.5" />
                      Select for Execution
                    </button>
                  )}
                </div>

                {selectedVersion && (
                  <div className="space-y-6">
                    {/* Immutability Banner */}
                    {selectedVersion.status === 'PUBLISHED' ? (
                      <div className="p-3 rounded-lg bg-violet-950/40 border border-violet-800/60 flex items-center justify-between text-xs text-violet-200">
                        <div className="flex items-center gap-2">
                          <Lock className="w-4 h-4 text-violet-400 shrink-0" />
                          <span>
                            <strong>Permanently Immutable:</strong> Published on {formatDate(selectedVersion.published_at)}. Database triggers reject modifications.
                          </span>
                        </div>
                        <button
                          onClick={handleOpenRender}
                          className="flex items-center gap-1 px-2.5 py-1 rounded bg-violet-900/60 hover:bg-violet-800 text-violet-200 text-xs font-medium transition-colors"
                        >
                          <Terminal className="w-3.5 h-3.5" /> Dry-Run Render
                        </button>
                      </div>
                    ) : (
                      <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex items-center justify-between text-xs text-slate-300">
                        <span>Status: <Badge status={selectedVersion.status} /></span>
                        <button
                          onClick={handleOpenRender}
                          className="flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition-colors"
                        >
                          <Terminal className="w-3.5 h-3.5" /> Dry-Run Render
                        </button>
                      </div>
                    )}

                    {/* Fingerprint & Metadata */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs bg-slate-950/60 p-3.5 rounded-lg border border-slate-800">
                      <div>
                        <span className="text-slate-400 block text-[11px]">Cryptographic Fingerprint</span>
                        <code className="text-brand-300 font-mono text-[11px] break-all block mt-0.5">
                          {selectedVersion.prompt_fingerprint}
                        </code>
                      </div>
                      <div>
                        <span className="text-slate-400 block text-[11px]">Change Description</span>
                        <span className="text-slate-200 block mt-0.5">
                          {selectedVersion.change_summary || 'No change description provided'}
                        </span>
                      </div>
                    </div>

                    {/* Variables */}
                    <div>
                      <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                        Variable Schema ({selectedVersion.variable_definitions?.length || 0})
                      </h4>
                      {selectedVersion.variable_definitions && selectedVersion.variable_definitions.length > 0 ? (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {selectedVersion.variable_definitions.map((v) => (
                            <div
                              key={v.name}
                              className="p-2.5 rounded-lg border border-slate-800 bg-slate-950/40 text-xs flex items-center justify-between"
                            >
                              <div className="flex items-center gap-2">
                                <code className="text-brand-300 font-semibold">{v.name}</code>
                                <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 uppercase">
                                  {v.type}
                                </span>
                              </div>
                              <span className="text-[11px] text-slate-400">
                                {v.required ? (
                                  <span className="text-amber-400 font-medium">Required</span>
                                ) : (
                                  'Optional'
                                )}
                              </span>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-slate-500 italic">No variables required by this prompt template.</p>
                      )}
                    </div>

                    {/* Message Templates */}
                    <div className="space-y-3">
                      <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                        Template Messages ({selectedVersion.messages?.length || 0})
                      </h4>
                      {selectedVersion.messages?.map((msg, idx) => (
                        <div
                          key={idx}
                          className="rounded-xl border border-slate-800 bg-slate-950/70 overflow-hidden shadow-sm"
                        >
                          <div className="px-4 py-2 bg-slate-900/90 border-b border-slate-800 flex items-center justify-between text-xs">
                            <span className="font-semibold text-brand-400 uppercase tracking-wider">
                              Role: {msg.role}
                            </span>
                            <span className="text-[11px] font-mono text-slate-400">Message #{idx + 1}</span>
                          </div>
                          <div className="p-4 font-mono text-xs text-slate-200 whitespace-pre-wrap leading-relaxed">
                            {msg.template}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Dry-Run Render Modal */}
      <Modal
        isOpen={isRenderModalOpen}
        onClose={() => setIsRenderModalOpen(false)}
        title={`Dry-Run Prompt Render: ${selectedFamily?.name} (v${selectedVersion?.version_number})`}
        maxWidth="max-w-3xl"
        footer={
          <div className="flex items-center gap-3">
            <button
              onClick={() => setIsRenderModalOpen(false)}
              className="px-4 py-2 rounded-lg text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Close
            </button>
            <button
              onClick={handleExecuteRender}
              disabled={isRendering}
              className="flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-brand-600 hover:bg-brand-500 text-white disabled:opacity-50"
            >
              {isRendering ? <LoadingSpinner size="sm" message="" /> : <Sparkles className="w-3.5 h-3.5" />}
              Render Template
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-400">
            Provide values for template variables to test rendering and verify token estimation.
          </p>

          {renderError && <ErrorAlert error={renderError} />}

          {/* Variables Input Form */}
          {selectedVersion?.variable_definitions && selectedVersion.variable_definitions.length > 0 ? (
            <div className="space-y-3">
              <span className="text-xs font-semibold text-slate-300 uppercase tracking-wider block">
                Template Variables
              </span>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {selectedVersion.variable_definitions.map((v) => (
                  <div key={v.name} className="space-y-1">
                    <label className="text-xs font-medium text-slate-300 flex items-center justify-between">
                      <span>{v.name}</span>
                      <span className="text-[10px] text-slate-500 uppercase">{v.type}</span>
                    </label>
                    <input
                      type="text"
                      value={renderVariables[v.name] || ''}
                      onChange={(e) =>
                        setRenderVariables({ ...renderVariables, [v.name]: e.target.value })
                      }
                      placeholder={`Value for {{ ${v.name} }}`}
                      className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-200 focus:outline-none focus:border-brand-500"
                    />
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-400 italic">This template requires no variables.</p>
          )}

          {/* Render Result Output */}
          {renderResult && (
            <div className="space-y-3 pt-3 border-t border-slate-800">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-emerald-400 flex items-center gap-1.5">
                  <CheckCircle className="w-4 h-4" /> Render Successful
                </span>
                {renderResult.estimated_tokens && (
                  <span className="font-mono text-slate-400">
                    Estimated Tokens: <strong className="text-slate-200">{renderResult.estimated_tokens}</strong>
                  </span>
                )}
              </div>

              <div className="space-y-2">
                {renderResult.rendered_messages.map((m, i) => (
                  <div key={i} className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs font-mono">
                    <span className="font-bold uppercase text-brand-400 text-[10px] block mb-1">
                      {m.role}:
                    </span>
                    <p className="text-slate-200 whitespace-pre-wrap">{m.content}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </Modal>
    </div>
  );
};

