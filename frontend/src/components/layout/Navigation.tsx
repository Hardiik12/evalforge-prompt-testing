import React from 'react';
import { LayoutDashboard, FileCode, Database, PlayCircle, BarChart3 } from 'lucide-react';

export type NavTab = 'overview' | 'prompts' | 'datasets' | 'launcher' | 'analytics' | 'execution-details';

interface NavigationProps {
  currentTab: NavTab;
  onTabChange: (tab: NavTab) => void;
}

export const Navigation: React.FC<NavigationProps> = ({ currentTab, onTabChange }) => {
  const navItems = [
    { id: 'overview' as NavTab, label: 'Overview', icon: LayoutDashboard },
    { id: 'prompts' as NavTab, label: 'Prompt Registry', icon: FileCode },
    { id: 'datasets' as NavTab, label: 'Test Datasets', icon: Database },
    { id: 'launcher' as NavTab, label: 'Launch Execution', icon: PlayCircle },
    { id: 'analytics' as NavTab, label: 'Analytics', icon: BarChart3 },
  ];

  return (
    <nav className="flex items-center gap-1 overflow-x-auto py-1">
      {navItems.map((item) => {
        const Icon = item.icon;
        const isActive = currentTab === item.id;
        return (
          <button
            key={item.id}
            onClick={() => onTabChange(item.id)}
            className={`flex items-center gap-2 px-3.5 py-2 rounded-lg text-sm font-medium transition-all shrink-0 ${
              isActive
                ? 'bg-brand-600/20 text-brand-300 border border-brand-500/30 shadow-sm'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900 border border-transparent'
            }`}
          >
            <Icon className={`w-4 h-4 ${isActive ? 'text-brand-400' : 'text-slate-400'}`} />
            {item.label}
          </button>
        );
      })}
    </nav>
  );
};

