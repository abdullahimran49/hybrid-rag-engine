"use client";

// Sticky product header: name, grounding tagline, live backend status dot.
// The dot polls /api/health; hover shows the indexed corpus size.

import { useEffect, useState } from "react";
import { fetchHealth } from "@/lib/api";
import type { Health } from "@/lib/types";

export default function Header() {
  const [health, setHealth] = useState<Health | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    const poll = () =>
      fetchHealth()
        .then((h) => alive && (setHealth(h), setFailed(false)))
        .catch(() => alive && setFailed(true));
    poll();
    const t = setInterval(poll, 30_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  const ok = !failed && health?.db;
  const title = ok
    ? `Connected — ${health!.parents.toLocaleString()} parent / ${health!.children.toLocaleString()} child chunks indexed`
    : "Backend unreachable";

  return (
    <header className="header">
      <div className="header-inner">
        <div className="brand">
          {/* logo mark */}
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
              <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
            </svg>
          </span>
          <div className="brand-text">
            <span className="brand-name">Handbook Assistant</span>
            <span className="brand-tagline">Grounded answers only — every claim cited, no hallucinations</span>
          </div>
        </div>
        <div className="status" title={title} aria-label={title}>
          <span className={`status-dot ${ok ? "ok" : "down"}`} aria-hidden="true" />
          <span className="status-label">{ok ? "Live" : "Offline"}</span>
        </div>
      </div>
    </header>
  );
}
