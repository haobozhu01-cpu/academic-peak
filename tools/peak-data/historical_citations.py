"""Fetch exact DOI citation counts for older works in the published rating input."""

import argparse
from collections import Counter
from datetime import date
from email.utils import parsedate_to_datetime
import fcntl
import gzip
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from paths import ROOT
from harvest import KEY, TAGS, YEAR, field, plaintext, records


API = "https://api.crossref.org/works"
FIELD = "is-referenced-by-count"
SITE = "https://github.com/haobozhu01-cpu/academic-peak"
PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = PROJECT / "data/rating-input.json.gz"
if not DEFAULT_INPUT.is_file():
    DEFAULT_INPUT = PROJECT / "GitHub-学术巅峰榜/data/rating-input.json.gz"
COUNT_STATUSES = {"ok", "not-indexed", "no-count", "different-doi"}


def canonical_doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (value or "").strip(), flags=re.I).lower()


def delay_seconds(value):
    if not value:
        return 0
    try:
        return max(0, float(value))
    except ValueError:
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            return 0


def batch_url(dois):
    params = dict(filter=",".join("doi:" + doi for doi in dois), select="DOI," + FIELD, rows=len(dois))
    if os.environ.get("CROSSREF_MAILTO"):
        params["mailto"] = os.environ["CROSSREF_MAILTO"]
    return API + "?" + urlencode(params)


class Crossref:
    def __init__(self):
        self.next_request = 0
        self.interval = 1.05

    def get(self, url):
        req = Request(url, headers={"User-Agent": f"AcademicPeak/1.0 ({SITE})", "Accept": "application/json"})
        for attempt in range(5):
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + self.interval
            try:
                with urlopen(req, timeout=45) as response:
                    limit = response.headers.get("X-Rate-Limit-Limit", "")
                    interval = response.headers.get("X-Rate-Limit-Interval", "").removesuffix("s")
                    if limit.isdigit() and interval.isdigit() and int(limit) > 0:
                        self.interval = max(1.05, int(interval) / int(limit) + 0.05)
                        self.next_request = max(self.next_request, time.monotonic() + self.interval)
                    data = json.load(response)
                    if data.get("status") != "ok" or not isinstance(data.get("message"), dict):
                        raise ValueError("Unexpected Crossref response")
                    return data["message"]
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                    raise
                self.next_request = time.monotonic() + max(delay_seconds(exc.headers.get("Retry-After")), 2 ** (attempt + 1))
            except (URLError, TimeoutError, HTTPException):
                if attempt == 4:
                    raise
                self.next_request = time.monotonic() + 2 ** (attempt + 1)

    def singleton(self, doi):
        url = API + "/" + quote(doi, safe="/")
        if os.environ.get("CROSSREF_MAILTO"):
            url += "?" + urlencode({"mailto": os.environ["CROSSREF_MAILTO"]})
        try:
            item = self.get(url)
        except HTTPError as exc:
            if exc.code == 404:
                return "not-indexed", None
            raise
        if canonical_doi(item.get("DOI")) != doi:
            # Crossref also resolves publisher aliases. An alias does not prove
            # that the returned publication is the same one in the rating input.
            return "different-doi", None
        return observation(item)

    def fetch(self, dois):
        if len(dois) == 1:
            return {dois[0]: self.singleton(dois[0])}
        try:
            result = self.get(batch_url(dois))
        except HTTPError as exc:
            if exc.code not in (400, 414):
                raise
            middle = len(dois) // 2
            return {**self.fetch(dois[:middle]), **self.fetch(dois[middle:])}
        items = result.get("items")
        if not isinstance(items, list) or result.get("total-results") != len(items):
            raise ValueError("Incomplete response to Crossref DOI filter")
        requested = set(dois)
        found = {}
        for item in items:
            doi = canonical_doi(item.get("DOI"))
            if doi not in requested or doi in found:
                raise ValueError("Unrequested or duplicate DOI in Crossref response: " + doi)
            found[doi] = observation(item)
        for doi in sorted(requested.difference(found)):
            found[doi] = self.singleton(doi)
        return found


def observation(item):
    value = item.get(FIELD)
    if value is None:
        return "no-count", None
    if type(value) is not int or value < 0:
        raise ValueError("Invalid Crossref count for " + str(item.get("DOI")))
    return "ok", value


