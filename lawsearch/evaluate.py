"""Measure retrieval against the fixed question set in eval/questions.jsonl.

    python -m lawsearch.evaluate              # all methods
    python -m lawsearch.evaluate --misses     # also list questions where the method found nothing relevant in top 10
    python -m lawsearch.evaluate --questions eval/access-questions.jsonl --one-law

Metrics, per method:
    hit@k  share of questions with at least one correct paragraph in the top k results
    MRR    mean of 1/rank of the first correct paragraph (0 if not in the top 10)
"""

import argparse
import json
import sys
from pathlib import Path

from lawsearch.db import connect
from lawsearch.search import METHODS, search

QUESTIONS = Path("eval/questions.jsonl")
DEPTH = 10
KS = (1, 5, 10)


def load_questions(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def first_hit_rank(ranked: list[str], relevant: set[str]) -> int | None:
    for rank, citation in enumerate(ranked, 1):
        if citation in relevant:
            return rank
    return None


def summarize(ranks: list[int | None]) -> dict:
    n = len(ranks)
    out = {f"hit@{k}": sum(r is not None and r <= k for r in ranks) / n for k in KS}
    out["MRR"] = sum(1 / r for r in ranks if r is not None) / n
    return out


def fmt(row: dict) -> str:
    return "  ".join(f"{name} {value:.2f}" for name, value in row.items())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--misses", action="store_true")
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--one-law", action="store_true", help="search only the law the answer is in, as an agent can")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    questions = load_questions(args.questions)
    with connect() as conn:
        citation_of = dict(conn.execute("SELECT id, citation FROM chunk").fetchall())
        unknown = {c for q in questions for c in q["relevant"]} - set(citation_of.values())
        if unknown:
            sys.exit(f"answer key names paragraphs that are not in the database: {sorted(unknown)}")

        kinds = sorted({q["kind"] for q in questions})
        print(f"{len(questions)} questions ({', '.join(f'{sum(q['kind'] == k for q in questions)} {k}' for k in kinds)})\n")
        for method in METHODS:
            ranks = []
            for q in questions:
                depth = len(citation_of) if args.one_law else DEPTH
                ranked = [citation_of[chunk_id] for chunk_id, _ in search(conn, q["question"], method, depth)]
                if args.one_law:
                    law = q["relevant"][0].split(" § ")[0]
                    ranked = [c for c in ranked if c.startswith(f"{law} § ")][:DEPTH]
                ranks.append(first_hit_rank(ranked, set(q["relevant"])))
            print(f"{method:7} all         {fmt(summarize(ranks))}")
            for kind in kinds:
                subset = [r for r, q in zip(ranks, questions) if q["kind"] == kind]
                print(f"{'':7} {kind:11} {fmt(summarize(subset))}")
            if args.misses:
                for r, q in zip(ranks, questions):
                    if r is None:
                        print(f"        miss {q['id']}: {q['question']}")
            print()


if __name__ == "__main__":
    main()
