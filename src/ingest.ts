// Parses the downloaded XML in data/raw/ and loads laws and chunks into Postgres.
// Safe to rerun: a law version already loaded is replaced in one transaction.
import { readFile } from "node:fs/promises";
import pg from "pg";
import { parseLaw } from "./parse.js";

type LawSource = { name: string; eli: string };

const url = process.env.DATABASE_URL ?? "postgres://lawsearch:dev-only-password@127.0.0.1:55433/lawsearch";
const laws: LawSource[] = JSON.parse(await readFile("data/laws.json", "utf8"));
const client = new pg.Client({ connectionString: url });
await client.connect();

try {
  for (const law of laws) {
    const file = `data/raw/${law.eli.replaceAll("/", "_").replace(/^_/, "")}.xml`;
    const { meta, chunks } = parseLaw(await readFile(file, "utf8"), law.name);
    if (meta.status !== "Valid") {
      console.log(`skip   ${law.name}: status ${meta.status}, not in force`);
      continue;
    }
    await client.query("BEGIN");
    await client.query("DELETE FROM law WHERE accession = $1", [meta.accession]);
    const { rows } = await client.query<{ id: number }>(
      `INSERT INTO law (accession, eli, name, title, status, valid_from, ministry)
       VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id`,
      [meta.accession, law.eli, law.name, meta.title, meta.status, meta.validFrom, meta.ministry],
    );
    const lawId = rows[0]!.id;
    for (const c of chunks) {
      await client.query(
        "INSERT INTO chunk (law_id, paragraph, chapter, citation, text) VALUES ($1, $2, $3, $4, $5)",
        [lawId, c.paragraph, c.chapter, c.citation, c.text],
      );
    }
    await client.query("COMMIT");
    console.log(`loaded ${law.name}: ${chunks.length} paragraphs`);
  }
} catch (err) {
  await client.query("ROLLBACK");
  throw err;
} finally {
  await client.end();
}
