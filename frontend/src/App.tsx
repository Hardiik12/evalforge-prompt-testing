import React, { useState } from 'react';
import { AppLayout } from './components/layout/AppLayout';
import { NavTab } from './components/layout/Navigation';
import { OverviewPage } from './pages/OverviewPage';
import { PromptsPage } from './pages/PromptsPage';
import { DatasetsPage } from './pages/DatasetsPage';
import { LauncherPage } from './pages/LauncherPage';
import { ExecutionDetailsPage } from './pages/ExecutionDetailsPage';
import { AnalyticsPage } from './pages/AnalyticsPage';

export const App: React.FC = () => {
  const [currentTab, setCurrentTab] = useState<NavTab>('overview');
  const [selectedExecutionId, setSelectedExecutionId] = useState<string | null>(null);

  // Pre-selected parameters for launcher
  const [launcherParams, setLauncherParams] = useState<{
    familyId?: string;
    versionId?: string;
    suiteId?: string;
    snapshotId?: string;
  }>({});

  const handleSelectExecution = (id: string) => {
    setSelectedExecutionId(id);
    setCurrentTab('execution-details');
  };

  const handleNavigateToLauncher = () => {
    setCurrentTab('launcher');
  };

  const handleSelectPromptForExecution = (familyId: string, versionId: string) => {
    setLauncherParams((prev) => ({ ...prev, familyId, versionId }));
    setCurrentTab('launcher');
  };

  const handleSelectSnapshotForExecution = (suiteId: string, snapshotId: string) => {
    setLauncherParams((prev) => ({ ...prev, suiteId, snapshotId }));
    setCurrentTab('launcher');
  };

  const handleExecutionLaunched = (executionId: string) => {
    setSelectedExecutionId(executionId);
    setCurrentTab('execution-details');
  };

  return (
    <AppLayout currentTab={currentTab} onTabChange={setCurrentTab}>
      {currentTab === 'overview' && (
        <OverviewPage
          onSelectExecution={handleSelectExecution}
          onNavigateToLauncher={handleNavigateToLauncher}
        />
      )}

      {currentTab === 'prompts' && (
        <PromptsPage onSelectPromptForExecution={handleSelectPromptForExecution} />
      )}

      {currentTab === 'datasets' && (
        <DatasetsPage onSelectSnapshotForExecution={handleSelectSnapshotForExecution} />
      )}

      {currentTab === 'launcher' && (
        <LauncherPage
          initialFamilyId={launcherParams.familyId}
          initialVersionId={launcherParams.versionId}
          initialSuiteId={launcherParams.suiteId}
          initialSnapshotId={launcherParams.snapshotId}
          onExecutionLaunched={handleExecutionLaunched}
        />
      )}

      {currentTab === 'execution-details' && selectedExecutionId && (
        <ExecutionDetailsPage
          executionId={selectedExecutionId}
          onBack={() => setCurrentTab('overview')}
        />
      )}

      {currentTab === 'analytics' && <AnalyticsPage />}
    </AppLayout>
  );
};

export default App;

