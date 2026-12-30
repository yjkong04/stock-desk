export async function api<T>(path: string, body?: unknown, timeoutMs?: number): Promise<T> {
  const ctrl = new AbortController();
  const timer = timeoutMs ? setTimeout(() => ctrl.abort(), timeoutMs) : undefined;
  let res: Response;
  let data;
  try {
    res = await fetch(path, body === undefined ? { cache: "no-store", signal: ctrl.signal } : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      keepalive: path === "/api/events",
      signal: ctrl.signal,
    });
    data = await res.json().catch(() => ({}));
    if (ctrl.signal.aborted) throw new Error("timeout");
  } catch {
    throw new Error(ctrl.signal.aborted ? "The server took too long to respond." : "Couldn't reach the server. Check your connection and try again.");
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) throw new Error(data.error ?? "Something went wrong. Try again.");
  return data as T;
}

export function track(event_name: string, payload: Record<string, unknown> = {}) {
  api("/api/events", { event_name, payload }).catch(() => undefined);
}
