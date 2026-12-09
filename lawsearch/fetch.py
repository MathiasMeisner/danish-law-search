"""Downloads each law in data/laws.json as XML into data/raw/.

Polite: one request at a time with a pause, and skips files already downloaded.
"""

import time
import urllib.request

from lawsearch.sources import RAW, load_sources

BASE = "https://www.retsinformation.dk"
PAUSE_SECONDS = 1.0


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for law in load_sources():
        if law.raw_file.exists():
            print(f"skip    {law.name} (already downloaded)")
            continue
        with urllib.request.urlopen(f"{BASE}{law.eli}/xml", timeout=30) as res:
            xml = res.read()
        if b"<Dokument" not in xml:
            raise RuntimeError(f"{law.name}: response is not a Retsinformation XML document")
        # Store the bytes as served. Writing as text on Windows would turn \r\n into \r\r\n.
        law.raw_file.write_bytes(xml)
        print(f"fetched {law.name} ({len(xml) // 1024} KB)")
        time.sleep(PAUSE_SECONDS)


if __name__ == "__main__":
    main()
