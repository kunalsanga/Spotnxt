import { useState } from 'react';
import type { SearchPhase } from './SearchProgress';

interface HeroProps {
  onSearch: (query: string) => void;
  loading?: boolean;
  searchState?: SearchPhase;
}

export default function Hero({ onSearch, loading, searchState }: HeroProps) {
  const [query, setQuery] = useState('');

  const isRunning = searchState && searchState !== 'idle' && searchState !== 'complete' && searchState !== 'error';

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!isRunning) {
      onSearch(query);
    }
  };

  return (
    <section className="hero">
      <h1>Find High-Intent Prospects from Social Conversations</h1>
      <p>
        Discover people actively discussing marketing problems and automatically
        identify pain points, buying intent, and SpotNXT fit.
      </p>
      <form onSubmit={handleSubmit}>
        <div className="search-row">
          <input
            type="text"
            className="search-input"
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="e.g. Meta ads ROAS problems..."
            disabled={isRunning}
          />
          <button type="submit" className="btn-primary" disabled={loading || isRunning}>
            {isRunning ? 'Searching...' : loading ? 'Loading...' : 'Search Prospects'}
          </button>
        </div>
      </form>
      <p className="search-note">
        {isRunning
          ? 'Pipeline is running — analyzing social conversations...'
          : 'Search across the latest analyzed prospects from the Social Prospect Engine.'}
      </p>
    </section>
  );
}
