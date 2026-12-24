import React from 'react';
import { getStatusColor } from '../../utils/formatters';

interface BadgeProps {
  status: string;
  className?: string;
  showDot?: boolean;
}

export const Badge: React.FC<BadgeProps> = ({ status, className = '', showDot = true }) => {
  const color = getStatusColor(status);

  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${color.bg} ${color.text} ${color.border} ${className}`}
    >
      {showDot && <span className={`w-1.5 h-1.5 rounded-full ${color.dot}`} />}
      {status.replace(/_/g, ' ')}
    </span>
  );
};

