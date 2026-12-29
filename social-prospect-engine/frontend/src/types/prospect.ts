export interface ProspectProfile {
  username: string;
  name: string | null;
  followers: number;
  website: string | null;
  bio: string | null;
  location: string | null;
  profile_url: string;
}

export interface ProspectPost {
  id: string;
  text: string;
  url: string | null;
  posted_at: string | null;
  likes: number;
  replies: number;
  reposts: number;
  views: number;
  subreddit?: string | null;
}

export interface ScoreBreakdown {
  icp?: number;
  pain?: number;
  intent?: number;
  fit?: number;
  recency?: number;
  company?: number;
  disqualified?: boolean;
  reason?: string;
}

export interface ProspectAnalysis {
  total_score: number;
  pain_category: string;
  pain_evidence: string;
  intent_level: string;
  company_fit: string;
  spotnxt_fit: string;
  reasoning: string;
  score_breakdown: string;
  disqualification_reason: string | null;
  analyzed_at: string | null;
}

export interface Prospect {
  source: string;
  profile: ProspectProfile;
  post: ProspectPost;
  analysis: ProspectAnalysis | null;
}

export interface ProspectFilters {
  min_score?: number | null;
  intent_level?: string | null;
  pain_category?: string | null;
  spotnxt_fit?: string | null;
  source?: string | null;
  status?: string;
  skip?: number;
  limit?: number;
}

export interface HealthResponse {
  status: string;
  service: string;
}
