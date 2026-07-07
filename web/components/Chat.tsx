"use client";

// The chat surface: message list, empty state with example chips, pinned
// composer, SSE wiring, and the shared source-drawer state.

import { useCallback, useEffect, useRef, useState } from "react";
import { fetchExamples, streamChat } from "@/lib/api";
import type { AssistantMessage, Message, Source } from "@/lib/types";
import MessageView from "./Message";
import SourceDrawer from "./SourceDrawer";

let nextId = 0;
const uid = () => `m${nextId++}`;

interface DrawerState {
  open: boolean;
  sources: Source[];
  activeMarker: number | null;
}

export default function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [examples, setExamples] = useState<string[]>([]);
  const [drawer, setDrawer] = useState<DrawerState>({ open: false, sources: [], activeMarker: null });
  const [hoveredMarker, setHoveredMarker] = useState<number | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    fetchExamples().then(setExamples).catch(() => setExamples([]));
  }, []);

  // keep the newest message in view as tokens stream in
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  const patchAssistant = useCallback((id: string, patch: Partial<AssistantMessage>) => {
    setMessages((ms) =>
      ms.map((m) => (m.id === id && m.role === "assistant" ? { ...m, ...patch } : m)),
    );
  }, []);

  const send = useCallback(
    (query: string) => {
      const q = query.trim();
      if (!q || busy) return;
      setBusy(true);
      setInput("");

      const history = messages
        .filter((m) => m.role === "user" || (m.role === "assistant" && m.text))
        .map((m) => ({ role: m.role, content: m.text }));

      const aid = uid();
      setMessages((ms) => [
        ...ms,
        { id: uid(), role: "user", text: q },
        { id: aid, role: "assistant", text: "", streaming: true },
      ]);

      let acc = "";
      streamChat(q, history, {
        onMeta: (meta) => patchAssistant(aid, { meta }),
        onToken: (t) => {
          acc += t;
          patchAssistant(aid, { text: acc });
        },
        onSources: (sources) => patchAssistant(aid, { sources }),
        onDone: (answerFound) => {
          patchAssistant(aid, { answerFound, streaming: false });
          setBusy(false);
          inputRef.current?.focus();
        },
        onError: (message) => {
          patchAssistant(aid, { error: message, streaming: false });
          setBusy(false);
        },
      }).catch((e) => {
        patchAssistant(aid, { error: String(e), streaming: false });
        setBusy(false);
      });
    },
    [busy, messages, patchAssistant],
  );

  // clicking a [n] pill opens the drawer on that message's sources
  const openDrawer = useCallback(
    (sources: Source[] | undefined, marker: number | null) => {
      if (!sources?.length) return;
      setDrawer({ open: true, sources, activeMarker: marker });
    },
    [],
  );

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send(input);
    }
  };

  const empty = messages.length === 0;

  return (
    <div className="chat">
      <main className={`messages${empty ? " empty" : ""}`} aria-live="polite">
        {empty ? (
          <div className="empty-state">
            <div className="empty-mark" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
                <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
              </svg>
            </div>
            <h1>Ask the handbook.</h1>
            <p className="empty-sub">
              Answers come straight from the GitLab Handbook, with every claim cited
              to its exact source. Off-topic questions go to the web — and when
              nothing grounded exists, it says so instead of guessing.
            </p>
            <div className="chips" role="list">
              {examples.map((q) => (
                <button key={q} type="button" role="listitem" className="chip" onClick={() => send(q)}>
                  {q}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="messages-inner">
            {messages.map((m) => (
              <MessageView
                key={m.id}
                msg={m}
                onMarkerClick={(n) => openDrawer(m.role === "assistant" ? m.sources : undefined, n)}
                onMarkerHover={setHoveredMarker}
              />
            ))}
            <div ref={endRef} />
          </div>
        )}
      </main>

      <footer className="composer">
        <div className="composer-inner">
          <textarea
            ref={inputRef}
            value={input}
            rows={1}
            placeholder="Ask about policies, benefits, leave…"
            aria-label="Ask a question"
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            disabled={busy}
          />
          <button
            type="button"
            className="send"
            onClick={() => send(input)}
            disabled={busy || !input.trim()}
            aria-label="Send question"
          >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="m5 12 14 0" /><path d="m13 5 7 7-7 7" />
            </svg>
          </button>
        </div>
        <p className="composer-hint">Enter to send · Shift+Enter for a new line</p>
      </footer>

      <SourceDrawer
        open={drawer.open}
        sources={drawer.sources}
        activeMarker={drawer.activeMarker}
        hoveredMarker={hoveredMarker}
        onClose={() => setDrawer((d) => ({ ...d, open: false }))}
      />
    </div>
  );
}
