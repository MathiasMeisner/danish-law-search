"""Answer a question from the retrieved paragraphs, with citations. One model call, local model.

    python -m lawsearch.answer "Hvor stort et depositum må udlejer kræve?"
    python -m lawsearch.answer --eval      # 10 fixed questions from the set, writes eval/answers.md

Needs Ollama running locally with the model pulled (ollama pull gemma3:4b).
"""

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

from lawsearch.db import connect
from lawsearch.evaluate import load_questions
from lawsearch.search import search

LLM = "gemma3:4b"
OLLAMA = "http://localhost:11434/api/chat"
# Few, short sources: small models cite worse as the context grows.
SOURCES = 5
CONTEXT = 16384  # tokens; five of our longest paragraphs fit

SYSTEM = """Du besvarer spørgsmål om dansk lov. Du må KUN bruge de nummererede kilder, du får.

Regler:
1. Svar kort og på almindeligt dansk, højst 4 sætninger.
2. Efter hver påstand skriver du kildens nummer i firkantede parenteser, fx [2].
3. Brug kun numre på kilder, du har fået. Find aldrig selv på en kilde.
4. Står svaret ikke i kilderne, skriver du præcis: "Det kan jeg ikke svare på ud fra de fundne paragraffer." og intet andet."""

ABSTAIN = "Det kan jeg ikke svare på ud fra de fundne paragraffer."

# Every 6th question: spread over all seven laws, fixed so runs can be compared.
EVAL_SLICE = slice(0, None, 6)
EVAL_COUNT = 10


def retrieve(conn, question: str) -> list[tuple[str, str]]:
    ids = [chunk_id for chunk_id, _ in search(conn, question, "vector", SOURCES)]
    rows = dict(
        (r[0], (r[1], r[2]))
        for r in conn.execute("SELECT id, citation, text FROM chunk WHERE id = ANY(%s)", (ids,)).fetchall()
    )
    return [rows[i] for i in ids]


def build_prompt(question: str, sources: list[tuple[str, str]]) -> str:
    blocks = [f"[{n}] {citation}\n{text}" for n, (citation, text) in enumerate(sources, 1)]
    return "Kilder:\n\n" + "\n\n".join(blocks) + f"\n\nSpørgsmål: {question}"


def ask_llm(prompt: str) -> str:
    body = json.dumps(
        {
            "model": LLM,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            "stream": False,
            # temperature 0: same input, same answer, so runs can be compared.
            # num_ctx: Ollama's default window is 4096 tokens and longer prompts are cut silently.
            "options": {"temperature": 0, "num_ctx": CONTEXT},
        }
    ).encode()
    req = urllib.request.Request(OLLAMA, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        reply = json.load(resp)
    # Fail loudly instead of answering from a cut-off prompt.
    if reply.get("prompt_eval_count", 0) >= CONTEXT:
        raise RuntimeError(f"prompt filled the whole context ({reply['prompt_eval_count']} tokens): raise CONTEXT")
    return reply["message"]["content"].strip()


def cited_numbers(answer: str) -> set[int]:
    # "[2]", "[1, 4]" and "[3, stk. 1, pkt. 2]" all occur. Only bare numbers are source numbers.
    return {
        int(part)
        for group in re.findall(r"\[([^\]]+)\]", answer)
        for part in (p.strip() for p in group.split(","))
        if part.isdigit()
    }


def answer(conn, question: str) -> dict:
    sources = retrieve(conn, question)
    text = ask_llm(build_prompt(question, sources))
    numbers = cited_numbers(text)
    return {
        "question": question,
        "answer": text,
        "sources": [citation for citation, _ in sources],
        "abstained": text.startswith(ABSTAIN.rstrip(".")),  # the prompt asks for this sentence and nothing else
        "invented": sorted(n for n in numbers if not 1 <= n <= len(sources)),
        "cited": [sources[n - 1][0] for n in sorted(numbers) if 1 <= n <= len(sources)],
    }


def run_eval(conn) -> None:
    questions = load_questions()[EVAL_SLICE][:EVAL_COUNT]
    results = []
    for q in questions:
        r = answer(conn, q["question"])
        relevant = set(q["relevant"])
        r |= {
            "id": q["id"],
            "relevant": q["relevant"],
            "found": bool(relevant & set(r["sources"])),  # level 1: did retrieval find it
            "cites_correct": bool(relevant & set(r["cited"])),  # level 2: did the answer cite it
        }
        results.append(r)
        print(f"{r['id']}: found={r['found']} cites_correct={r['cites_correct']} "
              f"abstained={r['abstained']} invented={r['invented']}", flush=True)

    n = len(results)
    found = [r for r in results if r["found"]]
    summary = [
        f"questions: {n}",
        f"retrieval found a correct paragraph in the {SOURCES} sources: {len(found)}/{n}",
        f"answer cites a correct paragraph, when retrieval found one: {sum(r['cites_correct'] for r in found)}/{len(found)}",
        f"answers with no citation and no abstention: {sum(not r['cited'] and not r['abstained'] for r in results)}/{n}",
        f"abstained: {sum(r['abstained'] for r in results)}/{n} (of which retrieval had missed: {sum(r['abstained'] and not r['found'] for r in results)})",
        f"invented source numbers: {sum(bool(r['invented']) for r in results)}/{n}",
    ]
    print("\n" + "\n".join(summary))

    lines = [f"# Answers for review ({LLM}, top {SOURCES} vector sources)", "", *[f"- {s}" for s in summary], ""]
    for r in results:
        lines += [
            f"## {r['id']}: {r['question']}",
            "",
            f"**Answer:** {r['answer']}",
            "",
            f"- Correct paragraph(s): {', '.join(r['relevant'])}",
            f"- Sources given: {', '.join(f'[{i}] {c}' for i, c in enumerate(r['sources'], 1))}",
            f"- Found: {r['found']} · Cites correct: {r['cites_correct']} · Abstained: {r['abstained']} · Invented: {r['invented'] or 'none'}",
            "- Human verdict: _(correct / partly / wrong, and why)_",
            "",
        ]
    Path("eval/answers.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("\nwrote eval/answers.md")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question", nargs="?")
    parser.add_argument("--eval", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    with connect() as conn:
        if args.eval:
            run_eval(conn)
        elif args.question:
            r = answer(conn, args.question)
            print(r["answer"], "\n")
            for i, citation in enumerate(r["sources"], 1):
                print(f"[{i}] {citation}")
        else:
            parser.error("give a question or --eval")


if __name__ == "__main__":
    main()
