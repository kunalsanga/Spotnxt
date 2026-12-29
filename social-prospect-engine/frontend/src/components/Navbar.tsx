interface NavbarProps {
  backendOnline: boolean | null;
  lastSynced: string | null;
}

export default function Navbar({ backendOnline, lastSynced }: NavbarProps) {
  return (
    <nav className="navbar">
      <div className="navbar-brand">
        <span className="navbar-logo">SPOTNXT</span>
        <span className="navbar-subtitle">Social Prospect Engine</span>
      </div>
      <div className="navbar-right">
        <span className="live-badge">Live Demo</span>
        {lastSynced && (
          <div className="status-badge">
            Last synced: {lastSynced}
          </div>
        )}
        <div className="status-badge">
          <span className={`status-dot ${backendOnline === false ? 'offline' : ''}`} />
          {backendOnline === null
            ? 'Checking...'
            : backendOnline
            ? 'Backend Connected'
            : 'Backend Offline'}
        </div>
      </div>
    </nav>
  );
}
