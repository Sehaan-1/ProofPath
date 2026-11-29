import { useEffect, useState } from 'react';
import { api } from '../lib/api';

type HealthState = 'checking' | 'ok' | 'down';

/**
 * Header status dot for the local FastAPI service. Polls `/health` on mount
 * and every 30 s so a backend restart is picked up without a page reload.
 */
export function ApiStatus() {
  const [state, setState] = useState<HealthState>('checking');

  useEffect(() => {
    let cancelled = false;
    const probe = async () => {
      try {
        await api.health();
        if (!cancelled) setState('ok');
      } catch {
        if (!cancelled) setState('down');
      }
    };
    void probe();
    const interval = window.setInterval(() => void probe(), 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, []);

  const label =
    state === 'ok' ? 'API connected' : state === 'down' ? 'API unreachable' : 'Checking API…';

  return (
    <span className={`api-status api-status--${state}`} role="status">
      <span className="api-status-dot" aria-hidden="true" />
      <span className="api-status-text">{label}</span>
    </span>
  );
}
