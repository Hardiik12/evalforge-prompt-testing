import React from 'react';
import { DollarSign, Layers, Info } from 'lucide-react';
import { ExecutionPricingSnapshot } from '../../types/execution';
import { formatCost, formatNumber } from '../../utils/formatters';

interface TokenCostCardProps {
  estimatedCost?: string | null;
  actualCost?: string | null;
  reservedBudget?: string | null;
  isSimulatedCost?: boolean;
  pricingSnapshot?: ExecutionPricingSnapshot | null;
  inputTokens?: number;
  outputTokens?: number;
  totalTokens?: number;
}

export const TokenCostCard: React.FC<TokenCostCardProps> = ({
  estimatedCost,
  actualCost,
  reservedBudget,
  isSimulatedCost = false,
  pricingSnapshot,
  inputTokens = 0,
  outputTokens = 0,
  totalTokens = 0,
}) => {
  const est = formatCost(estimatedCost, isSimulatedCost);
  const act = formatCost(actualCost, isSimulatedCost);
  const res = formatCost(reservedBudget, isSimulatedCost);

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
      <div className="flex items-center justify-between">
        <h4 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
          <DollarSign className="w-4 h-4 text-emerald-400" />
          Financial & Token Accounting
        </h4>
        <span
          className={`px-2 py-0.5 rounded text-[11px] font-medium border ${
            isSimulatedCost
              ? 'bg-amber-950/60 border-amber-800/60 text-amber-300'
              : 'bg-emerald-950/60 border-emerald-800/60 text-emerald-300'
          }`}
        >
          {isSimulatedCost ? 'Simulated Cost (Mock)' : 'Real Provider Billing'}
        </span>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="bg-slate-950/60 border border-slate-800/80 rounded-lg p-3">
          <span className="text-xs text-slate-400">Estimated Cost</span>
          <div className="text-lg font-mono font-bold text-slate-100 mt-1">{est.formatted}</div>
          <span className="text-[10px] text-slate-400">Pre-execution bound</span>
        </div>

        <div className="bg-slate-950/60 border border-slate-800/80 rounded-lg p-3">
          <span className="text-xs text-slate-400">Actual Spend</span>
          <div className={`text-lg font-mono font-bold mt-1 ${isSimulatedCost ? 'text-amber-400' : 'text-emerald-400'}`}>
            {act.formatted}
          </div>
          <span className="text-[10px] text-slate-400">
            {isSimulatedCost ? '$0.00 actual currency' : 'Billed tokens spend'}
          </span>
        </div>

        <div className="bg-slate-950/60 border border-slate-800/80 rounded-lg p-3">
          <span className="text-xs text-slate-400">Reserved Budget</span>
          <div className="text-lg font-mono font-bold text-sky-400 mt-1">{res.formatted}</div>
          <span className="text-[10px] text-slate-400">Held during execution</span>
        </div>
      </div>

      <div className="pt-3 border-t border-slate-800/80 grid grid-cols-3 gap-2 text-center text-xs">
        <div>
          <span className="text-slate-400 block text-[11px]">Input Tokens</span>
          <span className="font-mono font-semibold text-slate-200 mt-0.5 block">
            {formatNumber(inputTokens)}
          </span>
        </div>
        <div>
          <span className="text-slate-400 block text-[11px]">Output Tokens</span>
          <span className="font-mono font-semibold text-slate-200 mt-0.5 block">
            {formatNumber(outputTokens)}
          </span>
        </div>
        <div>
          <span className="text-slate-400 block text-[11px]">Total Tokens</span>
          <span className="font-mono font-semibold text-brand-300 mt-0.5 block">
            {formatNumber(totalTokens || inputTokens + outputTokens)}
          </span>
        </div>
      </div>

      {pricingSnapshot && (
        <div className="bg-slate-950/40 rounded-lg p-2.5 text-[11px] text-slate-400 border border-slate-800/60 space-y-1">
          <div className="flex items-center gap-1.5 text-slate-300 font-medium">
            <Info className="w-3.5 h-3.5 text-slate-400" />
            <span>Pricing Snapshot: {pricingSnapshot.provider} / {pricingSnapshot.model}</span>
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-slate-400 font-mono text-[10px]">
            <span>Eff: {pricingSnapshot.effective_date}</span>
            <span>Ver: {pricingSnapshot.pricing_version}</span>
            <span>In: ${pricingSnapshot.input_rate_per_1k}/1k</span>
            <span>Out: ${pricingSnapshot.output_rate_per_1k}/1k</span>
          </div>
        </div>
      )}
    </div>
  );
};

