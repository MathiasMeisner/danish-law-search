"""Smoke test: can we reach Postgres from the host, and is pgvector installed?"""

from lawsearch.db import connect


def main() -> None:
    with connect() as conn:
        version, vector = conn.execute(
            "select version(), (select extversion from pg_extension where extname = 'vector')"
        ).fetchone()
    if not vector:
        raise RuntimeError("pgvector is not installed")
    print(version.split(",")[0])
    print(f"pgvector {vector}")


if __name__ == "__main__":
    main()
