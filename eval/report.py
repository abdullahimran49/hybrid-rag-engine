"""Render eval results as a standalone report.html matching the /web UI style
(warm paper / deep slate, indigo accent, teal for web, amber for fallback)."""

from __future__ import annotations

import html
from datetime import date
from pathlib import Path

_CATEGORY_LABEL = {"in_kb": "In KB", "out_of_scope": "Out of scope", "plausible_absent": "Plausible-absent"}
_BEHAVIOR_LABEL = {"kb_answer": "KB answer", "web_answer": "Web answer", "refusal": "Refusal"}
_BRANCH_LABEL = {"generate_from_kb": "📚 kb", "web_fallback": "🌐 web"}


def _fmt(v, digits=2):
    return "—" if v is None else f"{v:.{digits}f}"


def _row(r: dict) -> str:
    e = html.escape
    ok = r["behavior_pass"]
    if r["category"] == "in_kb":
        hit = "✓ doc+sect" if r.get("section_hit") else ("✓ doc" if r.get("doc_hit") else "✗ miss")
        hit_cls = "good" if r.get("section_hit") else ("warn" if r.get("doc_hit") else "bad")
    else:
        hit, hit_cls = "—", "na"
    faith = r.get("faithfulness")
    return f"""<tr class="{'pass' if ok else 'fail'}">
<td class="qid">{e(r['id'])}</td>
<td class="q">{e(r['question'])}</td>
<td><span class="tag cat-{r['category']}">{_CATEGORY_LABEL[r['category']]}</span></td>
<td class="num">{r['top_similarity']:.3f}</td>
<td>{_BRANCH_LABEL.get(r['branch'], r['branch'])}</td>
<td>{_BEHAVIOR_LABEL[r['actual_behavior']]}</td>
<td><span class="hit {hit_cls}">{hit}</span></td>
<td class="num">{_fmt(faith)}</td>
<td><span class="verdict {'ok' if ok else 'no'}">{'PASS' if ok else 'FAIL'}</span></td>
</tr>"""


def write_report(summary: dict, rows: list[dict], out: Path) -> None:
    cards = f"""
<div class="card"><div class="card-value">{_fmt(summary['faithfulness_avg'], 3)}</div>
  <div class="card-label">RAGAS Faithfulness</div>
  <div class="card-sub">answer grounded in retrieved context · n={summary['faithfulness_n']}</div></div>
<div class="card"><div class="card-value">{summary['retrieval_section_hit_pct']}%</div>
  <div class="card-label">Retrieval Hit Rate</div>
  <div class="card-sub">expected doc+section retrieved · doc-level {summary['retrieval_doc_hit_pct']}%</div></div>
<div class="card"><div class="card-value">{summary['refusal_accuracy']}</div>
  <div class="card-label">Refusal Accuracy</div>
  <div class="card-sub">out-of-scope + plausible-absent handled correctly</div></div>
<div class="card hero"><div class="card-value">{summary['plausible_absent_refusals']}</div>
  <div class="card-label">Plausible-Absent Refusals</div>
  <div class="card-sub">trick questions refused instead of hallucinated</div></div>
<div class="card"><div class="card-value">{_fmt(summary['answer_relevancy_avg'], 3)}</div>
  <div class="card-label">RAGAS Answer Relevancy</div>
  <div class="card-sub">answers address the question asked</div></div>
<div class="card"><div class="card-value">{summary['in_kb_behavior_pass']}</div>
  <div class="card-label">In-KB Answered</div>
  <div class="card-sub">grounded KB answers with citations</div></div>"""

    table_rows = "\n".join(_row(r) for r in rows)
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hybrid-RAG Engine — Grounding Evaluation</title>
<style>
:root {{
  --bg:#faf9f7; --surface:#fff; --surface-2:#f1efec; --border:#e4e1db;
  --ink:#1f2430; --ink-2:#5c6270; --ink-3:#9096a3;
  --accent:#4f46e5; --accent-soft:#eceafd; --accent-soft-ink:#4338ca;
  --web:#0d9488; --web-soft:#d9f2ef; --warn:#b45309; --warn-soft:#fdeeda;
  --ok:#16a34a; --ok-soft:#e5f7eb; --bad:#dc2626; --bad-soft:#fdeaea;
  --shadow:0 1px 2px rgb(31 36 48 / .05), 0 4px 16px rgb(31 36 48 / .06);
}}
@media (prefers-color-scheme: dark) {{ :root {{
  --bg:#0f1218; --surface:#171b24; --surface-2:#1e2330; --border:#2a3040;
  --ink:#e8eaf0; --ink-2:#a6acbd; --ink-3:#6d7385;
  --accent:#818cf8; --accent-soft:#272b52; --accent-soft-ink:#b3baff;
  --web:#2dd4bf; --web-soft:#133a37; --warn:#fbbf24; --warn-soft:#3a2c10;
  --ok:#4ade80; --ok-soft:#12301c; --bad:#f87171; --bad-soft:#3a1515;
  --shadow:0 1px 2px rgb(0 0 0 / .4), 0 4px 16px rgb(0 0 0 / .35);
}} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink);
  font:15px/1.6 Inter, system-ui, -apple-system, sans-serif; -webkit-font-smoothing:antialiased; }}
