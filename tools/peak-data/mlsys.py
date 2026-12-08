"""Import original MLSys proceedings and reconcile their bylines with the DBLP dump."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import gzip
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unicodedata

from external import get
from harvest import AUTHOR, KEY, TAGS, YEAR, field, plaintext, records
from paths import ROOT

BASE = "https://proceedings.mlsys.org"
# The 2018 Stanford meeting explicitly treated its submissions as non-archival.
# These audited floors also detect a truncated formerly complete volume.
AUDITED = {2019: 32, 2020: 34, 2021: 52, 2022: 51, 2023: 46, 2024: 37, 2025: 61, 2026: 135}
ARTICLE = re.compile(r"/paper_files/paper/(\d{4})/hash/([a-f0-9]{32})-Abstract(?:-[\w-]+)?\.html")
SYSML_2018 = "https://mlsys.org/Conferences/2018/"
PUBLISHED_COVERAGE = Path(__file__).resolve().parents[2] / "data" / "coverage.json"


def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if c.isalnum())


def name_key(name):
    return normalized(re.sub(r" \d{4}$", "", name))


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.track = None
        self.links = []
        self.meta = defaultdict(list)
        self.abstract = []
        self.depth = 0

    def handle_starttag(self, tag, attributes):
        a = dict(attributes)
        if tag == "li":
            self.track = a.get("data-track")
        elif tag == "a" and a.get("title") == "paper title":
            self.links.append((self.track, a["href"]))
        elif tag == "meta" and a.get("name") and a.get("content"):
            self.meta[a["name"]].append(a["content"])
        elif tag == "p" and (self.depth or "paper-abstract" in a.get("class", "").split()):
            self.depth += 1

    def handle_endtag(self, tag):
        if tag == "li":
            self.track = None
        elif tag == "p" and self.depth:
            self.depth -= 1

    def handle_data(self, value):
        if self.depth:
            self.abstract.append(value)


def page(url):
    p = Page()
    p.feed(get(url).decode("utf-8"))
    return p


def paper_metadata(args):
    url, cache = args
    year, digest = ARTICLE.fullmatch(url[len(BASE):]).groups()
    file = cache / year / (digest + ".json")
    if file.is_file():
        saved = json.loads(file.read_text())
        checked = date.fromisoformat(saved.get("checkedOn") or str(date.fromtimestamp(file.stat().st_mtime)))
        if (0 <= (date.today() - checked).days < 30 and saved.get("url") == url and
                saved.get("abstract") and saved.get("authors")):
            return saved
    p = page(url)
    meta = p.meta
    def one(field):
        values = meta[field]
        if len(values) != 1:
            raise ValueError(f"{url}: expected one {field}")
        return values[0].strip()
    if one("citation_journal_title") != "Proceedings of Machine Learning and Systems":
        raise ValueError("Unrecognized proceedings: " + url)
    published = one("citation_publication_date")
    if date.fromisoformat(published).year != int(year):
        raise ValueError("Unexpected publication date: " + url)
    names = []
    for name in meta["citation_author"]:
        last, comma, first = name.partition(",")
        names.append((first.strip() + " " + last.strip()).strip() if comma else name.strip())
    abstract = " ".join("".join(p.abstract).split())
    if not names or not all(names) or not abstract:
        raise ValueError("Missing official byline or abstract: " + url)
    row = dict(url=url, title=one("citation_title"), authors=names, abstract=abstract,
               published=published, checkedOn=date.today().isoformat())
    if meta.get("citation_doi"):
        row["doi"] = one("citation_doi").lower()
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(row, ensure_ascii=False))
    tmp.replace(file)
    return row


def previous_counts(coverage, start, end):
    """Only reuse counts whose previous publication interval is inside this run."""
    if not coverage.is_file():
        return {}
    snapshot = json.loads(coverage.read_text())
    venue = next((v for v in snapshot["venues"] if v["id"] == "conf/mlsys"), None)
    if venue is None:  # Published snapshots before the MLSys source was introduced.
        return {}
    through = date.fromisoformat(snapshot["through"])
    counts = {}
    for y, count in venue["byYear"].items():
        year = int(y)
        if type(count) is not int or count < 0:
            raise ValueError(f"Invalid published MLSys count for {year}: {count!r}")
        if count and start <= year <= min(end.year, through.year) and min(through, date(year, 12, 31)) <= end:
            counts[year] = count
    return counts


def publisher_papers(start, end, cache, previous=None):
    previous = previous or {}
    floors = {**AUDITED}
    for year, count in previous.items():
        floors[year] = max(floors.get(year, 0), count)
    index = get(BASE + "/").decode("utf-8")
    years = {int(y) for y in re.findall(r'href="/paper_files/paper/(\d{4})"', index)}
    expected = {y for y in floors if start <= y <= end.year}
    if not expected.issubset(years):
        raise ValueError("Missing a previously published MLSys volume")
    jobs = []
    for year in sorted(y for y in years if start <= y <= end.year):
        parser = page(f"{BASE}/paper_files/paper/{year}")
        urls = []
        for track, path in parser.links:
            if track not in {"conference", f"mlsys{year}"} and not (2019 <= year <= 2022 and track == "none"):
                continue
            ref = ARTICLE.fullmatch(path)
            if not ref or int(ref[1]) != year:
                raise ValueError("Unexpected primary paper link: " + path)
            urls.append(BASE + path)
        if len(urls) < floors.get(year, 1) or len(urls) != len(set(urls)):
            raise ValueError("Incomplete or duplicate MLSys volume: " + str(year))
        jobs.extend((url, cache) for url in urls)
    with ThreadPoolExecutor(max_workers=4) as pool:
        papers = [p for p in pool.map(paper_metadata, jobs) if date.fromisoformat(p["published"]) <= end]
    actual = Counter(date.fromisoformat(p["published"]).year for p in papers)
    for year, count in previous.items():
        if actual[year] < count:
            raise ValueError(f"MLSys {year} has {actual[year]} papers through {end}; previous release had {count}")
    return papers


def dblp_candidates(dump, papers, reviewed):
    titles = {normalized(p["title"]) for p in papers}
    reviewed_titles = {normalized(r["preprintTitle"]) for r in reviewed.values() if r.get("preprintKey")}
    urls, main_titles, preprints = {}, defaultdict(list), defaultdict(list)
    for xml in records(dump):
        header = xml[:300]
        main = xml.startswith(b"<inproceedings ") and b'key="conf/mlsys/' in header
        corr = xml.startswith(b"<article ") and b'key="journals/corr/' in header
        if not (main or corr):
            continue
        title = normalized(field(xml, "title"))
        if title not in titles and title not in reviewed_titles and not main:
            continue
        names = []
        for a in AUTHOR.finditer(xml):
            orcid = re.search(rb'\borcid="([^"]+)"', a[1])
            names.append((plaintext(a[2]), orcid[1].decode() if orcid else None))
        item = dict(key=KEY.search(header)[1].decode(), year=int(YEAR.search(xml)[1]), names=names)
        if main and field(xml, "crossref") == f"conf/mlsys/{item['year']}":
            main_titles[(item["year"], title)].append(item)
            for tag in TAGS["ee"].finditer(xml):
                url = plaintext(tag[1])
                if url.startswith(BASE + "/paper_files/paper/"):
                    if url in urls:
                        raise ValueError("Duplicate DBLP proceedings link: " + url)
                    urls[url] = item
        elif corr:
            preprints[title].append(item)
    return urls, main_titles, preprints


def same_name(first, second):
    if name_key(first) == name_key(second):
        return True
    def parts(name):
        name = re.sub(r" \d{4}$", "", name)
        return [normalized(p) for p in re.findall(r"[^\W_]+", name) if normalized(p)]
    a, b = parts(first), parts(second)
    return (len(a) == len(b) and len(a) >= 2 and a[-1] == b[-1] and
            all(x == y or (min(len(x), len(y)) == 1 and x[0] == y[0]) for x, y in zip(a, b)))


def match_paper(paper, urls, main_titles, preprints, reviewed):
    year = int(paper["published"][:4])
    title = normalized(paper["title"])
    direct = urls.get(paper["url"])
    if direct and direct["year"] == year:
        return direct, "proceedings"

    def same_byline(other):
        authors = paper["authors"]
        return len(authors) == len(other["names"]) and all(
            same_name(name, dblp[0]) for name, dblp in zip(authors, other["names"])
        )
    main = [r for r in main_titles.get((year, title), []) if same_byline(r)]
    if len(main) == 1:
        return main[0], "proceedings"
    exception = reviewed.get(paper["url"])
    if exception and exception.get("preprintKey"):
        if normalized(exception["title"]) != title or not exception["evidenceUrl"].startswith("https://"):
            raise ValueError("Invalid reviewed MLSys paper identity: " + paper["url"])
        found = [r for r in preprints.get(normalized(exception["preprintTitle"]), [])
                 if r["key"] == exception["preprintKey"]]
        if len(found) == 1:
            return found[0], "reviewed-preprint"
    # A preprint confirms authorship only. The official proceedings determine publication.
    matched = [r for r in preprints.get(title, []) if 0 <= year-r["year"] <= 4 and same_byline(r)]
    return (matched[0], "same-work-preprint") if len(matched) == 1 else (None, "publisher")


def identities(people, matched):
    asked_names = {name for r, _ in matched if r for name, _ in r["names"]}
    asked_orcids = {oid for r, _ in matched if r for _, oid in r["names"] if oid}
    names, orcids = {}, {}
    def record(index, key, pid):
        index[key] = pid if index.get(key, pid) == pid else None
    with gzip.open(people, "rt", encoding="utf-8") as stream:
        for line in stream:
            pid, ids, *variants = line.rstrip("\n").split("\t")
            for name in asked_names.intersection(variants):
                record(names, name, pid)
            for oid in asked_orcids.intersection(ids.split("|")):
                record(orcids, oid, pid)
    return names, orcids


def author_rows(paper, dbpaper, names, orcids, reviewed):
    exception = reviewed.get(paper["url"], {})
    if exception and (normalized(exception["title"]) != normalized(paper["title"]) or
                      set(exception.get("authors", {})).difference(paper["authors"])):
        raise ValueError("Reviewed author evidence does not match the official byline: " + paper["url"])
    source = dbpaper["names"] if dbpaper else []
    aligned = len(source) == len(paper["authors"]) and all(
        same_name(a, b[0]) for a, b in zip(paper["authors"], source)
    )
    result = []
    for i, printed in enumerate(paper["authors"]):
        author = {"name": printed}
        # For a direct DBLP proceedings match, a publisher may change name order.
        # In that case only use an unambiguous spelling on this specific paper.
        matches = [source[i]] if aligned else [b for b in source if same_name(printed, b[0])]
        if len(matches) == 1 and (aligned or sum(same_name(printed, s) for s in paper["authors"]) == 1):
            spelling, oid = matches[0]
            pid = orcids.get(oid) if oid else names.get(spelling)
            if pid:
                author.update(id="dblp:" + pid, name=spelling)
            elif oid:
                author["id"] = "orcid:" + oid
            if oid:
                author["orcid"] = oid
        # The QServe proceedings DBLP record attributes Song Han to his namesake.
        # The institutional project byline identifies the MIT/NVIDIA author on this paper.
        if (dbpaper and dbpaper["key"] == "conf/mlsys/0001TYZX0025" and
                paper["url"].endswith("/2025/hash/fbe2b2f74a2ece8070d8fb073717bda6-Abstract-Conference.html") and
                name_key(printed) == "songhan"):
            author = dict(id="dblp:80/806-3", name="Song Han 0003", identitySource="https://hanlab.mit.edu/projects/qserve")
        explicit = exception.get("authors", {}).get(printed)
        if explicit:
            if not explicit["url"].startswith("https://") or not explicit["id"].startswith(("dblp:", "orcid:")):
                raise ValueError("Invalid reviewed author identity: " + printed)
            author = dict(id=explicit["id"], name=explicit["name"], identitySource=explicit["url"])
            if explicit.get("orcid") or explicit["id"].startswith("orcid:"):
                author["orcid"] = explicit.get("orcid") or explicit["id"][6:]
        if author["name"] != printed:
            author["publishedName"] = printed
        result.append(author)
    return result


def build(source, output, cache, start, end, previous_coverage=PUBLISHED_COVERAGE):
    from mlsys_focus import annotate_mlsys
    reviewed = json.loads(Path(__file__).with_name("mlsys-reviewed-identities.json").read_text())
    papers = publisher_papers(start, end, cache, previous_counts(previous_coverage, start, end))
    urls, main, preprints = dblp_candidates(source / "dblp.xml.gz", papers, reviewed)
    matched = [match_paper(p, urls, main, preprints, reviewed) for p in papers]
    names, orcids = identities(source / "people.tsv.gz", matched)
    output.mkdir(parents=True, exist_ok=True)
    stats = defaultdict(Counter)
    seen = set()
    scratch = output / "works.tmp.gz"
    with gzip.open(scratch, "wt", encoding="utf-8") as out:
        for paper, (dbpaper, method) in zip(papers, matched):
            url = paper["url"]
            year = int(paper["published"][:4])
            # Volumes 1–7 already have DBLP keys. Use publisher IDs for later
            # volumes so a future DBLP backfill never renames an existing work.
            publisher_id = ARTICLE.fullmatch(url[len(BASE):])[2]
            key = f"mlsys/{year}/{publisher_id}"
            if year <= 2025 and method == "proceedings":
                key = dbpaper["key"]
            if key in seen:
                raise ValueError("Duplicate canonical MLSys work: " + key)
            seen.add(key)
            authors = author_rows(paper, dbpaper, names, orcids, reviewed)
            row = dict(key=key, venue="conf/mlsys", year=year, doi=paper.get("doi"), title=paper["title"],
                       type="inproceedings", authors=authors, url=url, researchSource=url,
                       originalResearch=True, section="MLSys", sectionUrl=f"{BASE}/paper_files/paper/{year}")
            if dbpaper:
                row["identitySource"] = "https://dblp.org/rec/" + dbpaper["key"]
            if method == "reviewed-preprint":
                row["identityEvidenceUrl"] = reviewed[url]["evidenceUrl"]
            annotate_mlsys(row, paper["abstract"], url)
            out.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            counts = stats[str(year)]
            counts["papers"] += 1
            counts[method] += 1
            counts["signatures"] += len(authors)
            counts["identifiedSignatures"] += sum(bool(a.get("id")) for a in authors)
            counts["worksWithIdentifiedAuthor"] += any(a.get("id") for a in authors)
    report = dict(status="observed", source=BASE+"/", nonArchival2018=SYSML_2018, through=end.isoformat(),
                  papers=len(seen), byYear=dict(sorted(stats.items())))
    tmp_report = output / "report.tmp"
    tmp_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    scratch.replace(output / "works.jsonl.gz")
    tmp_report.replace(output / "report.json")
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--previous-coverage", type=Path, default=PUBLISHED_COVERAGE,
                        help="Previously published coverage.json used to detect lost MLSys records")
    parser.add_argument("--from", dest="start", type=int, default=2017)
    parser.add_argument("--through", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    build(args.source, args.output or args.source/f"mlsys-{args.start}-{args.through}",
          args.cache or args.source/"mlsys-paper-cache", args.start, args.through, args.previous_coverage)
