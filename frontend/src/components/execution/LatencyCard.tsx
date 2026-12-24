import React from 'react';
import { Clock } from 'lucide-react';
import { LatencyMetrics } from '../../types/execution';

interface LatencyCardProps {
  metrics?: LatencyMetrics | null;
  durationSeconds?: number | null;
}

export const LatencyCard: React.FC<LatencyCardProps> = ({ metrics, durationSeconds }) => {
  if (!metrics) {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
        <h4 className="text-sm font-semibold text-slate-200 flex items-center gap-2 mb-3">
          <Clock className="w-4 h-4 text-sky-400" />
          Latency Percentiles
        </h4>
        <p className="text-xs text-slate-500">Latency metrics are calculated once test cases complete.</p>
      </div>
    );
  }

  const percentiles = [
    { label: 'Min', value: metrics.min_ms },
    { label: 'Median (P50)', value: metrics.p50_ms ?? metrics.median_ms ?? 0 },
    { label: 'Mean', value: metrics.mean_ms },
    { label: 'P90', value: metrics.p90_ms },
    { label: 'P95', value: metrics.p95_ms },
    { label: 'P99', value: metrics.p99_ms },
    { label: 'Max', value: metrics.max_ms },
  ];

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
      <div className="flex items-center justify-between">
        <h4 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
          <Clock className="w-4 h-4 text-sky-400" />
          Latency Percentiles
        </h4>
        {durationSeconds !== undefined && durationSeconds !== null && (
          <span className="text-xs font-mono text-slate-400">
            Total Run Duration: <strong className="text-slate-200">{durationSeconds.toFixed(2)}s</strong>
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-7 gap-2">
        {percentiles.map((p) => (
          <div key={p.label} className="bg-slate-950/60 border border-slate-800/80 rounded-lg p-2.5 text-center">
            <span className="text-[11px] text-slate-400 block truncate">{p.label}</span>
            <div className="text-sm font-mono font-bold text-slate-100 mt-1">
              {Math.round(p.value)} <span className="text-[10px] text-slate-400 font-sans">ms</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

