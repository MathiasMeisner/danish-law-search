"""Downloads one law as XML from Retsinformation."""

import urllib.request

from lawsearch.sources import RAW, LawSource

BASE = "https://www.retsinformation.dk"


def download(law: LawSource) -> str:
    with urllib.request.urlopen(f"{BASE}{law.eli}/xml", timeout=30) as res:
        xml = res.read()
    if b"<Dokument" not in xml:
        raise RuntimeError("response is not a Retsinformation XML document")
    # Store the bytes as served. Writing as text on Windows would turn \r\n into \r\r\n.
    RAW.mkdir(parents=True, exist_ok=True)
    law.raw_file.write_bytes(xml)
    return xml.decode("utf-8")
