// Turns one Retsinformation XML document into law metadata plus one chunk per paragraph (§).
import { XMLParser } from "fast-xml-parser";

export type LawMeta = {
  accession: string;
  title: string;
  popularTitle: string | null;
  shortName: string;
  status: string;
  validFrom: string | null;
  ministry: string | null;
};

export type Chunk = {
  paragraph: string; // "9a"
  chapter: string | null; // "Kapitel 4 · Aktindsigt"
  citation: string; // "Forvaltningsloven § 9a"
  text: string;
};

// Parts of the document that are not the law's own provisions.
const SKIP = new Set(["Meta", "Nota", "Bilag", "Ikraft", "IkraftCentreretParagraf", "UnderskriftGruppe"]);

// preserveOrder keeps children in document order (needed: Stk. 2 must come after Stk. 1).
type Node = { [tag: string]: Node[] | string } & { ":@"?: Record<string, string> };

const parser = new XMLParser({ preserveOrder: true, ignoreAttributes: false, attributeNamePrefix: "", trimValues: false });

export function parseLaw(xml: string, name: string): { meta: LawMeta; chunks: Chunk[] } {
  const root = parser.parse(xml) as Node[];
  const doc = children(find(root, "Dokument"));
  const metaNodes = children(find(doc, "Meta"));
  const field = (tag: string) => {
    const n = find(metaNodes, tag, false);
    return n ? textOf([n]).trim() || null : null;
  };

  const meta: LawMeta = {
    accession: required(field("AccessionNumber"), "AccessionNumber"),
    title: required(field("DocumentTitle"), "DocumentTitle"),
    popularTitle: field("PopularTitle"),
    shortName: name,
    status: required(field("Status"), "Status"),
    validFrom: field("StartDate"),
    ministry: field("Ministry"),
  };

  const chunks: Chunk[] = [];
  walk(doc, null, (paragraf, chapter) => {
    const id = paragraf[":@"]?.localId;
    if (!id) return;
    const text = textOf(children(paragraf)).replace(/[ \t]+/g, " ").replace(/\s*\n\s*/g, "\n").trim();
    const [label = `§ ${id}`, ...body] = text.split("\n");
    // Repealed or omitted paragraphs carry no rule, only noise for search.
    if (/^\((Ophævet|Udelades)\)$/.test(body.join(" ").trim())) return;
    // Cite the way the law writes it: "§ 9 a", not the internal id "9a".
    chunks.push({ paragraph: id, chapter, citation: `${name} ${label.replace(/\.$/, "")}`, text });
  });
  return { meta, chunks };
}

function walk(nodes: Node[], chapter: string | null, onParagraf: (n: Node, chapter: string | null) => void) {
  for (const node of nodes) {
    const tag = tagOf(node);
    if (!tag || SKIP.has(tag)) continue;
    if (tag === "Paragraf") {
      onParagraf(node, chapter);
      continue;
    }
    let current = chapter;
    if (tag === "Kapitel") {
      const kids = children(node);
      const label = textOf(kids.filter((k) => tagOf(k) === "Explicatus")).trim();
      const heading = textOf(kids.filter((k) => tagOf(k) === "Rubrica")).trim();
      current = [label, heading].filter(Boolean).join(" · ") || null;
    }
    walk(children(node), current, onParagraf);
  }
}

// All text under the nodes, in order. Each Stk. and each list item starts on a new line.
function textOf(nodes: Node[]): string {
  let out = "";
  for (const node of nodes) {
    const tag = tagOf(node);
    if (!tag) continue;
    if (tag === "#text") {
      out += node["#text"] as string;
      continue;
    }
    if (SKIP.has(tag)) continue;
    if (tag === "Stk" || tag === "Indentatio") out += "\n";
    out += textOf(children(node)) + " ";
  }
  return out;
}

function tagOf(node: Node): string | undefined {
  return Object.keys(node).find((k) => k !== ":@");
}

function children(node: Node | undefined): Node[] {
  if (!node) return [];
  const tag = tagOf(node);
  const value = tag ? node[tag] : undefined;
  return Array.isArray(value) ? value : [];
}

function find(nodes: Node[], tag: string, mustExist = true): Node | undefined {
  const n = nodes.find((x) => tagOf(x) === tag);
  if (!n && mustExist) throw new Error(`missing <${tag}>`);
  return n;
}

function required(value: string | null, what: string): string {
  if (!value) throw new Error(`missing ${what}`);
  return value;
}
