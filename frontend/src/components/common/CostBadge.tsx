import React from 'react';
import { formatCost } from '../../utils/formatters';
import { HelpCircle } from 'lucide-react';

interface CostBadgeProps {
  amount?: string | number | null;
  isSimulated?: boolean;
  type?: 'actual' | 'estimated' | 'reserved';
  className?: string;
}

export const CostBadge: React.FC<CostBadgeProps> = ({
  amount,
  isSimulated = false,
  type = 'actual',
  className = '',
}) => {
  const { formatted, label } = formatCost(amount, isSimulated);

  const prefix = type === 'estimated' ? 'Est: ' : type === 'reserved' ? 'Reserved: ' : '';

  return (
    <div className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-mono ${className} ${
      isSimulated
        ? 'bg-amber-950/40 text-amber-300 border border-amber-800/40'
        : 'bg-emerald-950/40 text-emerald-300 border border-emerald-800/40'
    }`} title={label}>
      <span className="font-semibold">{prefix}{formatted}</span>
      {isSimulated ? (
        <span className="px-1 py-0.2 bg-amber-500/20 text-amber-300 rounded text-[10px] font-sans font-medium uppercase tracking-wider">
          Simulated
        </span>
      ) : (
        <span className="px-1 py-0.2 bg-emerald-500/20 text-emerald-300 rounded text-[10px] font-sans font-medium uppercase tracking-wider">
          USD
        </span>
      )}
    </div>
  );
};

