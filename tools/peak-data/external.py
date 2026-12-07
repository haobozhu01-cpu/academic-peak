"""Acquire publisher-confirmed Nature Electronics Articles and non-DBLP journals."""

import argparse
import gzip
import json
import itertools
import re
import time
from urllib import error, parse, request
from datetime import date

from paths import ROOT

# Stable source identifiers used to cache the public Crossref/ISSN import.
SOURCES = {
    "openalex/S4210239724": "S4210239724",
    "catalog/cognition": "S88198767",
    "catalog/jslhr": "S110744938",
    "catalog/jasa": "S11296630",
}
SCHEMA = 2

NOTICE = re.compile(
    r"^(?:publisher.s note|editorial\b|errat(?:um|a)\b|corrigendum\b|correction (?:to|for)\b|retraction\b|withdrawn\b|guest editorial\b|news and views\b|expression of concern\b|reply to\b|response to\b|comment on\b)",
    re.I,
)


def get(url):
    for attempt in range(5):
        try:
            req = request.Request(
                url,
                headers={
                    "User-Agent": "Academic-bibliography-snapshot/1.0",
                    "Accept-Encoding": "gzip",
                },
            )
            with request.urlopen(req, timeout=45) as response:
                data = response.read()
                return (
                    gzip.decompress(data)
                    if response.headers.get("Content-Encoding") == "gzip"
                    else data
                )
        except (error.URLError, TimeoutError) as exc:
            if isinstance(exc, error.HTTPError) and exc.code in (400, 401, 404):
                raise
            if attempt == 4:
                raise
            time.sleep(min(20, 2 ** (attempt + 1)))


def nature_articles(cache):
    result = set()
    for p in itertools.count(1):
        fn = cache / f"nature-{p}.json"
        if fn.exists():
            rows = json.loads(fn.read_text())
        else:
            body = get(
                "https://www.nature.com/natelectron/articles?type=article&page="
                + str(p)
            ).decode()
            # The result cards alone carry these identifiers. Sidebar links can contain other publications.
            rows = re.findall(
                r'<a\b[^>]*href="/articles/(s41928-[\da-z-]+)"[^>]*class="[^"]*c-card__link',
                body,
                re.S,
            )
            if not rows:
                rows = re.findall(
                    r'<a\b(?=[^>]*class="[^"]*c-card__link)(?=[^>]*href="/articles/(s41928-[\da-z-]+)")[^>]*>',
                    body,
                    re.S,
                )
            if not rows and "No results" not in body:
                raise ValueError("Unexpected Nature article archive, page " + str(p))
            fn.write_text(json.dumps(rows))
            time.sleep(0.4)
        fresh = {"10.1038/" + x.lower() for x in rows}
        if p == 1 and not fresh:
            raise ValueError(
                "Unrecognized or empty Nature Electronics research archive"
            )
        if fresh and not fresh - result:
            raise ValueError("Nature pagination repeated page " + str(p))
        result.update(fresh)
        if len(rows) < 20:
            break
    return result


ISSNS = {
    "openalex/S4210239724": "2520-1131",
    "catalog/cognition": "0010-0277",
    "catalog/jslhr": "1092-4388",
    "catalog/jasa": "0001-4966",
}


