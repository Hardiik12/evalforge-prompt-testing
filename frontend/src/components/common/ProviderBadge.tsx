import React from 'react';
import { Cpu, Globe, AlertTriangle } from 'lucide-react';

interface ProviderBadgeProps {
  provider: string;
  model: string;
  isSimulated?: boolean;
  className?: string;
}

export const ProviderBadge: React.FC<ProviderBadgeProps> = ({
  provider,
  model,
  isSimulated = false,
  className = '',
}) => {
  const isMock = provider.toLowerCase() === 'mock';

  return (
    <div className={`inline-flex items-center gap-2 px-2.5 py-1 rounded-md text-xs border ${className} ${
      isMock
        ? 'bg-purple-950/40 border-purple-800/40 text-purple-300'
        : 'bg-blue-950/40 border-blue-800/40 text-blue-300'
    }`}>
      {isMock ? (
        <>
          <Cpu className="w-3.5 h-3.5 text-purple-400" />
          <span className="font-medium">Mock Provider</span>
          <span className="text-purple-400 font-mono">({model})</span>
          <span className="px-1.5 py-0.5 rounded bg-purple-900/50 text-[10px] text-purple-300 font-sans">
            Deterministic
          </span>
        </>
      ) : (
        <>
          <Globe className="w-3.5 h-3.5 text-blue-400" />
          <span className="font-medium">OpenAI</span>
          <span className="text-blue-400 font-mono">({model})</span>
          {isSimulated ? (
            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-900/50 text-[10px] text-amber-300 font-sans">
              <AlertTriangle className="w-2.5 h-2.5" /> Unverified
            </span>
          ) : (
            <span className="px-1.5 py-0.5 rounded bg-blue-900/50 text-[10px] text-blue-300 font-sans">
              Live
            </span>
          )}
        </>
      )}
    </div>
  );
};

