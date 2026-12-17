"""The ingestion job: fetches the laws, finds what changed, and updates only that.

    python -m lawsearch.ingest              # fetch from Retsinformation and update
    python -m lawsearch.ingest --offline    # use the files already in data/raw/
    python -m lawsearch.ingest --history    # show the latest runs

Unchanged paragraphs are not touched, so they keep their embeddings. Safe to run again at any
time. A run that stopped halfway, or where a law failed, continues with what is missing.
"""

import argparse
import sys
import time

from lawsearch import embed
from lawsearch.db import connect
from lawsearch.fetch import download
from lawsearch.parse import parse_law
from lawsearch.sources import load_sources

PAUSE_SECONDS = 1.0  # polite: one request at a time
RESUME_WITHIN = "24 hours"  # older unfinished runs are given up, since the source may have changed
MAX_REMOVED = 0.2  # a law losing more than this share of its paragraphs looks like a parsing error
MAX_EMBED = 50  # embedding is slow on CPU: more than this needs a deliberate `lawsearch.embed`
LOCK = 5543301  # arbitrary id for the advisory lock: only one job at a time


def start_run(conn) -> tuple[int, set[str]]:
    """Returns the run to work on and the laws already done in it."""
    with conn.transaction():
        conn.execute(
            f"""UPDATE ingest_run SET status = 'abandoned', finished_at = now()
                WHERE status IN ('running', 'failed') AND started_at < now() - interval '{RESUME_WITHIN}'"""
        )
        last = conn.execute("SELECT id, status FROM ingest_run ORDER BY id DESC LIMIT 1").fetchone()
        if last and last[1] in ("running", "failed"):
            conn.execute("UPDATE ingest_run SET status = 'running', error = NULL WHERE id = %s", (last[0],))
            done = conn.execute("SELECT law FROM ingest_step WHERE run_id = %s AND status = 'done'", (last[0],))
            return last[0], {r[0] for r in done}
        return conn.execute("INSERT INTO ingest_run DEFAULT VALUES RETURNING id").fetchone()[0], set()


def sync_law(conn, run_id: int, name: str, eli: str, xml: str) -> dict:
    """Brings one law up to date, in one transaction together with its step in the run."""
    meta, chunks = parse_law(xml, name)
    if meta.status != "Valid":
        raise ValueError(f"status is {meta.status}, not in force: find the new version and update data/laws.json")

    with conn.transaction():
        (law_id,) = conn.execute(
            """INSERT INTO law (accession, eli, name, title, status, valid_from, ministry)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (name) DO UPDATE SET accession = excluded.accession, eli = excluded.eli,
                 title = excluded.title, status = excluded.status, valid_from = excluded.valid_from,
                 ministry = excluded.ministry, fetched_at = now()
               RETURNING id""",
            (meta.accession, eli, name, meta.title, meta.status, meta.valid_from, meta.ministry),
        ).fetchone()
        old = {
            paragraph: (chunk_id, text, chapter, citation)
            for chunk_id, paragraph, text, chapter, citation in conn.execute(
                "SELECT id, paragraph, text, chapter, citation FROM chunk WHERE law_id = %s", (law_id,)
            )
        }
        counts = {"added": 0, "changed": 0, "removed": 0, "unchanged": 0}

        gone = old.keys() - {c.paragraph for c in chunks}
        if not chunks or len(gone) > MAX_REMOVED * max(len(old), 1):
            raise ValueError(f"{len(gone)} of {len(old)} paragraphs would disappear: not applied, check the source")
        for paragraph in gone:
            conn.execute("DELETE FROM chunk WHERE id = %s", (old[paragraph][0],))  # its embedding follows
            counts["removed"] += 1

        for c in chunks:
            if c.paragraph not in old:
                conn.execute(
                    "INSERT INTO chunk (law_id, paragraph, chapter, citation, text) VALUES (%s, %s, %s, %s, %s)",
                    (law_id, c.paragraph, c.chapter, c.citation, c.text),
                )
                counts["added"] += 1
                continue
            chunk_id, text, chapter, citation = old[c.paragraph]
            if (text, chapter, citation) == (c.text, c.chapter, c.citation):
                counts["unchanged"] += 1
                continue
            conn.execute(
                "UPDATE chunk SET text = %s, chapter = %s, citation = %s WHERE id = %s",
                (c.text, c.chapter, c.citation, chunk_id),
            )
            if text != c.text:
                # The vector describes the old text. Removed here, so search can never use it,
                # even if the job stops before the new one is made.
                conn.execute("DELETE FROM chunk_embedding WHERE chunk_id = %s", (chunk_id,))
            counts["changed"] += 1

        save_step(conn, run_id, name, "done", counts)
    return counts


