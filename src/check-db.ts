// Smoke test: can we reach Postgres from the host, and is pgvector installed?
import pg from "pg";

const url = process.env.DATABASE_URL ?? "postgres://lawsearch:dev-only-password@127.0.0.1:55433/lawsearch";
const client = new pg.Client({ connectionString: url });

await client.connect();
try {
  const { rows } = await client.query<{ pg: string; vector: string | null }>(
    "select version() as pg, (select extversion from pg_extension where extname = 'vector') as vector",
  );
  const row = rows[0];
  if (!row?.vector) throw new Error("pgvector is not installed");
  console.log(row.pg.split(",")[0]);
  console.log(`pgvector ${row.vector}`);
} finally {
  await client.end();
}
