"""Turns one Retsinformation XML document into law metadata plus one chunk per paragraph (§)."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

# Parts of the document that are not the law's own provisions.
SKIP = {"Meta", "Nota", "Bilag", "Ikraft", "IkraftCentreretParagraf", "UnderskriftGruppe"}
REPEALED = re.compile(r"^\((Ophævet|Udelades)\)$")


@dataclass
class LawMeta:
    accession: str
    title: str
    popular_title: str | None
    status: str
    valid_from: str | None
    ministry: str | None


@dataclass
class Chunk:
    paragraph: str  # internal id, e.g. "9a"
    chapter: str | None  # e.g. "Kapitel 4 · Partens aktindsigt"
    citation: str  # e.g. "Forvaltningsloven § 9 a"
    text: str


def parse_law(xml: str, name: str) -> tuple[LawMeta, list[Chunk]]:
    root = ET.fromstring(xml)
    if root.tag != "Dokument":
        raise ValueError("not a Retsinformation XML document")

    def field(tag: str) -> str | None:
        el = root.find(f"Meta/{tag}")
        if el is None:
            return None
        return _clean(_text_of(el)) or None

    def required(tag: str) -> str:
        value = field(tag)
        if not value:
            raise ValueError(f"missing {tag}")
        return value

    meta = LawMeta(
        accession=required("AccessionNumber"),
        title=required("DocumentTitle"),
        popular_title=field("PopularTitle"),
        status=required("Status"),
        valid_from=field("StartDate"),
        ministry=field("Ministry"),
    )

    chunks: list[Chunk] = []
    for paragraf, chapter in _paragraphs(root, None):
        pid = paragraf.get("localId")
        if not pid:
            continue
        text = _clean(_text_of(paragraf))
        label, _, body = text.partition("\n")
        # Repealed or omitted paragraphs carry no rule, only noise for search.
        if REPEALED.match(body.replace("\n", " ").strip()):
            continue
        # Cite the way the law writes it: "§ 9 a", not the internal id "9a".
        citation = f"{name} {label.removesuffix('.')}"
        chunks.append(Chunk(paragraph=pid, chapter=chapter, citation=citation, text=text))
    return meta, chunks


def _paragraphs(el: ET.Element, chapter: str | None):
    """Yields (Paragraf element, chapter heading) in document order."""
    for child in el:
        if child.tag in SKIP:
            continue
        if child.tag == "Paragraf":
            yield child, chapter
            continue
        current = chapter
        if child.tag == "Kapitel":
            parts = [_clean(_text_of(x)) for x in child if x.tag in ("Explicatus", "Rubrica")]
            current = " · ".join(p for p in parts if p) or None
        yield from _paragraphs(child, current)


def _text_of(el: ET.Element) -> str:
    """All text under el, in order. Each Stk. and each list item starts on a new line."""
    out = el.text or ""
    for child in el:
        if child.tag not in SKIP:
            if child.tag in ("Stk", "Indentatio"):
                out += "\n"
            out += _text_of(child) + " "
        out += child.tail or ""
    return out


def _clean(text: str) -> str:
    # Some laws use non-breaking spaces ("§\xa028"). Normalize so citations look the same everywhere.
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    return text.strip()
