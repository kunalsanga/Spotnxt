import type { Prospect } from '../types/prospect';

interface SummaryCardsProps {
  prospects: Prospect[];
}

export default function SummaryCards({ prospects }: SummaryCardsProps) {
  const total = prospects.length;
  const highIntent = prospects.filter(
    p => p.analysis?.intent_level === 'HIGH'
  ).length;
  const highFit = prospects.filter(
    p => p.analysis?.spotnxt_fit === 'HIGH'
  ).length;
  const scores = prospects
    .map(p => p.analysis?.total_score)
    .filter((s): s is number => s != null);
  const avgScore = scores.length
    ? Math.round(scores.reduce((sum, s) => sum + s, 0) / scores.length)
    : 0;
  const maxScore = scores.length ? Math.max(...scores) : 0;

  return (
    <div className="summary-grid">
      <div className="summary-card">
        <div className="label">Total Prospects</div>
        <div className="value accent">{total}</div>
      </div>
      <div className="summary-card">
        <div className="label">High Intent</div>
        <div className="value green">{highIntent}</div>
      </div>
      <div className="summary-card">
        <div className="label">Strong SpotNXT Fit</div>
        <div className="value green">{highFit}</div>
      </div>
      <div className="summary-card">
        <div className="label">Avg / Max Score</div>
        <div className="value">
          {avgScore} <span style={{ fontSize: 16, color: 'var(--text-muted)', fontWeight: 400 }}>/ {maxScore}</span>
        </div>
      </div>
    </div>
  );
}
