import { useState, useEffect, useCallback, useRef } from 'react';
import type { Prospect, ProspectFilters } from './types/prospect';
import { getHealth, getProspects, exportProspectsCsv } from './api/client';
import Navbar from './components/Navbar';
import Hero from './components/Hero';
import SummaryCards from './components/SummaryCards';
import FilterBar from './components/FilterBar';
import ProspectCard from './components/ProspectCard';
import ProspectModal from './components/ProspectModal';
import SearchProgress, { type SearchPhase } from './components/SearchProgress';

// Demo pipeline phase durations (ms)
const PHASE_DURATIONS: Record<SearchPhase, number> = {
  idle: 0,
  starting: 800,
  searching: 2000,
  fetching: 2500,
  analyzing: 3000,
  ranking: 1500,
  complete: 0,
  error: 0,
};

const PHASE_ORDER: SearchPhase[] = ['starting', 'searching', 'fetching', 'analyzing', 'ranking', 'complete'];

function App() {
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [allProspects, setAllProspects] = useState<Prospect[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedProspect, setSelectedProspect] = useState<Prospect | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [lastSynced, setLastSynced] = useState<string | null>(null);
  const [filters, setFilters] = useState<ProspectFilters>({
    status: 'analyzed',
    limit: 100,
  });

  // Demo search state
  const [searchPhase, setSearchPhase] = useState<SearchPhase>('idle');
  const [searchKeyword, setSearchKeyword] = useState('');
  const phaseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const checkHealth = useCallback(async () => {
    try {
      await getHealth();
      setBackendOnline(true);
    } catch {
      setBackendOnline(false);
    }
  }, []);

  const fetchProspects = useCallback(async (f: ProspectFilters) => {
    setLoading(true);
    setError(null);
    try {
      const data = await getProspects(f);
      setAllProspects(data);
      setLastSynced(new Date().toLocaleTimeString());
    } catch (err: any) {
      setError(err.message || 'Failed to load prospects');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    checkHealth();
    const interval = setInterval(checkHealth, 15000);
    return () => clearInterval(interval);
  }, [checkHealth]);

  useEffect(() => {
    // Don't fetch during an active search — let the polling handle it
    if (searchPhase !== 'idle' && searchPhase !== 'complete' && searchPhase !== 'error') return;
    fetchProspects(filters);
  }, [filters, fetchProspects, searchPhase]);

  // Cleanup timers on unmount
  useEffect(() => {
    return () => {
      if (phaseTimerRef.current) clearTimeout(phaseTimerRef.current);
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    };
  }, []);

  const handleSearch = (query: string) => {
    const keyword = query.trim() || '"Meta ads" "ROAS"';
    setSearchKeyword(keyword);
    setSearchPhase('starting');
    setError(null);

    // Start the demo pipeline phase progression
    let currentIdx = 0;

    const advancePhase = () => {
      currentIdx++;
      if (currentIdx >= PHASE_ORDER.length) return;

      const nextPhase = PHASE_ORDER[currentIdx];
      setSearchPhase(nextPhase);

      if (nextPhase !== 'complete' && nextPhase !== 'error') {
        phaseTimerRef.current = setTimeout(advancePhase, PHASE_DURATIONS[nextPhase]);
      } else if (nextPhase === 'complete') {
        // Pipeline finished — now fetch real results
        if (pollTimerRef.current) clearInterval(pollTimerRef.current);
        fetchProspects(filters);
      }
    };

    phaseTimerRef.current = setTimeout(advancePhase, PHASE_DURATIONS.starting);

    // Also poll the backend during the pipeline for real results
    let pollCount = 0;
    pollTimerRef.current = setInterval(async () => {
      pollCount++;
      try {
        const data = await getProspects({ ...filters, status: 'all' });
        if (data.length > 0 && data.some((p) => p.analysis !== null)) {
          // Real results found! Complete early and show them
          if (phaseTimerRef.current) clearTimeout(phaseTimerRef.current);
          setSearchPhase('complete');
          if (pollTimerRef.current) clearInterval(pollTimerRef.current);
          setAllProspects(data);
          setLastSynced(new Date().toLocaleTimeString());
        }
      } catch {
        // Backend might be busy — keep polling
      }
      if (pollCount > 30) {
        // Stop polling after 30 seconds
        if (pollTimerRef.current) clearInterval(pollTimerRef.current);
      }
    }, 1000);
  };

  // Client-side filtering by search query
  const prospects = (() => {
    if (!searchQuery.trim()) return allProspects;

    const q = searchQuery.toLowerCase();
    return allProspects.filter(p => {
      const analysis = p.analysis;
      const profile = p.profile;
      const post = p.post;

      const searchableText = [
        post.text,
        profile.username,
        profile.name,
        profile.bio,
        profile.location,
        profile.website,
        analysis?.pain_category,
        analysis?.pain_evidence,
        analysis?.intent_level,
        analysis?.spotnxt_fit,
        analysis?.company_fit,
        analysis?.reasoning,
        analysis?.disqualification_reason,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();

      return searchableText.includes(q);
    });
  })();

  const handleFilterChange = (newFilters: ProspectFilters) => {
    setFilters(prev => ({ ...prev, ...newFilters }));
  };

  const handleExportCsv = async () => {
    try {
      await exportProspectsCsv({ status: 'analyzed' });
    } catch (err: any) {
      setError(err.message || 'CSV export failed');
      setTimeout(() => setError(null), 4000);
    }
  };

  const handleRefresh = () => {
    fetchProspects(filters);
  };

  const isSearchRunning = searchPhase !== 'idle' && searchPhase !== 'complete' && searchPhase !== 'error';

  return (
    <>
      <Navbar backendOnline={backendOnline} lastSynced={lastSynced} />
      <main className="main">
        <Hero onSearch={handleSearch} loading={loading} searchState={searchPhase} />

        {/* Pipeline progress indicator */}
        {searchPhase !== 'idle' && (
          <SearchProgress phase={searchPhase} keyword={searchKeyword} />
        )}

        {backendOnline === false ? (
          <div className="state-message">
            <h3>Unable to connect to the Social Prospect Engine API.</h3>
            <p>Start the FastAPI server on port 8000 to load prospect data.</p>
          </div>
        ) : isSearchRunning ? (
          <div className="state-message">
            <div className="spinner" />
            <p>Pipeline is processing — results will appear here when ready.</p>
          </div>
        ) : loading ? (
          <div className="state-message">
            <div className="spinner" />
            <p>Analyzing prospects...</p>
          </div>
        ) : error ? (
          <div className="state-message">
            <h3>Error</h3>
            <p>{error}</p>
          </div>
        ) : allProspects.length === 0 ? (
          <div className="state-message">
            <h3>No analyzed prospects available yet.</h3>
            <p>
              The Social Prospect Engine hasn't completed any analysis yet.
              Run the worker pipeline (<code>py worker.py</code>) to start discovering prospects.
            </p>
          </div>
        ) : prospects.length === 0 ? (
          <div className="state-message">
            <h3>No matching prospects found</h3>
            <p>Try adjusting your search query or filters.</p>
          </div>
        ) : (
          <>
            <SummaryCards prospects={prospects} />
            <FilterBar
              filters={filters}
              onChange={handleFilterChange}
              onExportCsv={handleExportCsv}
              onRefresh={handleRefresh}
            />
            <div className="prospect-list">
              {prospects.map((p, i) => (
                <ProspectCard
                  key={p.post.id || i}
                  prospect={p}
                  onClick={() => setSelectedProspect(p)}
                />
              ))}
            </div>
          </>
        )}
      </main>

      {selectedProspect && (
        <ProspectModal
          prospect={selectedProspect}
          onClose={() => setSelectedProspect(null)}
        />
      )}

      {error && (
        <div className="error-toast" onClick={() => setError(null)}>
          {error}
        </div>
      )}
    </>
  );
}

export default App;
