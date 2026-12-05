import {useEffect, useState} from "react";

export function usePolling<T>(url: string | null) {
  const [result, setResult] = useState<{url: string; data?: T; error: boolean}>();
  useEffect(() => {
    if (!url) return;
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const requestUrl = url;
    async function load() {
      try {
        const response = await fetch(requestUrl, {signal: abort.signal});
        if (!response.ok) throw new Error();
        const data: T = await response.json();
        if (!abort.signal.aborted) setResult({url: requestUrl, data, error: false});
      } catch {
        if (!abort.signal.aborted) {
          setResult(previous => ({url: requestUrl, data: previous?.url === url ? previous.data : undefined, error: true}));
        }
      } finally {
        if (!abort.signal.aborted) timer = setTimeout(load, 20_000);
      }
    }
    void load();
    return () => {abort.abort(); clearTimeout(timer);};
  }, [url]);
  return result?.url === url ? result : undefined;
}
