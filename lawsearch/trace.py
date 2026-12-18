"""Tracing: one row per question in the table `trace`, and a report over them.

    python -m lawsearch.trace              # totals per model, and the latest questions
    python -m lawsearch.trace --show 12    # everything about one question

Set TRACE_CONTENT=0 to leave out the question and the answer, since users may write personal things.
"""

import argparse
import json
import os
import sys
from datetime import date

import psycopg

from lawsearch.db import connect

# USD per 1M tokens (input, output including thinking), from the date given. Paid tier, standard.
# Source: https://ai.google.dev/gemini-api/docs/pricing, read 2026-12-17.
PRICES = {
    "gemini-3.8-flash": [(date(2026, 1, 1), 0.75, 3.75), (date(2027, 1, 1), 1.50, 7.50)],
    "gemini-3.6-flash": [(date(2026, 1, 1), 0.75, 3.75), (date(2027, 1, 1), 1.50, 7.50)],
}

COLUMNS = (
    "purpose", "question", "answer", "status", "error", "method", "embed_model", "sources", "retrieval_ms", "llm",
    "prompt_version", "llm_ms", "wait_ms", "retries", "input_tokens", "output_tokens", "thinking_tokens",
    "cost_usd", "abstained", "cited", "invented",
)  # fmt: skip


def cost_usd(llm: str, input_tokens: int, output_tokens: int, on: date | None = None) -> float | None:
    """List price of a call. None if we do not know the price: a guess would look like a fact."""
    on = on or date.today()
    valid = [p for p in PRICES.get(llm, []) if p[0] <= on]
    if not valid:
        return None
    _, price_in, price_out = max(valid)
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def save(conn, t: dict) -> int | None:
    """Stores one trace and returns its id. A problem here must never cost the user their answer, so it only warns."""
    row = dict(t)
    if os.environ.get("TRACE_CONTENT", "1") == "0":
        row["question"] = row["answer"] = None
    if row.get("sources") is not None:
        row["sources"] = json.dumps(row["sources"], ensure_ascii=False)
    names = [c for c in COLUMNS if row.get(c) is not None]
    try:
        conn.rollback()  # if the search itself failed, the transaction is broken and must be closed first
        (trace_id,) = conn.execute(
            f"INSERT INTO trace ({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))}) RETURNING id",
            [row[c] for c in names],
        ).fetchone()
        conn.commit()
        return trace_id
    except psycopg.Error as e:
        print(f"warning: trace not saved: {e}", file=sys.stderr)
        return None


def spent_today(conn) -> float:
    """List-price cost of today's calls (UTC), failed ones included: they are billed too."""
    return float(conn.execute("SELECT coalesce(sum(cost_usd), 0) FROM trace WHERE at >= date_trunc('day', now())").fetchone()[0])


def report(conn) -> None:
    print("Per model (cost at paid list price, also when the free tier was used)")
    for llm, n, failed, retried, p50, p95, tin, tout, think, cost, unpriced in conn.execute(
        """SELECT llm, count(*), count(*) FILTER (WHERE status = 'failed'), count(*) FILTER (WHERE retries <> '{}'),
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY retrieval_ms + llm_ms + wait_ms) FILTER (WHERE status = 'ok'),
                  percentile_cont(0.95) WITHIN GROUP (ORDER BY retrieval_ms + llm_ms + wait_ms) FILTER (WHERE status = 'ok'),
                  coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0), coalesce(sum(thinking_tokens), 0),
                  coalesce(sum(cost_usd), 0), count(*) FILTER (WHERE status = 'ok' AND cost_usd IS NULL)
           FROM trace GROUP BY llm ORDER BY llm"""
    ):
        print(f"  {llm}: {n} questions, {failed} failed, {retried} needed retries")
        if p50 is not None:
            print(f"    time: {p50 / 1000:.1f} s typical (median), {p95 / 1000:.1f} s for the slowest 5%")
        print(f"    tokens: {tin} in, {tout} out, {think} thinking")
        print(f"    cost: ${cost:.4f}" + (f" ({unpriced} answers without a known price)" if unpriced else ""))

    print("\nLatest")
    for id_, at, status, ms, cost, question, error in conn.execute(
        """SELECT id, to_char(at, 'MM-DD HH24:MI'), status, retrieval_ms + llm_ms + wait_ms, cost_usd, question, error
           FROM trace ORDER BY id DESC LIMIT 10"""
    ):
        took = f"{ms / 1000:.1f} s" if ms is not None else "-"
        price = f"${cost:.5f}" if cost is not None else "-"
        print(f"  {id_} | {at} | {status} | {took} | {price} | {(question or '(not stored)')[:60]}")
        if error:
            print(f"      {' '.join(error.split())[:110]}")


def show(conn, trace_id: int) -> None:
    cur = conn.execute("SELECT * FROM trace WHERE id = %s", (trace_id,))
    row = cur.fetchone()
    if row is None:
        sys.exit(f"no trace {trace_id}")
    for column, value in zip(cur.description, row):
        if column.name == "sources" and value:
            print("sources:")
            for n, s in enumerate(value, 1):
                print(f"  [{n}] {s['citation']} (similarity {s['score']:.3f})")
        else:
            print(f"{column.name}: {value}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", type=int, metavar="ID")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    with connect() as conn:
        show(conn, args.show) if args.show else report(conn)


if __name__ == "__main__":
    main()
