"use client";

// Source drawer — right-side panel on desktop, bottom sheet on mobile (CSS
// handles the switch). Shows every cited source with its document, section
// header path, chunk id, and an origin badge. Entry numbers match the [n]
// pills in the answer; the active/hovered entry is highlighted and scrolled
// into view.

import { useEffect, useRef } from "react";
import type { Source } from "@/lib/types";

interface Props {
  open: boolean;
  sources: Source[];
  activeMarker: number | null;
  hoveredMarker: number | null;
  onClose: () => void;
}

const basename = (p: string) => p.split("/").pop() ?? p;

function OriginBadge({ origin }: { origin: Source["origin"] }) {
  return origin === "kb" ? (
    <span className="origin-badge kb">📚 Handbook</span>
  ) : (
    <span className="origin-badge web">🌐 Web</span>
  );
}

function Entry({ s, active }: { s: Source; active: boolean }) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (active) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [active]);

  const isUrl = s.origin === "web" && /^https?:\/\//.test(s.document);
  return (
    <li ref={ref} id={`source-${s.marker}`} className={`source-entry${active ? " active" : ""}`}>
      <div className="source-entry-head">
        <span className="source-num">{s.marker}</span>
        <span className="source-doc" title={s.document}>
          {isUrl ? (
            <a href={s.document} target="_blank" rel="noreferrer">
              {new URL(s.document).hostname} ↗
            </a>
          ) : (
            basename(s.document)
          )}
        </span>
        <OriginBadge origin={s.origin} />
      </div>
      <div className="source-section">{s.section}</div>
      {!isUrl && <div className="source-path">{s.document}</div>}
      {s.chunk_id && <div className="source-chunk">chunk {s.chunk_id}</div>}
    </li>
  );
}

export default function SourceDrawer({ open, sources, activeMarker, hoveredMarker, onClose }: Props) {
  const closeRef = useRef<HTMLButtonElement>(null);

  // Esc closes; focus lands on the close button when opening.
  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const highlight = hoveredMarker ?? activeMarker;
  const kb = sources.filter((s) => s.origin === "kb");
  const web = sources.filter((s) => s.origin === "web");

  return (
    <>
      <div className={`drawer-overlay${open ? " open" : ""}`} onClick={onClose} aria-hidden="true" />
      <aside
        className={`drawer${open ? " open" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label="Cited sources"
        aria-hidden={!open}
      >
        <div className="drawer-head">
          <h2>Sources <span className="drawer-count">{sources.length}</span></h2>
          <button ref={closeRef} type="button" className="drawer-close" onClick={onClose} aria-label="Close sources panel">
            ✕
          </button>
        </div>
        <div className="drawer-body">
          {kb.length > 0 && (
            <section>
              <h3 className="drawer-group">From the handbook</h3>
              <ul className="source-list">
                {kb.map((s) => <Entry key={s.marker} s={s} active={highlight === s.marker} />)}
              </ul>
            </section>
          )}
          {web.length > 0 && (
            <section>
              <h3 className="drawer-group">From the web</h3>
              <ul className="source-list">
                {web.map((s) => <Entry key={s.marker} s={s} active={highlight === s.marker} />)}
              </ul>
            </section>
          )}
          {sources.length === 0 && <p className="drawer-empty">No sources for this answer.</p>}
        </div>
      </aside>
    </>
  );
}
