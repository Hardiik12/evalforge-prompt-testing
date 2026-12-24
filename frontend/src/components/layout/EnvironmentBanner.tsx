import React from 'react';
import { ShieldAlert, Server } from 'lucide-react';

export const EnvironmentBanner: React.FC = () => {
  return (
    <div className="bg-amber-950/70 border-b border-amber-800/60 px-4 py-2 text-xs text-amber-200 flex items-center justify-between gap-4">
      <div className="flex items-center gap-2">
        <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0" />
        <span>
          <strong className="font-semibold text-amber-300">LOCAL DEVELOPMENT / CI MODE:</strong>{' '}
          Unauthenticated single-tenant environment (Backend Port: 8003). Background workers operate in-process and do not survive hard process restarts.
        </span>
      </div>
      <div className="hidden sm:flex items-center gap-3 shrink-0 text-[11px] text-amber-300/80 font-mono">
        <span className="flex items-center gap-1.5">
          <Server className="w-3.5 h-3.5" />
          evalforge-prompt-testing
        </span>
      </div>
    </div>
  );
};