def save_step(conn, run_id: int, law: str, status: str, counts: dict | None = None, error: str | None = None) -> None:
    c = counts or {"added": 0, "changed": 0, "removed": 0, "unchanged": 0}
    conn.execute(
        """INSERT INTO ingest_step (run_id, law, status, added, changed, removed, unchanged, error)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (run_id, law) DO UPDATE SET status = excluded.status, added = excluded.added,
             changed = excluded.changed, removed = excluded.removed, unchanged = excluded.unchanged,
             error = excluded.error, at = now()""",
        (run_id, law, status, c["added"], c["changed"], c["removed"], c["unchanged"], error),
    )


def run(conn, laws, get_xml) -> bool:
    """Runs the job. get_xml(law) returns the XML. True if everything succeeded."""
    conn.autocommit = True  # each `with conn.transaction()` is its own commit
    if not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK,)).fetchone()[0]:
        raise RuntimeError("another ingestion job is running")
    try:
        run_id, done = start_run(conn)
        print(f"run {run_id}" + (f", continuing: {len(done)} laws already done" if done else ""))
        problems = []
        for law in laws:
            if law.name in done:
                continue
            try:
                counts = sync_law(conn, run_id, law.name, law.eli, get_xml(law))
                print(f"  {law.name}: " + ", ".join(f"{n} {what}" for what, n in counts.items()))
            except Exception as e:  # one bad law must not stop the others
                save_step(conn, run_id, law.name, "failed", error=str(e))
                problems.append(f"{law.name}: {e}")
                print(f"  {law.name}: FAILED, {e}")

        # BM25 statistics depend on all chunks. Always refreshed, since an earlier run may have
        # stopped right before this. Order matters: the last two read chunk_term.
        for view in ("chunk_term", "chunk_len", "term_df"):
            conn.execute(f"REFRESH MATERIALIZED VIEW {view}")

        missing = embed.count_missing(conn)
        embedded = 0
        if missing > MAX_EMBED:
            problems.append(f"{missing} paragraphs need embeddings (limit {MAX_EMBED}): run python -m lawsearch.embed")
            print("  " + problems[-1])
        else:
            embedded = embed.embed_missing(conn)
        print(f"  embedded {embedded} paragraphs")

        conn.execute(
            "UPDATE ingest_run SET status = %s, finished_at = now(), embedded = embedded + %s, error = %s WHERE id = %s",
            ("failed" if problems else "done", embedded, "; ".join(problems) or None, run_id),
        )
        return not problems
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))


def show_history(conn) -> None:
    for row in conn.execute(
        """SELECT r.id, to_char(r.started_at, 'YYYY-MM-DD HH24:MI'), r.status, coalesce(sum(s.added), 0),
                  coalesce(sum(s.changed), 0), coalesce(sum(s.removed), 0), coalesce(sum(s.unchanged), 0),
                  r.embedded, r.error
           FROM ingest_run r LEFT JOIN ingest_step s ON s.run_id = r.id
           GROUP BY r.id ORDER BY r.id DESC LIMIT 10"""
    ):
        print("run {} | {} | {} | +{} added, {} changed, -{} removed, {} unchanged | {} embedded".format(*row[:8]))
        if row[8]:
            print(f"    {row[8]}")


def fetch_politely(law) -> str:
    time.sleep(PAUSE_SECONDS)
    return download(law)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    with connect() as conn:
        if args.history:
            show_history(conn)
            return
        get_xml = (lambda law: law.raw_file.read_text(encoding="utf-8")) if args.offline else fetch_politely
        if not run(conn, load_sources(), get_xml):
            sys.exit(1)  # so a scheduler can see that something needs attention


if __name__ == "__main__":
    main()
