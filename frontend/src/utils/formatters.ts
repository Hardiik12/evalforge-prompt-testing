/**
 * Formatters for display in the EvalForge Dashboard.
 */

export function formatDate(dateString?: string | null): string {
  if (!dateString) return '—';
  try {
    const d = new Date(dateString);
    if (isNaN(d.getTime())) return dateString;
    return d.toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
  } catch {
    return dateString;
  }
}

export function formatDuration(durationSeconds?: number | null): string {
  if (durationSeconds === undefined || durationSeconds === null) return '—';
  if (durationSeconds < 1) {
    return `${Math.round(durationSeconds * 1000)}ms`;
  }
  if (durationSeconds < 60) {
    return `${durationSeconds.toFixed(2)}s`;
  }
  const mins = Math.floor(durationSeconds / 60);
  const secs = (durationSeconds % 60).toFixed(1);
  return `${mins}m ${secs}s`;
}

export function formatCost(
  cost?: string | number | null,
  isSimulated: boolean = false
): { formatted: string; label: string; isSimulated: boolean } {
  if (cost === undefined || cost === null || cost === '') {
    return { formatted: '$0.000000', label: isSimulated ? 'Simulated' : 'Actual', isSimulated };
  }
  const num = typeof cost === 'string' ? parseFloat(cost) : cost;
  const formatted = isNaN(num) ? '$0.000000' : `$${num.toFixed(6)}`;
  return {
    formatted,
    label: isSimulated ? 'Simulated ($0.00 spend)' : 'Actual USD spend',
    isSimulated,
  };
}

export function formatNumber(num?: number | null): string {
  if (num === undefined || num === null) return '0';
  return new Intl.NumberFormat('en-US').format(num);
}

export function getStatusColor(status?: string): {
  bg: string;
  text: string;
  border: string;
  dot: string;
} {
  switch (status?.toUpperCase()) {
    case 'COMPLETED':
    case 'SUCCESS':
    case 'PASSED':
      return {
        bg: 'bg-emerald-950/60',
        text: 'text-emerald-400',
        border: 'border-emerald-800/60',
        dot: 'bg-emerald-400',
      };
    case 'COMPLETED_WITH_FAILURES':
      return {
        bg: 'bg-amber-950/60',
        text: 'text-amber-400',
        border: 'border-amber-800/60',
        dot: 'bg-amber-400',
      };
    case 'RUNNING':
      return {
        bg: 'bg-sky-950/60',
        text: 'text-sky-400',
        border: 'border-sky-800/60',
        dot: 'bg-sky-400 animate-pulse',
      };
    case 'QUEUED':
    case 'PENDING':
      return {
        bg: 'bg-slate-900',
        text: 'text-slate-400',
        border: 'border-slate-800',
        dot: 'bg-slate-500',
      };
    case 'CANCELLED':
      return {
        bg: 'bg-zinc-900',
        text: 'text-zinc-400',
        border: 'border-zinc-800',
        dot: 'bg-zinc-500',
      };
    case 'FAILED':
    case 'ERROR':
      return {
        bg: 'bg-rose-950/60',
        text: 'text-rose-400',
        border: 'border-rose-800/60',
        dot: 'bg-rose-400',
      };
    case 'PUBLISHED':
      return {
        bg: 'bg-violet-950/60',
        text: 'text-violet-400',
        border: 'border-violet-800/60',
        dot: 'bg-violet-400',
      };
    case 'DRAFT':
      return {
        bg: 'bg-slate-900',
        text: 'text-slate-300',
        border: 'border-slate-700',
        dot: 'bg-slate-400',
      };
    case 'DEPRECATED':
      return {
        bg: 'bg-orange-950/60',
        text: 'text-orange-400',
        border: 'border-orange-800/60',
        dot: 'bg-orange-400',
      };
    default:
      return {
        bg: 'bg-slate-900',
        text: 'text-slate-400',
        border: 'border-slate-800',
        dot: 'bg-slate-400',
      };
  }
}

