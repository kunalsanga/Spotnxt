import type { ProspectFilters } from '../types/prospect';

interface FilterBarProps {
  filters: ProspectFilters;
  onChange: (f: ProspectFilters) => void;
  onExportCsv: () => void;
  onRefresh: () => void;
}

export default function FilterBar({ filters, onChange, onExportCsv, onRefresh }: FilterBarProps) {
  return (
    <div className="filter-bar">
      <div className="filter-group">
        <label>Source</label>
        <select
          className="filter-select"
          value={filters.source ?? ''}
          onChange={e => onChange({ source: e.target.value || undefined })}
        >
          <option value="">All</option>
          <option value="x">X / Twitter</option>
          <option value="reddit">Reddit</option>
        </select>
      </div>

      <div className="filter-group">
        <label>Min Score</label>
        <select
          className="filter-select"
          value={filters.min_score ?? ''}
          onChange={e =>
            onChange({ min_score: e.target.value ? Number(e.target.value) : undefined })
          }
        >
          <option value="">All</option>
          <option value="30">30+</option>
          <option value="50">50+</option>
          <option value="70">70+</option>
          <option value="80">80+</option>
        </select>
      </div>

      <div className="filter-group">
        <label>Intent</label>
        <select
          className="filter-select"
          value={filters.intent_level ?? ''}
          onChange={e => onChange({ intent_level: e.target.value || undefined })}
        >
          <option value="">All</option>
          <option value="HIGH">HIGH</option>
          <option value="MEDIUM">MEDIUM</option>
          <option value="LOW">LOW</option>
        </select>
      </div>

      <div className="filter-group">
        <label>Pain Category</label>
        <select
          className="filter-select"
          value={filters.pain_category ?? ''}
          onChange={e => onChange({ pain_category: e.target.value || undefined })}
        >
          <option value="">All</option>
          <option value="ROAS Decline">ROAS Decline</option>
          <option value="CPA Increase">CPA Increase</option>
          <option value="Scaling Problems">Scaling Problems</option>
          <option value="Creative Fatigue">Creative Fatigue</option>
          <option value="Tracking/Attribution">Tracking/Attribution</option>
          <option value="CPM Increase">CPM Increase</option>
          <option value="None">None</option>
        </select>
      </div>

      <div className="filter-group">
        <label>SpotNXT Fit</label>
        <select
          className="filter-select"
          value={filters.spotnxt_fit ?? ''}
          onChange={e => onChange({ spotnxt_fit: e.target.value || undefined })}
        >
          <option value="">All</option>
          <option value="HIGH">HIGH</option>
          <option value="MEDIUM">MEDIUM</option>
          <option value="LOW">LOW</option>
        </select>
      </div>

      <div className="filter-spacer" />

      <button className="btn-secondary" onClick={onRefresh}>
        ↻ Refresh
      </button>
      <button className="btn-secondary" onClick={onExportCsv}>
        ↓ Export CSV
      </button>
    </div>
  );
}