def batches(dois, size):
    current = []
    for doi in dois:
        if re.search(r"[,\\:]", doi):
            if current:
                yield current
                current = []
            yield [doi]
            continue
        if current and (len(current) >= size or len(batch_url(current + [doi])) > 7000):
            yield current
            current = []
        current.append(doi)
    if current:
        yield current


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as output:
        try:
            json.dump(data, output, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
            os.replace(output.name, path)
        finally:
            Path(output.name).unlink(missing_ok=True)


def title_key(title):
    return "".join(c for c in unicodedata.normalize("NFKC", title).casefold() if c.isalnum())


def local_doi_links(papers, raw, db):
    """Only use a matching DBLP record with an explicit DOI in its publisher link."""
    query = {p["key"]: p for p in papers if not canonical_doi(p.get("doi"))}
    db.execute("CREATE TABLE IF NOT EXISTS dblp_dois (key TEXT PRIMARY KEY, title TEXT, year INTEGER, version TEXT, doi TEXT, url TEXT)")
    existing = {k: (t, y, v, doi, url) for k, t, y, v, doi, url in db.execute("SELECT * FROM dblp_dois") if k in query}
    version = str(raw.stat().st_mtime_ns) if raw.is_file() else None
    pending = {}
    resolved = {}
    for key, paper in query.items():
        prior = existing.get(key)
        if prior and prior[:2] == (title_key(paper["title"]), paper["year"]) and (version is None or prior[2] == version):
            if prior[3]:
                resolved[key] = (prior[3], prior[4])
        elif version is not None:
            pending[key.encode()] = paper
    if not pending:
        return resolved
    print(f"Checking explicit publisher DOI links in {len(pending)} DBLP records", flush=True)
    seen = []
    for record in records(raw):
        match = KEY.search(record[:450])
        if not match or match[1] not in pending:
            continue
        paper = pending.pop(match[1])
        expected = title_key(paper["title"])
        publication_year = YEAR.search(record)
        exact_record = publication_year and int(publication_year[1]) == paper["year"] and title_key(field(record, "title")) == expected
        links = {}
        if exact_record:
            for tag in TAGS["ee"].finditer(record):
                url = plaintext(tag[1])
                parsed = re.fullmatch(r"https?://(?:doi\.ieeecomputersociety\.org/|(?:dx\.)?doi\.org/|dl\.acm\.org/doi/(?:abs/|full/|pdf/)?)(10\.\d{4,9}/[^?#\s]+)", url, flags=re.I)
                if parsed:
                    links[canonical_doi(parsed[1])] = url
        doi, link = next(iter(links.items())) if len(links) == 1 else (None, None)
        if doi:
            resolved[paper["key"]] = doi, link
        seen.append((paper["key"], expected, paper["year"], version, doi, link))
        if not pending:
            break
    with db:
        db.executemany("INSERT OR REPLACE INTO dblp_dois VALUES(?,?,?,?,?,?)", seen)
    return resolved


def collect(args):
    with gzip.open(args.input, "rt", encoding="utf8") as stream:
        data = json.load(stream)
    today = date.today()
    through = args.through_year if args.through_year is not None else date.fromisoformat(data["asOf"]).year - 3
    papers = [p for p in data["papers"] if p["year"] <= through]
    digest_date = str(today)
    client = Crossref()
    args.cache.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.cache) as db:
        resolved = local_doi_links(papers, args.dblp, db)
        doi_by_key = {p["key"]: canonical_doi(p.get("doi")) or resolved.get(p["key"], ("", ""))[0] for p in papers}
        dois = set(doi_by_key.values()) - {""}
        db.execute("CREATE TABLE IF NOT EXISTS citations (doi TEXT PRIMARY KEY, status TEXT NOT NULL, count INTEGER, retrieved TEXT NOT NULL)")
        cached = {d: (s, n, t) for d, s, n, t in db.execute("SELECT * FROM citations") if d in dois}
        pending = sorted(d for d in dois if d not in cached or (today - date.fromisoformat(cached[d][2])).days >= args.refresh_days)
        print(f"Crossref: {len(papers)} papers, {len(dois)} unique DOIs, {len(pending)} to fetch", flush=True)
        completed = 0
        for group in batches(pending, args.batch_size):
            values = client.fetch(group)
            for doi, (status, count) in values.items():
                cached[doi] = (status, count, digest_date)
            with db:
                db.executemany("INSERT OR REPLACE INTO citations VALUES(?,?,?,?)", ((doi, *cached[doi]) for doi in values))
            completed += len(values)
            print(f"  {completed}/{len(pending)}", flush=True)
    counts = {d: row[1] for d, row in cached.items() if row[0] == "ok"}
    unresolved = {d: row[0] for d, row in cached.items() if row[0] != "ok"}
    if set(cached) != dois or not all(row[0] in COUNT_STATUSES for row in cached.values()):
        raise ValueError("Incomplete historical DOI observations")
    statuses = Counter()
    year_coverage = {}
    for paper in papers:
        doi = doi_by_key[paper["key"]]
        status = cached[doi][0] if doi else "no-doi"
        statuses[status] += 1
        by_year = year_coverage.setdefault(str(paper["year"]), Counter())
        by_year[status] += 1
        by_year["total"] += 1
    coverage = dict(totalPapers=len(papers), uniqueDois=len(dois), countedPapers=statuses["ok"],
                    noDoi=statuses["no-doi"], notIndexed=statuses["not-indexed"], noCount=statuses["no-count"],
                    differentDoi=statuses["different-doi"], resolvedFromDblp=len(resolved),
                    byYear=year_coverage)
    output = dict(source="Crossref", field=FIELD, sourceUrl="https://www.crossref.org/documentation/cited-by/",
                  asOf=digest_date, inputAsOf=data["asOf"], throughYear=through, coverage=coverage,
                  counts=counts, unresolved=unresolved, retrievedAt={d: row[2] for d, row in cached.items()},
                  resolvedDois={key: pair[0] for key, pair in resolved.items()},
                  doiSources={key: pair[1] for key, pair in resolved.items()})
    write_json(args.output, output)
    print(json.dumps(coverage, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--dblp", type=Path, default=ROOT / "dblp.xml.gz", help="Optional DBLP source dump for explicit missing DOI links")
    parser.add_argument("--cache", type=Path, default=ROOT / "citation-cache/crossref.sqlite")
    parser.add_argument("--output", type=Path, default=ROOT / "historical-citations.json")
    parser.add_argument("--through-year", type=int, help="Defaults to the input asOf year minus three")
    parser.add_argument("--refresh-days", type=int, default=7, help="0 forces refresh")
    parser.add_argument("--batch-size", type=int, default=120)
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 150 or args.refresh_days < 0:
        parser.error("batch-size must be 1–150 and refresh-days must be nonnegative")
    if not args.input.exists():
        parser.error("rating input unavailable; pass --input pointing to rating-input.json.gz")
    args.cache.parent.mkdir(parents=True, exist_ok=True)
    with args.cache.with_suffix(".lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        collect(args)


if __name__ == "__main__":
    main()
