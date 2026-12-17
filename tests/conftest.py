"""A separate throwaway database (lawsearch_test), built from db/init, so tests never touch real data."""

import os
from pathlib import Path

import psycopg
import pytest

from lawsearch.db import DEFAULT_URL

URL = os.environ.get("DATABASE_URL", DEFAULT_URL)
TEST_URL = URL.rsplit("/", 1)[0] + "/lawsearch_test"


@pytest.fixture
def test_db():
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS lawsearch_test WITH (FORCE)")
        admin.execute("CREATE DATABASE lawsearch_test")
    c = psycopg.connect(TEST_URL, autocommit=True)
    for f in sorted(Path("db/init").glob("*.sql")):
        c.execute(f.read_text(encoding="utf-8"))
    yield c
    c.close()
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS lawsearch_test WITH (FORCE)")
