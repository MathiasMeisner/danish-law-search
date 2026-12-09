"""Database connection from DATABASE_URL (see .env.example)."""

import os

import psycopg

DEFAULT_URL = "postgresql://lawsearch:dev-only-password@127.0.0.1:55433/lawsearch"


def connect() -> psycopg.Connection:
    return psycopg.connect(os.environ.get("DATABASE_URL", DEFAULT_URL))
