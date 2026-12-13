import { useCallback, useEffect, useState } from 'react';
import { ApiError } from './api';

export function Feedback({ loading, error, empty, retry }: { loading?: boolean; error?: string; empty?: string | false; retry?: () => void }) {
  return <>{loading && <p className="loading-line" role="status">Đang tải dữ liệu mới nhất…</p>}
    {error && <div className="message error" role="alert"><p>{error}</p><p>Dữ liệu trước đó có thể đã cũ. Hãy tải lại trước khi thao tác.</p>{retry && <button onClick={retry}>Thử tải lại</button>}</div>}
    {!loading && !error && empty && <div className="empty-state"><span aria-hidden="true">○</span><p>{empty}</p></div>}</>;
}

export function useResource<T>(key: string, loader: () => Promise<T>, pollMs = 0) {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<{ key: string; data: T | null; loading: boolean; error: string }>({ key, data: null, loading: true, error: '' });
  const refresh = useCallback(() => setRevision(value => value + 1), []);
  useEffect(() => {
    let stopped = false; let timer: ReturnType<typeof setTimeout>;
    setState(previous => ({ key, data: previous.key === key ? previous.data : null, loading: true, error: '' }));
    async function read() {
      try { const data = await loader(); if (!stopped) setState({ key, data, loading: false, error: '' }); }
      catch (error) { if (!stopped) setState(previous => ({ ...previous, data: error instanceof ApiError && [403, 404].includes(error.status) ? null : previous.data, loading: false, error: (error as Error).message })); }
      if (!stopped && pollMs) timer = setTimeout(read, pollMs);
    }
    void read();
    return () => { stopped = true; clearTimeout(timer); };
  }, [key, loader, pollMs, revision]);
  return { ...(state.key === key ? state : { data: null, loading: true, error: '' }), refresh };
}

export function useNow() {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  return now;
}
