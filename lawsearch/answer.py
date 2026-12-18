"""Answer a question from the retrieved paragraphs, with citations. One model call to the Gemini API.

    python -m lawsearch.answer "Hvor stort et depositum må udlejer kræve?"
    python -m lawsearch.answer --eval      # 10 fixed questions from the set, writes eval/answers-<model>.md

Needs GEMINI_API_KEY in the environment or in .env (free tier key from Google AI Studio).
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from lawsearch import embed, trace
from lawsearch.db import connect
from lawsearch.evaluate import load_questions
from lawsearch.search import search

LLM = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")  # pinned, not "latest", so runs can be compared
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
METHOD = "vector"  # best in the retrieval eval
MAX_OUTPUT_TOKENS = 4096  # thinking included: bounds what one answer can cost
SOURCES = 5  # kept from the first run with a local model, so the two runs compare on the model alone

SYSTEM = """Du besvarer spørgsmål om dansk lov. Du må KUN bruge de nummererede kilder, du får.

Regler:
1. Svar kort og på almindeligt dansk, højst 4 sætninger.
2. Efter hver påstand skriver du kildens nummer i firkantede parenteser, fx [2].
3. Brug kun numre på kilder, du har fået. Find aldrig selv på en kilde.
4. Står svaret ikke i kilderne, skriver du præcis: "Det kan jeg ikke svare på ud fra de fundne paragraffer." og intet andet."""

ABSTAIN = "Det kan jeg ikke svare på ud fra de fundne paragraffer."

# Stored with every trace, so a change in quality can be tied to a change in the instructions.
PROMPT_VERSION = hashlib.sha256(SYSTEM.encode()).hexdigest()[:8]

# Every 6th question: spread over all seven laws, fixed so runs can be compared.
EVAL_SLICE = slice(0, None, 6)
EVAL_COUNT = 10


def retrieve(conn, question: str) -> list[tuple[str, str, float]]:
    """Returns (citation, text, score), best first."""
    hits = search(conn, question, METHOD, SOURCES)
    ids = [chunk_id for chunk_id, _ in hits]
    rows = dict(
        (r[0], (r[1], r[2]))
        for r in conn.execute("SELECT id, citation, text FROM chunk WHERE id = ANY(%s)", (ids,)).fetchall()
    )
    return [(*rows[chunk_id], score) for chunk_id, score in hits]


def build_prompt(question: str, sources: list[tuple[str, str, float]]) -> str:
    blocks = [f"[{n}] {citation}\n{text}" for n, (citation, text, _) in enumerate(sources, 1)]
    return "Kilder:\n\n" + "\n\n".join(blocks) + f"\n\nSpørgsmål: {question}"


def api_key() -> str:
    if key := os.environ.get("GEMINI_API_KEY"):
        return key
    env = Path(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "GEMINI_API_KEY" and value.strip():
                return value.strip()
    sys.exit("GEMINI_API_KEY is not set (environment or .env)")


def ask_llm(prompt: str, t: dict) -> str:
    """Returns the answer. Writes time, retries, tokens and cost to the trace t as they are known,
    so a call that fails halfway is still described."""
    body = json.dumps(
        {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": MAX_OUTPUT_TOKENS},
        }
    ).encode()
    # The key goes in a header, never in the URL, so it does not end up in logs.
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key()}
    req = urllib.request.Request(API.format(model=LLM), body, headers)
    t["retries"] = []
    start = time.perf_counter()
    for attempt in range(5):
        attempt_start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                reply = json.load(resp)
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            # Rate limited or overloaded: wait and retry. A spent daily quota will not recover, so stop.
            daily = "per day" in detail or "PerDay" in detail
            if e.code not in (429, 500, 503) or daily or attempt == 4:
                raise RuntimeError(f"Gemini API {e.code}: {detail[:500]}") from None
            t["retries"].append(str(e.code))
        except OSError as e:  # timeout or dropped connection: the API never answered
            if attempt == 4:
                raise RuntimeError(f"Gemini API did not answer: {e}") from None
            t["retries"].append("timeout" if isinstance(e, TimeoutError) else "connection")
        time.sleep(15 * (attempt + 1))
    t["llm_ms"] = round((time.perf_counter() - attempt_start) * 1000)
    t["wait_ms"] = round((attempt_start - start) * 1000)
    usage = reply.get("usageMetadata", {})
    t["input_tokens"] = usage.get("promptTokenCount", 0)
    t["output_tokens"] = usage.get("candidatesTokenCount", 0)
    t["thinking_tokens"] = usage.get("thoughtsTokenCount", 0)  # hidden, but billed as output
    t["cost_usd"] = trace.cost_usd(LLM, t["input_tokens"], t["output_tokens"] + t["thinking_tokens"])

    candidate = (reply.get("candidates") or [{}])[0]  # no candidates at all when the question is blocked
    if candidate.get("finishReason") != "STOP":  # e.g. MAX_TOKENS or SAFETY: do not grade a cut answer
        raise RuntimeError(f"answer not finished: {candidate.get('finishReason')}")
    return "".join(part.get("text", "") for part in candidate["content"]["parts"]).strip()


def cited_numbers(answer: str) -> set[int]:
    # "[2]", "[1, 4]" and "[3, stk. 1, pkt. 2]" all occur. Only bare numbers are source numbers.
    return {
        int(part)
        for group in re.findall(r"\[([^\]]+)\]", answer)
        for part in (p.strip() for p in group.split(","))
        if part.isdigit()
    }


def answer(conn, question: str, purpose: str = "ask") -> dict:
    """Finds sources and asks the model. Every call leaves one trace, also when it fails."""
    embed.model()  # loaded before the clock starts: it happens once per process, not once per question
    t = {
        "purpose": purpose, "question": question, "status": "failed", "method": METHOD,
        "embed_model": embed.MODEL, "llm": LLM, "prompt_version": PROMPT_VERSION,
    }  # fmt: skip
    try:
        start = time.perf_counter()
        sources = retrieve(conn, question)
        t["retrieval_ms"] = round((time.perf_counter() - start) * 1000)
        t["sources"] = [{"citation": citation, "score": score} for citation, _, score in sources]

        text = ask_llm(build_prompt(question, sources), t)
        numbers = cited_numbers(text)
        t |= {
            "status": "ok",
            "answer": text,
            "abstained": text.startswith(ABSTAIN.rstrip(".")),  # the prompt asks for this sentence and nothing else
            "invented": sorted(n for n in numbers if not 1 <= n <= len(sources)),
            "cited": [sources[n - 1][0] for n in sorted(numbers) if 1 <= n <= len(sources)],
        }
    except BaseException as e:  # also Ctrl+C: the trace is written, then the error continues
        t["error"] = f"{type(e).__name__}: {e}"
        e.trace_id = trace.save(conn, t)  # so the caller can point to it without showing the details
        raise
    trace_id = trace.save(conn, t)
    return {
        "trace_id": trace_id,
        "question": question,
        "answer": text,
        "sources": [citation for citation, _, _ in sources],
        "abstained": t["abstained"],
        "invented": t["invented"],
        "cited": t["cited"],
        "tokens": {"input": t["input_tokens"], "output": t["output_tokens"] + t["thinking_tokens"]},
    }


def run_eval(conn) -> None:
    questions = load_questions()[EVAL_SLICE][:EVAL_COUNT]
    slug = re.sub(r"[^a-z0-9.]+", "-", LLM.lower())
    # Each answer is saved as it arrives: an API can fail halfway, and a rerun continues from there.
    partial = Path(f"eval/partial-{slug}.jsonl")
    results = [json.loads(line) for line in partial.read_text(encoding="utf-8").splitlines()] if partial.exists() else []
    done = {r["id"] for r in results}
    for q in questions:
        if q["id"] in done:
            continue
        r = answer(conn, q["question"], "eval")
        relevant = set(q["relevant"])
        r |= {
            "id": q["id"],
            "relevant": q["relevant"],
            "found": bool(relevant & set(r["sources"])),  # level 1: did retrieval find it
            "cites_correct": bool(relevant & set(r["cited"])),  # level 2: did the answer cite it
        }
        results.append(r)
        with partial.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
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
        f"tokens: {sum(r['tokens']['input'] for r in results)} in, {sum(r['tokens']['output'] for r in results)} out",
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
    out = Path(f"eval/answers-{slug}.md")  # one file per model, so runs sit side by side
    out.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    partial.unlink()
    print(f"\nwrote {out}")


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
