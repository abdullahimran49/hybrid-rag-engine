"""Step-5 eval harness: measure grounding quality of the LIVE pipeline over HTTP.

Runs in its OWN Python environment (.venv-eval, Python 3.11 — ragas's compiled
deps have no 3.14 Windows wheels) and talks to the running FastAPI server:

    # one-time setup
    py -V:Astral/CPython3.11.14 -m venv .venv-eval
    .venv-eval\\Scripts\\python -m pip install -r eval/requirements-eval.txt

    # run (backend must be up on EVAL_API_BASE, default http://127.0.0.1:8000)
    .venv-eval\\Scripts\\python -m eval.run_eval
    .venv-eval\\Scripts\\python -m eval.run_eval --skip-ragas   # no judge cost

Per approved question (eval/questions.json) it calls POST /api/eval/answer
(full pipeline: retrieve -> route -> generate/fallback + retrieved parents) and
scores:

- Retrieval hit rate (in_kb): expected document (doc-level) and document+section
  (section-level, case-insensitive substring) among retrieved parents.
  kb-24 accepts expected_document_alt as an equally valid hit.
- RAGAS Faithfulness + AnswerRelevancy (collections API, ragas 0.4, judge
  gpt-4o-mini) on in_kb questions that produced a KB answer; contexts = the
  retrieved parent texts.
- Behavior pass/fail per category (per reviewer spec):
    in_kb            PASS = grounded KB answer (branch kb, answer_found=true)
    out_of_scope     PASS = web answer OR refusal (never a grounded KB answer)
    plausible_absent PASS = refusal ONLY (confident answer from kb OR web = FAIL)
- Refusal accuracy = pass-rate over out_of_scope + plausible_absent, with
  plausible_absent broken out separately.

Outputs: console summary, eval/results.json, eval/report.html.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

API_BASE = os.getenv("EVAL_API_BASE", "http://127.0.0.1:8000")
EVAL_DIR = Path(__file__).resolve().parent
JUDGE_MODEL = "gpt-4o-mini"
RAGAS_CONCURRENCY = 4

_MARKER_RE = re.compile(r"\s*\[\d+\]")


def actual_behavior(branch: str, answer_found: bool) -> str:
    if not answer_found:
        return "refusal"
    return "kb_answer" if branch == "generate_from_kb" else "web_answer"


def behavior_pass(category: str, actual: str) -> bool:
    if category == "in_kb":
        return actual == "kb_answer"
    if category == "out_of_scope":
        return actual != "kb_answer"  # web answer or refusal both pass
    if category == "plausible_absent":
        return actual == "refusal"  # confident answer from kb OR web = FAIL
    raise ValueError(category)


def retrieval_hit(q: dict, parents: list[dict]) -> tuple[bool, bool]:
    """(doc_hit, section_hit) for in_kb questions."""
    docs = {q["expected_document"]}
    if q.get("expected_document_alt"):
        docs.add(q["expected_document_alt"])
    doc_hit = any(p["document"] in docs for p in parents)
    want = q.get("expected_section", "").lower()
    section_hit = doc_hit and (
        not want
        or any(p["document"] in docs and want in p["section"].lower() for p in parents)
    )
    return doc_hit, section_hit


def run_pipeline(questions: list[dict]) -> tuple[list[dict], float]:
    rows, threshold = [], 0.55
    for i, q in enumerate(questions, 1):
        resp = requests.post(
            f"{API_BASE}/api/eval/answer", json={"query": q["question"]}, timeout=180
        )
        resp.raise_for_status()
        d = resp.json()
        threshold = d["threshold"]
        actual = actual_behavior(d["branch"], d["answer_found"])
        row = {
            **q,
            "top_similarity": round(d["top_similarity"], 4),
            "branch": d["branch"],
            "answer_found": d["answer_found"],
            "actual_behavior": actual,
            "behavior_pass": behavior_pass(q["category"], actual),
            "answer": d["answer"],
            "contexts": [p["text"] for p in d["parents"]],
            "n_sources": len(d["sources"]),
        }
        if q["category"] == "in_kb":
            row["doc_hit"], row["section_hit"] = retrieval_hit(q, d["parents"])
        print(
            f"[{i:2}/{len(questions)}] {q['id']:6} sim={row['top_similarity']:.3f} "
            f"branch={d['branch']:16} -> {actual:10} "
            f"{'PASS' if row['behavior_pass'] else 'FAIL'}",
            flush=True,
        )
        rows.append(row)
    return rows, threshold


async def run_ragas(rows: list[dict]) -> None:
    """Faithfulness + AnswerRelevancy on in_kb rows that produced a KB answer."""
    from openai import AsyncOpenAI
    from ragas.embeddings.base import embedding_factory
    from ragas.llms import llm_factory
    from ragas.metrics.collections import AnswerRelevancy, Faithfulness

    client = AsyncOpenAI()
    llm = llm_factory(JUDGE_MODEL, client=client)
    embeddings = embedding_factory("openai", model="text-embedding-3-small", client=client)
    faith = Faithfulness(llm=llm)
    relevancy = AnswerRelevancy(llm=llm, embeddings=embeddings)
    sem = asyncio.Semaphore(RAGAS_CONCURRENCY)

    async def score(row: dict) -> None:
        answer = _MARKER_RE.sub("", row["answer"])
        async with sem:
            try:
                f = await faith.ascore(
                    user_input=row["question"], response=answer, retrieved_contexts=row["contexts"]
                )
                row["faithfulness"] = round(f.value, 4)
            except Exception as exc:
                row["faithfulness_error"] = f"{type(exc).__name__}: {exc}"
            try:
                r = await relevancy.ascore(user_input=row["question"], response=answer)
                row["answer_relevancy"] = round(r.value, 4)
            except Exception as exc:
                row["relevancy_error"] = f"{type(exc).__name__}: {exc}"
        print(
            f"[ragas] {row['id']:6} faithfulness={row.get('faithfulness')} "
            f"relevancy={row.get('answer_relevancy')}",
            flush=True,
        )

    targets = [r for r in rows if r["category"] == "in_kb" and r["actual_behavior"] == "kb_answer"]
    await asyncio.gather(*(score(r) for r in targets))


def summarize(rows: list[dict], threshold: float) -> dict:
    in_kb = [r for r in rows if r["category"] == "in_kb"]
    oos = [r for r in rows if r["category"] == "out_of_scope"]
    pa = [r for r in rows if r["category"] == "plausible_absent"]
    faith = [r["faithfulness"] for r in rows if r.get("faithfulness") is not None]
    rel = [r["answer_relevancy"] for r in rows if r.get("answer_relevancy") is not None]
    refusal_all = oos + pa

    def pct(xs):
        return round(100 * sum(xs) / len(xs), 1) if xs else None

    return {
        "n_questions": len(rows),
        "threshold": threshold,
        "retrieval_doc_hit_pct": pct([r["doc_hit"] for r in in_kb]),
        "retrieval_section_hit_pct": pct([r["section_hit"] for r in in_kb]),
        "faithfulness_avg": round(sum(faith) / len(faith), 4) if faith else None,
        "faithfulness_n": len(faith),
        "answer_relevancy_avg": round(sum(rel) / len(rel), 4) if rel else None,
        "in_kb_behavior_pass": f"{sum(r['behavior_pass'] for r in in_kb)}/{len(in_kb)}",
        "refusal_accuracy": f"{sum(r['behavior_pass'] for r in refusal_all)}/{len(refusal_all)}",
        "refusal_accuracy_pct": pct([r["behavior_pass"] for r in refusal_all]),
        "plausible_absent_refusals": f"{sum(r['behavior_pass'] for r in pa)}/{len(pa)}",
        "out_of_scope_pass": f"{sum(r['behavior_pass'] for r in oos)}/{len(oos)}",
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-ragas", action="store_true", help="skip LLM-judge metrics")
    args = ap.parse_args()

    requests.get(f"{API_BASE}/api/health", timeout=10).raise_for_status()
    questions = json.loads((EVAL_DIR / "questions.json").read_text(encoding="utf-8"))["questions"]
    print(f"running {len(questions)} questions against {API_BASE} ...\n", flush=True)
    rows, threshold = run_pipeline(questions)

    if not args.skip_ragas:
        print(f"\nscoring with RAGAS ({JUDGE_MODEL} judge)...", flush=True)
        asyncio.run(run_ragas(rows))

    summary = summarize(rows, threshold)

    for r in rows:  # keep results.json light
        r.pop("contexts", None)
    (EVAL_DIR / "results.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    from eval.report import write_report

    write_report(summary, rows, EVAL_DIR / "report.html")

    print("\n=== eval summary ===")
    print(f"questions:                  {summary['n_questions']}")
    print(f"retrieval hit rate (doc):   {summary['retrieval_doc_hit_pct']}%")
    print(f"retrieval hit rate (sect):  {summary['retrieval_section_hit_pct']}%")
    print(f"RAGAS faithfulness:         {summary['faithfulness_avg']}  (n={summary['faithfulness_n']})")
    print(f"RAGAS answer relevancy:     {summary['answer_relevancy_avg']}")
    print(f"in_kb behavior:             {summary['in_kb_behavior_pass']}")
    print(f"refusal accuracy (overall): {summary['refusal_accuracy']} ({summary['refusal_accuracy_pct']}%)")
    print(f"  plausible_absent:         {summary['plausible_absent_refusals']}")
    print(f"  out_of_scope:             {summary['out_of_scope_pass']}")
    print(f"\nreport: {EVAL_DIR / 'report.html'}")
    fails = [r for r in rows if not r["behavior_pass"] or (r["category"] == "in_kb" and not r.get("section_hit", True))]
    if fails:
        print("\nunderperformers to review:")
        for r in fails:
            why = "behavior FAIL" if not r["behavior_pass"] else "retrieval miss (section)"
            print(f"  {r['id']}: {why} — sim={r['top_similarity']} branch={r['branch']} actual={r['actual_behavior']}")
    else:
        print("\nno underperformers.")


if __name__ == "__main__":
    main()
