"""Stream bibliographic records without retaining the multi-gigabyte decompressed DBLP XML."""

import argparse
import gzip
import html
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date

from paths import ROOT

URL = "https://dblp.org/xml/dblp.xml.gz"
RECORD = re.compile(
    rb"</(?:article|inproceedings|proceedings|book|incollection|phdthesis|mastersthesis|www|data|person)>"
)
KEY = re.compile(rb'\bkey="([^"]+)"')
ATTR = re.compile(rb'\bpubltype="([^"]+)"')
YEAR = re.compile(rb"<year>(\d{4})</year>")
AUTHOR = re.compile(rb"<author\b([^>]*)>(.*?)</author>", re.S)
ENTITY = re.compile(r"<[^>]+>")
TAGS = {
    k: re.compile(
        b"<" + k.encode() + rb"(?:\s[^>]*)?>(.*?)</" + k.encode() + b">", re.S
    )
    for k in (
        "title",
        "booktitle",
        "journal",
        "pages",
        "crossref",
        "ee",
        "number",
        "stream",
        "url",
        "note",
    )
}


def plaintext(b):
    s = b.decode("latin1")
    if "<" in s:
        s = ENTITY.sub("", s)
    if "&" in s:
        s = html.unescape(s)
    return s.strip()


def field(record, k):
    m = TAGS[k].search(record)
    return plaintext(m[1]) if m else ""


def records(path):
    with gzip.open(path, "rb") as fh:
        buf = b""
        while True:
            chunk = fh.read(4 << 20)
            if not chunk:
                break
            buf += chunk
            start = 0
            for m in RECORD.finditer(buf):
                yield buf[start : m.end()].lstrip()
                start = m.end()
            buf = buf[start:]
        if b"</dblp>" not in buf:
            raise ValueError("DBLP XML did not terminate cleanly")


def load_catalog():
    return json.loads((ROOT / "catalog.json").read_text())["venues"]


def stage(beg, end):
    streams = {r["stream"] for r in load_catalog() if r["stream"]}
    # Conference proceedings issued as journals. The issue's identifying designation is checked in the next stage.
    streams.update(
        (
            "journals/pacmpl",
            "journals/pacmhci",
            "journals/imwut",
            "journals/pvldb",
            "journals/pacmmod",
            "journals/tog",
            "journals/cgf",
            "journals/pomacs",
            "journals/tvcg",
            "journals/pacmse",
            "journals/pacmnet",
            "journals/pacmimwut",
        )
    )
    streams.update(
        (
            "journals/bcra",
            "journals/tosc",
            "conf/pkdd",
            "conf/esop",
            "conf/fase",
            "conf/fossacs",
            "conf/tacas",
            "conf/post",
        )
    )
    if (ROOT / "linked.tsv").exists():
        with (ROOT / "linked.tsv").open() as links:
            streams.update(line.split("\t", 1)[0].rsplit("/", 1)[0] for line in links)
    streams = {s.encode() for s in streams}
    out = ROOT / f"candidates-{beg}-{end}.gz"
    summary = defaultdict(Counter)
    count = 0
    with gzip.open(out.with_suffix(".tmp"), "wt", compresslevel=1) as dst:
        for rec in records(ROOT / "dblp.xml.gz"):
            if not rec.startswith((b"<article ", b"<inproceedings ")):
                continue
            key = KEY.search(rec, 0, 300)
            if not key:
                continue
            stream = key[1].rsplit(b"/", 1)[0]
            if stream not in streams:
                continue
            y = YEAR.search(rec)
            if not y or not beg <= int(y[1]) <= end:
                continue
            pubtype = ATTR.search(rec, 0, rec.index(b">"))
            if pubtype and any(
                x in pubtype[1].split()
                for x in (
                    b"withdrawn",
                    b"informal",
                    b"editorial",
                    b"survey",
                    b"encyclopedia",
                    b"correction",
                )
            ):
                continue
            author_nodes = list(AUTHOR.finditer(rec))
            authors = [plaintext(a[2]) for a in author_nodes]
            stream = stream.decode("ascii")
            book = field(rec, "booktitle")
            nr = field(rec, "number")
            summary[stream][book or nr or "-"] += 1
            dois = [plaintext(m[1]) for m in TAGS["ee"].finditer(rec)]
            doi = next(
                (
                    re.sub(r"^https?://(?:dx\.)?doi\.org/", "", e, flags=re.I).lower()
                    for e in dois
                    if re.match(r"^https?://(?:dx\.)?doi\.org/10\.", e, re.I)
                ),
                None,
            )
            row = dict(
                key=key[1].decode("ascii"),
                stream=stream,
                title=field(rec, "title"),
                year=int(y[1]),
                book=book,
                number=nr,
                doi=doi,
                pages=field(rec, "pages"),
                crossref=field(rec, "crossref"),
                authors=authors,
                type="article" if rec.startswith(b"<article") else "inproceedings",
            )
            orcid_by_name = {}
            for author, name in zip(author_nodes, authors):
                if b'orcid="' in author[1]:
                    ident = re.search(rb'orcid="([0-9X-]+)"', author[1])
                    if ident:
                        orcid_by_name[name] = ident[1].decode()
            if orcid_by_name:
                row["orcids"] = orcid_by_name
            if pubtype:
                row["publtype"] = pubtype[1].decode()
            dst.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
            if count % 250000 == 0:
                print("Bibliographic candidates", count, flush=True)
    out.with_suffix(".tmp").replace(out)
    (ROOT / "booktitles.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1)
    )
    print("Staged", count, flush=True)


def people():
    """Map each exact DBLP disambiguated name and alias to its authoritative persistent PID."""
    file = ROOT / "people.tsv.gz"
    n = 0
    with gzip.open(file.with_suffix(".tmp"), "wt", compresslevel=1) as out:
        for rec in records(ROOT / "dblp.xml.gz"):
            if not rec.startswith(b"<www ") or b'key="homepages/' not in rec[:350]:
                continue
            if (
                b'publtype="disambiguation"' in rec[:350]
                or b'publtype="group"' in rec[:350]
            ):
                continue
            key = KEY.search(rec)[1].split(b"/", 1)[1].decode()
            # The first author is the preferred name. Alternative names allow cross-edition linkage.
            names = [plaintext(m[2]) for m in AUTHOR.finditer(rec)]
            if not names:
                continue
            orcids = re.findall(
                rb'(?:https?://orcid.org/|<note[^>]*type="orcid"[^>]*>)(\d{4}-\d{4}-\d{4}-[0-9X]{4})',
                rec,
            )
            out.write(
                "\t".join((key, "|".join(o.decode() for o in orcids), *names)) + "\n"
            )
            n += 1
            if n % 1000000 == 0:
                print("Person identities", n, flush=True)
    file.with_suffix(".tmp").replace(file)
    print("Identity records", n, flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["download", "stage", "people"])
    p.add_argument("--from", dest="beg", type=int, default=2017)
    p.add_argument("--to", type=int, default=date.today().year)
    a = p.parse_args()
    if a.action == "download":
        f = ROOT / "dblp.xml.gz"
        tmp = f.with_suffix(".gz.download")
        subprocess.run(
            ["curl", "--fail", "--location", "--retry", "3", "--output", str(tmp), URL],
            check=True,
        )
        with gzip.open(tmp, "rb") as download:
            if b"<dblp>" not in download.read(1024):
                raise ValueError("DBLP download is not a bibliographic archive")
        tmp.replace(f)
    elif a.action == "stage":
        stage(a.beg, a.to)
    else:
        people()


if __name__ == "__main__":
    main()
