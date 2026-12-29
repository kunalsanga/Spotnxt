import type { Prospect, ProspectFilters, HealthResponse } from '../types/prospect';

const BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

export async function getHealth(): Promise<HealthResponse> {
  const res = await fetch(`${BASE_URL}/`);
  if (!res.ok) throw new Error(`Health check failed: ${res.status}`);
  return res.json();
}

export async function getProspects(filters: ProspectFilters = {}): Promise<Prospect[]> {
  const params = new URLSearchParams();
  if (filters.min_score != null) params.set('min_score', String(filters.min_score));
  if (filters.intent_level) params.set('intent_level', filters.intent_level);
  if (filters.pain_category) params.set('pain_category', filters.pain_category);
  if (filters.spotnxt_fit) params.set('spotnxt_fit', filters.spotnxt_fit);
  if (filters.source) params.set('source', filters.source);
  if (filters.status) params.set('status', filters.status);
  if (filters.skip != null) params.set('skip', String(filters.skip));
  if (filters.limit != null) params.set('limit', String(filters.limit));

  const qs = params.toString();
  const url = `${BASE_URL}/api/prospects${qs ? '?' + qs : ''}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`API error: ${res.status}`);
  return res.json();
}

export async function exportProspectsCsv(filters: ProspectFilters = {}): Promise<void> {
  const params = new URLSearchParams();
  if (filters.status) params.set('status', filters.status);
  if (filters.source) params.set('source', filters.source);

  const qs = params.toString();
  const url = `${BASE_URL}/api/prospects/csv${qs ? '?' + qs : ''}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`CSV export failed: ${res.status}`);

  const blob = await res.blob();
  const disposition = res.headers.get('Content-Disposition') || '';
  const filenameMatch = disposition.match(/filename=([^;]+)/);
  const filename = filenameMatch ? filenameMatch[1] : `prospects_${Date.now()}.csv`;

  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(link.href);
}
