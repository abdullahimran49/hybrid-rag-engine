"use client";

// One chat message. Assistant messages carry: branch badge (from `meta`),
// streamed answer text with citation pills, a blinking cursor while streaming,
// and a compact clickable "Sources (N)" list once sources arrive.

import type { Message, Source } from "@/lib/types";
import AnswerText from "./AnswerText";

interface Props {
  msg: Message;
  onMarkerClick: (marker: number) => void;
  onMarkerHover: (marker: number | null) => void;
}

const BRANCH_BADGE = {
  kb: { icon: "📚", label: "Handbook" },
  web: { icon: "🌐", label: "Web" },
  fallback: { icon: "⚠️", label: "No match" },
} as const;

const basename = (p: string) => p.split("/").pop() ?? p;

function SourceRow({ s, onClick }: { s: Source; onClick: () => void }) {
  const isUrl = s.origin === "web" && /^https?:\/\//.test(s.document);
  return (
    <li>
      <button type="button" className="source-row" onClick={onClick} aria-label={`Open source ${s.marker}`}>
        <span className="source-num">{s.marker}</span>
        <span className="source-row-text">
          <span className="source-row-doc">{isUrl ? new URL(s.document).hostname : basename(s.document)}</span>
          <span className="source-row-section">{s.section}</span>
        </span>
        <span className={`origin-chip ${s.origin}`}>{s.origin === "kb" ? "Handbook" : "Web"}</span>
      </button>
    </li>
  );
}

export default function MessageView({ msg, onMarkerClick, onMarkerHover }: Props) {
  if (msg.role === "user") {
    return (
      <div className="msg-row user">
        <div className="bubble user">{msg.text}</div>
      </div>
    );
  }

  const badge = msg.meta ? BRANCH_BADGE[msg.meta.branch] : null;
  const validMarkers = msg.sources ? new Set(msg.sources.map((s) => s.marker)) : null;
  const refused = msg.answerFound === false;

  return (
    <div className="msg-row assistant">
      <div className="bubble assistant">
        {badge && msg.meta && (
          <span
            className={`branch-badge ${msg.meta.branch}`}
            title={`top similarity ${msg.meta.top_similarity.toFixed(4)} vs threshold ${msg.meta.threshold}`}
          >
            {badge.icon} {badge.label}
          </span>
        )}

        {msg.error ? (
          <p className="msg-error" role="alert">{msg.error}</p>
        ) : msg.text ? (
          <div className="answer">
            <AnswerText
              text={msg.text}
              validMarkers={validMarkers}
              onMarkerClick={onMarkerClick}
              onMarkerHover={onMarkerHover}
            />
            {msg.streaming && <span className="cursor" aria-hidden="true" />}
          </div>
        ) : (
          // waiting for the first token
          <span className="typing" aria-label="Assistant is thinking">
            <span /><span /><span />
          </span>
        )}

        {refused && !msg.error && !msg.streaming && (
          <p className="refusal-note">No grounded sources — refused rather than guessed.</p>
        )}

        {msg.sources && msg.sources.length > 0 && (
          <div className="sources-block">
            <span className="sources-title">Sources ({msg.sources.length})</span>
            <ul className="sources-list">
              {msg.sources.map((s) => (
                <SourceRow key={s.marker} s={s} onClick={() => onMarkerClick(s.marker)} />
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
