import type { Prospect, ScoreBreakdown } from '../types/prospect';

interface ProspectCardProps {
  prospect: Prospect;
  onClick: () => void;
}

function parseBreakdown(raw: string): ScoreBreakdown {
  try {
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

function scoreColor(score: number): string {
  if (score >= 70) return 'score-high';
  if (score >= 40) return 'score-medium';
  return 'score-low';
}

function truncate(text: string, len: number): string {
  if (text.length <= len) return text;
  return text.slice(0, len) + '…';
}

function sourceBadge(source: string): string {
  if (source === 'reddit') return '🟠 Reddit';
  return '𝕏 X';
}

export default function ProspectCard({ prospect, onClick }: ProspectCardProps) {
  const { source, profile, post, analysis } = prospect;
  if (!analysis) return null;

  const breakdown = parseBreakdown(analysis.score_breakdown);
  const breakdownItems = [
    { label: 'ICP', max: 25, value: breakdown.icp },
    { label: 'Pain', max: 25, value: breakdown.pain },
    { label: 'Intent', max: 20, value: breakdown.intent },
    { label: 'Fit', max: 15, value: breakdown.fit },
    { label: 'Recency', max: 5, value: breakdown.recency },
    { label: 'Company', max: 10, value: breakdown.company },
  ].filter(b => b.value != null);

  return (
    <div className="prospect-card" onClick={onClick}>
      <div className="prospect-card-header">
        <div className={`prospect-score ${scoreColor(analysis.total_score)}`}>
          {analysis.total_score}
        </div>
        <div className="prospect-tags">
          <span className={`tag tag-intent-${analysis.intent_level.toLowerCase()}`}>
            {analysis.intent_level} Intent
          </span>
          <span className={`tag tag-fit-${analysis.spotnxt_fit.toLowerCase()}`}>
            {analysis.spotnxt_fit} Fit
          </span>
        </div>
      </div>

      <div className="prospect-username">
        <span className="prospect-source-badge">{sourceBadge(source)}</span>
        @{profile.username}
        {post.subreddit && <span className="prospect-subreddit"> in r/{post.subreddit}</span>}
      </div>
      <div className="prospect-name">
        {profile.name || 'Unknown'} · {profile.followers.toLocaleString()} followers
      </div>

      {analysis.pain_category !== 'None' && (
        <div className="prospect-pain">{analysis.pain_category}</div>
      )}

      <div className="prospect-text">{truncate(post.text, 200)}</div>

      <div className="prospect-meta">
        {post.likes > 0 && <span>♥ {post.likes.toLocaleString()}</span>}
        {post.replies > 0 && <span>↩ {post.replies}</span>}
        {post.views > 0 && <span>👁 {post.views.toLocaleString()}</span>}
        {post.posted_at && (
          <span>{new Date(post.posted_at).toLocaleDateString()}</span>
        )}
      </div>

      {analysis.reasoning && (
        <>
          <div className="prospect-reasoning-label">Why this matters</div>
          <div className="prospect-reasoning">{analysis.reasoning}</div>
        </>
      )}

      {breakdownItems.length > 0 && (
        <div className="prospect-breakdown">
          {breakdownItems.map(b => (
            <div key={b.label} className="breakdown-bar">
              <div className="breakdown-label">
                <span>{b.label}</span>
                <span>{b.value}/{b.max}</span>
              </div>
              <div className="breakdown-track">
                <div
                  className="breakdown-fill"
                  style={{ width: `${(b.value! / b.max) * 100}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="prospect-actions">
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          Score breakdown: ICP={breakdown.icp} Pain={breakdown.pain} Intent={breakdown.intent} Fit={breakdown.fit}
        </span>
        {post.url && (
          <a
            className="x-link"
            href={post.url}
            target="_blank"
            rel="noopener noreferrer"
            onClick={e => e.stopPropagation()}
          >
            {source === 'reddit' ? 'View on Reddit →' : 'View on X →'}
          </a>
        )}
      </div>
    </div>
  );
}
