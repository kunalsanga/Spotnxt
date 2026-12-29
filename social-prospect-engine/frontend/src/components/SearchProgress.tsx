import { useEffect, useState } from 'react';

export type SearchPhase =
  | 'idle'
  | 'starting'
  | 'searching'
  | 'fetching'
  | 'analyzing'
  | 'ranking'
  | 'complete'
  | 'error';

interface SearchProgressProps {
  phase: SearchPhase;
  keyword: string;
}

const PHASES: { key: SearchPhase; label: string; description: string }[] = [
  { key: 'starting', label: 'Initializing pipeline', description: 'Connecting to Social Prospect Engine' },
  { key: 'searching', label: 'Searching social conversations', description: 'Scanning X/Twitter for relevant posts' },
  { key: 'fetching', label: 'Fetching posts', description: 'Retrieving post data and author profiles' },
  { key: 'analyzing', label: 'AI analysis', description: 'Evaluating pain points, intent, and fit' },
  { key: 'ranking', label: 'Ranking prospects', description: 'Scoring and sorting by relevance' },
  { key: 'complete', label: 'Complete', description: 'Results ready' },
];

export default function SearchProgress({ phase, keyword }: SearchProgressProps) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (phase === 'idle' || phase === 'complete' || phase === 'error') return;
    const timer = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [phase]);

  // Reset elapsed when phase changes back to idle
  useEffect(() => {
    if (phase === 'idle') setElapsed(0);
  }, [phase]);

  const formatTime = (s: number) => {
    const m = Math.floor(s / 60);
    const sec = s % 60;
    return m > 0 ? `${m}m ${sec}s` : `${sec}s`;
  };

  const currentIdx = PHASES.findIndex((p) => p.key === phase);

  if (phase === 'idle') return null;

  return (
    <div className="search-progress">
      <div className="progress-header">
        <div className="progress-title">
          <div className="spinner" />
          <span>
            {phase === 'complete' ? 'Search complete' : phase === 'error' ? 'Search failed' : 'Pipeline running'}
          </span>
        </div>
        <div className="progress-meta">
          {keyword && <span className="progress-keyword">"{keyword}"</span>}
          {phase !== 'complete' && phase !== 'error' && (
            <span className="progress-timer">{formatTime(elapsed)}</span>
          )}
        </div>
      </div>

      <div className="progress-steps">
        {PHASES.map((p, i) => {
          const status =
            phase === 'error' && i === currentIdx
              ? 'error'
              : i < currentIdx
                ? 'done'
                : i === currentIdx
                  ? 'active'
                  : 'pending';

          return (
            <div key={p.key} className={`progress-step ${status}`}>
              <div className="step-indicator">
                {status === 'done' ? (
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                ) : status === 'active' ? (
                  <div className="step-spinner" />
                ) : status === 'error' ? (
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </svg>
                ) : (
                  <div className="step-dot" />
                )}
              </div>
              <div className="step-content">
                <span className="step-label">{p.label}</span>
                <span className="step-desc">{p.description}</span>
              </div>
              {i < PHASES.length - 1 && <div className="step-connector" />}
            </div>
          );
        })}
      </div>

      {phase === 'complete' && (
        <div className="progress-note">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--green)" strokeWidth="2">
            <circle cx="12" cy="12" r="10" />
            <line x1="12" y1="8" x2="12" y2="12" />
            <line x1="12" y1="16" x2="12.01" y2="16" />
          </svg>
          <span>
            This was a demo pipeline animation. Run the worker (<code>py worker.py</code>) to execute a real search.
          </span>
        </div>
      )}
    </div>
  );
}