def fetch_source(ident, source, cache, beg, end, nature, reuse_pages=True):
    """Crossref supplies DOI, date, pages and ORCID as deposited by the publisher."""
    folder = cache / ("crossref-" + source)
    folder.mkdir(exist_ok=True)
    cursor = "*"
    articles = []
    seen = set()
    total = None
    i = 0
    unknown_signatures = 0
    uncredited = 0
    matched = set()
    while True:
        fn = folder / f"{i}.json.gz"
        if reuse_pages and fn.exists():
            with gzip.open(fn, "rt") as f:
                page = json.load(f)
        else:
            params = dict(
                filter=f"from-pub-date:{beg}-01-01,until-pub-date:{end},type:journal-article",
                rows=500,
                cursor=cursor,
                select="DOI,published,title,page,author,update-to",
            )
            try:
                data = json.loads(
                    get(
                        "https://api.crossref.org/journals/"
                        + ISSNS[ident]
                        + "/works?"
                        + parse.urlencode(params)
                    )
                )
            except error.HTTPError as exc:
                if i > 0 and reuse_pages and exc.code in (400, 404):
                    # Expired cursors require a new first page; do not append new results to stale pages.
                    return fetch_source(
                        ident, source, cache, beg, end, nature, reuse_pages=False
                    )
                raise
            page = data["message"]
            with gzip.open(fn.with_suffix(".tmp"), "wt", compresslevel=2) as f:
                json.dump(page, f)
            fn.with_suffix(".tmp").replace(fn)
            time.sleep(0.25)
        total = page["total-results"] if total is None else total
        for w in page["items"]:
            doi = w["DOI"].lower()
            if doi in seen:
                continue
            seen.add(doi)
            title = (w.get("title") or [""])[0]
            if nature is not None:
                if doi not in nature:
                    continue
                matched.add(doi)
            if not title or NOTICE.match(title) or w.get("update-to"):
                continue
            if ident == "catalog/jasa":
                # One-page Acoustical Society meeting abstracts occupy the same ISSN.
                span = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", w.get("page", ""))
                if not span or int(span[2]) <= int(span[1]):
                    continue
            authors = []
            for a in w.get("author", []):
                orcid = (a.get("ORCID") or "").split("/")[-1]
                name = (a.get("given", "") + " " + a.get("family", "")).strip()
                name = name or (a.get("name") or "").strip()
                if not name:
                    continue
                author = {"name": name}
                if orcid:
                    author.update(id="orcid:" + orcid, orcid=orcid)
                else:
                    unknown_signatures += 1
                authors.append(author)
            if not any(a.get("id") for a in authors):
                uncredited += 1
            y = w["published"]["date-parts"][0][0]
            articles.append(
                dict(
                    key="doi:" + doi,
                    url="https://doi.org/" + doi,
                    doi=doi,
                    title=title,
                    year=y,
                    publishedDate="-".join(
                        str(x) if i == 0 else f"{x:02d}"
                        for i, x in enumerate(w["published"]["date-parts"][0])
                    ),
                    venue=ident,
                    authors=authors,
                    type="article",
                    evidence=(
                        "publisher-Article"
                        if nature is not None
                        else "Crossref-journal-article-candidate"
                    ),
                )
            )
        if not page["items"] or len(page["items"]) < 500:
            break
        cursor = page["next-cursor"]
        i += 1
        if i > 300:
            raise ValueError("Unexpected Crossref pagination")
    if len(seen) != total:
        raise ValueError(f"Crossref count changed during fetch: {len(seen)}/{total}")
    return articles, {
        "recordsRead": len(seen),
        "schemaVersion": SCHEMA,
        "accepted": len(articles),
        "unknownSignatures": unknown_signatures,
        "worksWithoutAuthorID": uncredited,
        "publisherDOIs": len(nature) if nature is not None else None,
        "archiveMatched": len(matched) if nature is not None else None,
        "source": "Crossref",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--from", dest="start", type=int, default=2017)
    ap.add_argument("--through", default=str(date.today()))
    args = ap.parse_args()
    cache = ROOT / f"ext-{args.start}-{args.through}"
    cache.mkdir(parents=True, exist_ok=True)
    report = {}
    for ident, source in SOURCES.items():
        if args.only and ident != args.only:
            continue
        marker = cache / (source + ".status.json")
        if (
            marker.exists()
            and (cache / (source + ".works.gz")).exists()
            and json.loads(marker.read_text()).get("schemaVersion") == SCHEMA
        ):
            continue
        try:
            nature = nature_articles(cache) if ident.startswith("openalex/") else None
            if nature:
                print("Nature research DOI archive:", len(nature), flush=True)
            items, stats = fetch_source(
                ident, source, cache, args.start, args.through, nature
            )
            fn = cache / (source + ".works.gz")
            with gzip.open(fn.with_suffix(".tmp"), "wt", compresslevel=2) as f:
                for item in items:
                    f.write(json.dumps(item, ensure_ascii=False) + "\n")
            fn.with_suffix(".tmp").replace(fn)
            report[ident] = stats
        except Exception as exc:
            marker.write_text(json.dumps({"error": str(exc)}))
            raise
        print(ident, report[ident], flush=True)
        marker.write_text(json.dumps(report[ident], indent=2))


if __name__ == "__main__":
    main()
