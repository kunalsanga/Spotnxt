import type { Prospect, ScoreBreakdown } from '../types/prospect';

interface ProspectModalProps {
  prospect: Prospect;
  onClose: () => void;
}

function parseBreakdown(raw: string): ScoreBreakdown {
  try {
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

function scoreColor(score: number): string {
  if (score >= 70) return 'var(--green)';
  if (score >= 40) return 'var(--yellow)';
  return 'var(--text-muted)';
}

function sourceLabel(source: string): string {
  if (source === 'reddit') return '🟠 Reddit';
  return '𝕏 X / Twitter';
}

export default function ProspectModal({ prospect, onClose }: ProspectModalProps) {
  const { source, profile, post, analysis } = prospect;
  const breakdown = analysis ? parseBreakdown(analysis.score_breakdown) : {};
  const breakdownItems = [
    { label: 'ICP', max: 25, value: breakdown.icp },
    { label: 'Pain', max: 25, value: breakdown.pain },
    { label: 'Intent', max: 20, value: breakdown.intent },
    { label: 'Fit', max: 15, value: breakdown.fit },
    { label: 'Recency', max: 5, value: breakdown.recency },
    { label: 'Company', max: 10, value: breakdown.company },
  ].filter(b => b.value != null);

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-panel" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Prospect Detail</h2>
          <button className="modal-close" onClick={onClose}>✕</button>
        </div>

        <div className="modal-body">
          {/* Score */}
          {analysis && (
            <div className="modal-section">
              <div className="modal-score-big" style={{ color: scoreColor(analysis.total_score) }}>
                {analysis.total_score}
              </div>
              <div style={{ display: 'flex', justifyContent: 'center', gap: 8 }}>
                <span className={`tag tag-intent-${analysis.intent_level.toLowerCase()}`}>
                  {analysis.intent_level} Intent
                </span>
                <span className={`tag tag-fit-${analysis.spotnxt_fit.toLowerCase()}`}>
                  {analysis.spotnxt_fit} Fit
                </span>
                {analysis.pain_category !== 'None' && (
                  <span className="prospect-pain">{analysis.pain_category}</span>
                )}
              </div>
            </div>
          )}

          {/* Source */}
          <div className="modal-section">
            <div className="modal-field">
              <span className="label">Source</span>
              <span className="value">{sourceLabel(source)}{post.subreddit ? ` · r/${post.subreddit}` : ''}</span>
            </div>
          </div>

          {/* Profile */}
          <div className="modal-section">
            <div className="modal-section-title">Profile</div>
            <div className="modal-field">
              <span className="label">Username</span>
              <span className="value">@{profile.username}</span>
            </div>
            <div className="modal-field">
              <span className="label">Name</span>
              <span className="value">{profile.name || '—'}</span>
            </div>
            <div className="modal-field">
              <span className="label">Followers</span>
              <span className="value">{profile.followers.toLocaleString()}</span>
            </div>
            <div className="modal-field">
              <span className="label">Bio</span>
              <span className="value">{profile.bio || '—'}</span>
            </div>
            <div className="modal-field">
              <span className="label">Website</span>
              <span className="value">
                {profile.website ? (
                  <a href={profile.website} target="_blank" rel="noopener noreferrer"
                     style={{ color: 'var(--accent)' }}>
                    {profile.website}
                  </a>
                ) : '—'}
              </span>
            </div>
            <div className="modal-field">
              <span className="label">Location</span>
              <span className="value">{profile.location || '—'}</span>
            </div>
          </div>

          {/* Original Post */}
          <div className="modal-section">
            <div className="modal-section-title">Original Post</div>
            <div className="modal-text-block">{post.text}</div>
            <div style={{ marginTop: 12 }}>
              <div className="modal-field">
                <span className="label">Posted</span>
                <span className="value">
                  {post.posted_at ? new Date(post.posted_at).toLocaleString() : '—'}
                </span>
              </div>
              <div className="modal-field">
                <span className="label">{source === 'reddit' ? 'Upvotes' : 'Likes'}</span>
                <span className="value">{post.likes.toLocaleString()}</span>
              </div>
              <div className="modal-field">
                <span className="label">{source === 'reddit' ? 'Comments' : 'Replies'}</span>
                <span className="value">{post.replies}</span>
              </div>
              {source !== 'reddit' && (
                <>
                  <div className="modal-field">
                    <span className="label">Reposts</span>
                    <span className="value">{post.reposts}</span>
                  </div>
                  <div className="modal-field">
                    <span className="label">Views</span>
                    <span className="value">{post.views.toLocaleString()}</span>
                  </div>
                </>
              )}
              {post.url && (
                <div className="modal-field">
                  <span className="label">URL</span>
                  <span className="value">
                    <a href={post.url} target="_blank" rel="noopener noreferrer"
                       style={{ color: 'var(--accent)' }}>
                      {source === 'reddit' ? 'View on Reddit →' : 'View on X →'}
                    </a>
                  </span>
                </div>
              )}
            </div>
          </div>

          {/* AI Analysis */}
          {analysis && (
            <div className="modal-section">
              <div className="modal-section-title">AI Analysis</div>
              <div className="modal-field">
                <span className="label">Pain Category</span>
                <span className="value">{analysis.pain_category}</span>
              </div>
              <div className="modal-field">
                <span className="label">Pain Evidence</span>
                <span className="value" style={{ fontSize: 12, lineHeight: 1.5 }}>
                  {analysis.pain_evidence || '—'}
                </span>
              </div>
              <div className="modal-field">
                <span className="label">Intent Level</span>
                <span className="value">{analysis.intent_level}</span>
              </div>
              <div className="modal-field">
                <span className="label">SpotNXT Fit</span>
                <span className="value">{analysis.spotnxt_fit}</span>
              </div>
              <div className="modal-field">
                <span className="label">Company Fit</span>
                <span className="value">{analysis.company_fit}</span>
              </div>

              {breakdownItems.length > 0 && (
                <div style={{ marginTop: 16 }}>
                  <div className="modal-section-title">Score Breakdown</div>
                  <div className="modal-breakdown-bars">
                    {breakdownItems.map(b => (
                      <div key={b.label}>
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
                </div>
              )}

              {analysis.reasoning && (
                <div style={{ marginTop: 16 }}>
                  <div className="modal-section-title">Reasoning</div>
                  <div className="modal-text-block">{analysis.reasoning}</div>
                </div>
              )}

              {analysis.disqualification_reason && (
                <div style={{ marginTop: 12 }}>
                  <div className="modal-section-title">Disqualification</div>
                  <div className="modal-text-block" style={{ borderColor: 'var(--red)' }}>
                    {analysis.disqualification_reason}
                  </div>
                </div>
              )}

              <div className="modal-field" style={{ marginTop: 12 }}>
                <span className="label">Analyzed At</span>
                <span className="value">
                  {analysis.analyzed_at
                    ? new Date(analysis.analyzed_at).toLocaleString()
                    : '—'}
                </span>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