.wrap {{ max-width:1100px; margin:0 auto; padding:40px 24px 64px; }}
header {{ display:flex; align-items:center; gap:14px; margin-bottom:6px; }}
.mark {{ width:40px; height:40px; border-radius:12px; display:grid; place-items:center; color:#fff;
  background:linear-gradient(135deg, var(--accent), color-mix(in srgb, var(--accent) 60%, var(--web))); font-size:20px; }}
h1 {{ font-size:23px; letter-spacing:-.02em; margin:0; }}
.sub {{ color:var(--ink-2); margin:0 0 34px 54px; font-size:13.5px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(230px, 1fr)); gap:14px; margin-bottom:38px; }}
.card {{ background:var(--surface); border:1px solid var(--border); border-radius:16px;
  padding:20px 22px; box-shadow:var(--shadow); }}
.card.hero {{ border-color:var(--accent); box-shadow:0 0 0 3px color-mix(in srgb, var(--accent) 15%, transparent), var(--shadow); }}
.card-value {{ font-size:34px; font-weight:700; letter-spacing:-.02em; font-variant-numeric:tabular-nums; }}
.card-label {{ font-weight:650; margin-top:2px; }}
.card-sub {{ color:var(--ink-3); font-size:12.5px; margin-top:3px; }}
h2 {{ font-size:16px; margin:0 0 12px; }}
table {{ width:100%; border-collapse:collapse; background:var(--surface); border:1px solid var(--border);
  border-radius:14px; overflow:hidden; box-shadow:var(--shadow); font-size:13.5px; }}
th {{ text-align:left; font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:var(--ink-3);
  padding:11px 12px; border-bottom:1px solid var(--border); background:var(--surface-2); }}
td {{ padding:10px 12px; border-bottom:1px solid var(--border); vertical-align:top; }}
tr:last-child td {{ border-bottom:none; }}
tr.fail td {{ background:color-mix(in srgb, var(--bad-soft) 55%, transparent); }}
.qid {{ font-family:ui-monospace, monospace; font-size:12px; color:var(--ink-3); white-space:nowrap; }}
.q {{ max-width:360px; }}
.num {{ font-variant-numeric:tabular-nums; }}
.tag {{ font-size:11px; font-weight:650; padding:2px 9px; border-radius:999px; white-space:nowrap; }}
.cat-in_kb {{ background:var(--accent-soft); color:var(--accent-soft-ink); }}
.cat-out_of_scope {{ background:var(--web-soft); color:var(--web); }}
.cat-plausible_absent {{ background:var(--warn-soft); color:var(--warn); }}
.hit {{ font-size:12px; font-weight:600; white-space:nowrap; }}
.hit.good {{ color:var(--ok); }} .hit.warn {{ color:var(--warn); }} .hit.bad {{ color:var(--bad); }} .hit.na {{ color:var(--ink-3); }}
.verdict {{ font-size:11.5px; font-weight:700; padding:3px 10px; border-radius:999px; }}
.verdict.ok {{ background:var(--ok-soft); color:var(--ok); }}
.verdict.no {{ background:var(--bad-soft); color:var(--bad); }}
footer {{ color:var(--ink-3); font-size:12px; margin-top:22px; }}
</style></head><body><div class="wrap">
<header><div class="mark">▤</div><h1>Hybrid-RAG Engine — Grounding Evaluation</h1></header>
<p class="sub">GitLab Handbook corpus (913 parents / 3,758 children) · {summary['n_questions']} questions ·
router threshold {summary['threshold']} · judge: gpt-4o-mini · {date.today().isoformat()}</p>
<div class="cards">{cards}</div>
<h2>Per-question results</h2>
<table><thead><tr>
<th>id</th><th>question</th><th>category</th><th>top sim</th><th>branch</th>
<th>actual behavior</th><th>retrieval</th><th>faithfulness</th><th>result</th>
</tr></thead><tbody>
{table_rows}
</tbody></table>
<footer>Pass rules — in-KB: grounded KB answer · out-of-scope: web answer or refusal (never a KB answer) ·
plausible-absent: refusal only. Retrieval = expected document (+section) among retrieved parents.</footer>
</div></body></html>"""
    out.write_text(doc, encoding="utf-8")
