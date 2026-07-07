"use client";

// Renders assistant answer text: a light markdown subset (bold, inline code,
// bullet lists, paragraphs) plus the hero bit — [n] citation markers rendered
// as clickable superscript pills wired to the source drawer.

import { Fragment, type ReactNode } from "react";

interface Props {
  text: string;
  /** markers that have a real source attached (pills render only for these once sources arrive; while streaming, all markers get pills) */
  validMarkers: Set<number> | null;
  onMarkerClick: (marker: number) => void;
  onMarkerHover: (marker: number | null) => void;
}

// inline pass: **bold**, `code`, [n] markers
function renderInline(
  line: string,
  keyBase: string,
  { validMarkers, onMarkerClick, onMarkerHover }: Props,
): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*(.+?)\*\*|`([^`]+)`|\[(\d+)\]/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(line))) {
    if (m.index > last) out.push(line.slice(last, m.index));
    if (m[1] !== undefined) {
      out.push(<strong key={`${keyBase}-b${i}`}>{m[1]}</strong>);
    } else if (m[2] !== undefined) {
      out.push(<code key={`${keyBase}-c${i}`}>{m[2]}</code>);
    } else {
      const n = Number(m[3]);
      if (validMarkers === null || validMarkers.has(n)) {
        out.push(
          <button
            key={`${keyBase}-m${i}`}
            type="button"
            className="marker-pill"
            aria-label={`Show source ${n}`}
            onClick={() => onMarkerClick(n)}
            onMouseEnter={() => onMarkerHover(n)}
            onMouseLeave={() => onMarkerHover(null)}
            onFocus={() => onMarkerHover(n)}
            onBlur={() => onMarkerHover(null)}
          >
            {n}
          </button>,
        );
      } else {
        out.push(m[0]); // marker with no real source — render as plain text
      }
    }
    last = m.index + m[0].length;
    i++;
  }
  if (last < line.length) out.push(line.slice(last));
  return out;
}

export default function AnswerText(props: Props) {
  const { text } = props;
  // block pass: group consecutive "- " lines into lists, ### headings, paragraphs
  const lines = text.split("\n");
  const blocks: ReactNode[] = [];
  let list: ReactNode[] = [];

  const flushList = (key: string) => {
    if (list.length) {
      blocks.push(<ul key={key}>{list}</ul>);
      list = [];
    }
  };

  lines.forEach((raw, idx) => {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*]\s+(.*)/);
    if (bullet) {
      list.push(<li key={`li${idx}`}>{renderInline(bullet[1], `l${idx}`, props)}</li>);
      return;
    }
    flushList(`ul${idx}`);
    if (!line.trim()) return;
    const heading = line.match(/^#{1,4}\s+(.*)/);
    if (heading) {
      blocks.push(<p key={`h${idx}`} className="answer-heading">{renderInline(heading[1], `h${idx}`, props)}</p>);
      return;
    }
    blocks.push(<p key={`p${idx}`}>{renderInline(line, `p${idx}`, props)}</p>);
  });
  flushList("ul-end");

  return <Fragment>{blocks}</Fragment>;
}
