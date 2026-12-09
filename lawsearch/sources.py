"""The list of laws to load (data/laws.json) and where each is stored on disk."""

import json
from dataclasses import dataclass
from pathlib import Path

DATA = Path("data")
RAW = DATA / "raw"


@dataclass
class LawSource:
    name: str
    eli: str  # e.g. /eli/lta/2014/433

    @property
    def raw_file(self) -> Path:
        return RAW / (self.eli.strip("/").replace("/", "_") + ".xml")


def load_sources() -> list[LawSource]:
    with open(DATA / "laws.json", encoding="utf-8") as f:
        return [LawSource(**item) for item in json.load(f)]
