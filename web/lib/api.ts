// Backend client. Base URL from NEXT_PUBLIC_API_BASE (no secrets here — the
// backend holds all keys).

import type { Health, Meta, Source } from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";

export async function fetchHealth(): Promise<Health> {
  const res = await fetch(`${API_BASE}/api/health`, { cache: "no-store" });
  if (!res.ok) throw new Error(`health ${res.status}`);
  return res.json();
}

export async function fetchExamples(): Promise<string[]> {
  const res = await fetch(`${API_BASE}/api/examples`, { cache: "no-store" });
  if (!res.ok) throw new Error(`examples ${res.status}`);
  return (await res.json()).examples;
}

export interface StreamCallbacks {
  onMeta: (meta: Meta) => void;
  onToken: (text: string) => void;
  onSources: (sources: Source[]) => void;
  onDone: (answerFound: boolean) => void;
  onError: (message: string) => void;
}

/**
 * POST /api/chat and dispatch its typed SSE events. EventSource can't POST,
 * so we parse the text/event-stream body off a fetch ReadableStream:
 * events are `event:`/`data:` line pairs separated by a blank line.
 */
export async function streamChat(
  query: string,
  history: { role: string; content: string }[],
  cb: StreamCallbacks,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, history }),
    });
  } catch {
    cb.onError("Can't reach the backend — is the API running on port 8000?");
    return;
  }
  if (!res.ok || !res.body) {
    cb.onError(`Backend error (HTTP ${res.status}).`);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";

  const dispatch = (block: string) => {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) return;
    const data = JSON.parse(dataLines.join("\n"));
    if (event === "meta") cb.onMeta(data);
    else if (event === "token") cb.onToken(data.text);
    else if (event === "sources") cb.onSources(data.sources);
    else if (event === "done") cb.onDone(data.answer_found);
    else if (event === "error") cb.onError(data.message);
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let m: RegExpMatchArray | null;
    // consume every complete (blank-line-terminated) event in the buffer
    while ((m = buf.match(/\r?\n\r?\n/))) {
      const idx = m.index!;
      dispatch(buf.slice(0, idx));
      buf = buf.slice(idx + m[0].length);
    }
  }
  if (buf.trim()) dispatch(buf);
}
