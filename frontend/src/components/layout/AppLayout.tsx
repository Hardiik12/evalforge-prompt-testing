import React, { useEffect, useState } from 'react';
import { EnvironmentBanner } from './EnvironmentBanner';
import { Navigation, NavTab } from './Navigation';
import { PlayCircle, Activity, Sparkles } from 'lucide-react';
import { request } from '../../api/client';

interface AppLayoutProps {
  currentTab: NavTab;
  onTabChange: (tab: NavTab) => void;
  children: React.ReactNode;
}

export const AppLayout: React.FC<AppLayoutProps> = ({ currentTab, onTabChange, children }) => {
  const [backendHealthy, setBackendHealthy] = useState<boolean | null>(null);

  useEffect(() => {
    // Check health endpoint on mount
    fetch('/health')
      .then((res) => {
        if (res.ok) setBackendHealthy(true);
        else setBackendHealthy(false);
      })
      .catch(() => setBackendHealthy(false));
  }, []);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans">
      <EnvironmentBanner />

      <header className="border-b border-slate-800 bg-slate-900/50 backdrop-blur-md sticky top-0 z-40">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between h-16 gap-4">
            <div className="flex items-center gap-6">
              <div
                onClick={() => onTabChange('overview')}
                className="flex items-center gap-2.5 cursor-pointer group"
              >
                <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-brand-700 via-brand-600 to-indigo-500 flex items-center justify-center shadow-lg shadow-brand-900/30 group-hover:scale-105 transition-transform">
                  <Sparkles className="w-5 h-5 text-white" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-bold tracking-tight text-white text-base">EvalForge</span>
                    <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-brand-950 border border-brand-800 text-brand-300">
                      P04
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400 font-medium">Prompt Testing & Registry</p>
                </div>
              </div>

              <div className="hidden md:block h-6 w-px bg-slate-800" />

              <div className="hidden md:block">
                <Navigation currentTab={currentTab} onTabChange={onTabChange} />
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-mono border ${
                  backendHealthy === true
                    ? 'bg-emerald-950/60 border-emerald-800/60 text-emerald-400'
                    : backendHealthy === false
                    ? 'bg-rose-950/60 border-rose-800/60 text-rose-400'
                    : 'bg-slate-900 border-slate-800 text-slate-400'
                }`}
                title={backendHealthy ? 'FastAPI Backend Online (Port 8003)' : 'Backend Connection Offline'}
              >
                <Activity className="w-3.5 h-3.5" />
                <span>{backendHealthy ? 'Port 8003 Online' : 'Connecting...'}</span>
              </div>

              <button
                onClick={() => onTabChange('launcher')}
                className="flex items-center gap-2 px-3.5 py-2 rounded-lg text-sm font-semibold bg-brand-600 hover:bg-brand-500 text-white shadow-lg shadow-brand-900/30 transition-all hover:shadow-brand-800/40"
              >
                <PlayCircle className="w-4 h-4" />
                <span className="hidden sm:inline">New Execution</span>
              </button>
            </div>
          </div>

          <div className="md:hidden py-2 border-t border-slate-800/80">
            <Navigation currentTab={currentTab} onTabChange={onTabChange} />
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {children}
      </main>

      <footer className="border-t border-slate-800/80 bg-slate-950 py-6 text-center text-xs text-slate-400">
        <p>EvalForge Prompt Testing Framework • Phase 4 Dashboard & Frontend Integration • Port 8003</p>
      </footer>
    </div>
  );
};

