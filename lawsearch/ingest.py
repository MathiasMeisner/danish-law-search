"""Parses the downloaded XML in data/raw/ and loads laws and chunks into Postgres.

Safe to rerun: a law version already loaded is replaced in one transaction.
"""

from lawsearch.db import connect
from lawsearch.parse import parse_law
from lawsearch.sources import load_sources


def main() -> None:
    with connect() as conn:
        for law in load_sources():
            meta, chunks = parse_law(law.raw_file.read_text(encoding="utf-8"), law.name)
            if meta.status != "Valid":
                print(f"skip   {law.name}: status {meta.status}, not in force")
                continue
            with conn.transaction():
                conn.execute("DELETE FROM law WHERE accession = %s", (meta.accession,))
                (law_id,) = conn.execute(
                    """INSERT INTO law (accession, eli, name, title, status, valid_from, ministry)
                       VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                    (meta.accession, law.eli, law.name, meta.title, meta.status, meta.valid_from, meta.ministry),
                ).fetchone()
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO chunk (law_id, paragraph, chapter, citation, text) VALUES (%s, %s, %s, %s, %s)",
                        [(law_id, c.paragraph, c.chapter, c.citation, c.text) for c in chunks],
                    )
            print(f"loaded {law.name}: {len(chunks)} paragraphs")

        # BM25 statistics depend on all chunks. Order matters: the last two read chunk_term.
        for view in ("chunk_term", "chunk_len", "term_df"):
            conn.execute(f"REFRESH MATERIALIZED VIEW {view}")
        print("refreshed BM25 statistics")


if __name__ == "__main__":
    main()
