// Downloads each law in data/laws.json as XML into data/raw/.
// Polite: one request at a time with a pause, and skips files already downloaded.
import { mkdir, readFile, writeFile, access } from "node:fs/promises";

const BASE = "https://www.retsinformation.dk";
const PAUSE_MS = 1000;

type LawSource = { name: string; eli: string };

const laws: LawSource[] = JSON.parse(await readFile("data/laws.json", "utf8"));
await mkdir("data/raw", { recursive: true });

for (const law of laws) {
  const file = `data/raw/${law.eli.replaceAll("/", "_").replace(/^_/, "")}.xml`;
  if (await exists(file)) {
    console.log(`skip   ${law.name} (already downloaded)`);
    continue;
  }
  const res = await fetch(`${BASE}${law.eli}/xml`);
  if (!res.ok) throw new Error(`${law.name}: HTTP ${res.status}`);
  const xml = await res.text();
  if (!xml.includes("<Dokument")) throw new Error(`${law.name}: response is not a Retsinformation XML document`);
  await writeFile(file, xml);
  console.log(`fetched ${law.name} (${Math.round(xml.length / 1024)} KB)`);
  await new Promise((r) => setTimeout(r, PAUSE_MS));
}

async function exists(path: string): Promise<boolean> {
  try {
    await access(path);
    return true;
  } catch {
    return false;
  }
}
