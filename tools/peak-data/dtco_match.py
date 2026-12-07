"""Associate a numbered technical-program abstract with an archival DOI."""

import csv
import gzip
import io
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from urllib import parse, request, error

from dtco_programs import PROGRAMS, pages
from external import get
from paths import ROOT

ARTICLE_ABSTRACTS = {
    ("iedm", 2024, "31-1"): (
        "10.1109/iedm50854.2024.10873426",
        "https://s-pack.org/wp-content/uploads/2025/01/31-1_Wed_Wang_0667.pdf",
    )
}

SLOT = re.compile(
    r"(?m)^[ \t]*(?P<slot>(?:[TCJ](?:FS)?[- ]?)?\d{1,2}[-.]\d{1,2})(?![\d.])(?=\s|\|)"
)
SECTION = re.compile(
    r"(?im)^[ \t]*(?:(?:technology|circuits?|joint)[^\n]{0,50}\bsession\s+[A-Z]*\d|session\s+[A-Z]*\d+\s*[:|]|(?:technology|circuits)\s+short course|special workshop\b|(?:co-)?chairs?(?:persons?)?:|(?:focus\s+)?session\s+\d+|\d{1,2}\s*\|\s*[A-Z]{2,4}\s*\|)"
)
ORIGINAL = re.compile(
    r"\b(?:we (?:have |comprehensively |experimentally |successfully )?(?:present|report|propos|achiev|evaluat|demonstrat|investigat|design|explor|develop|introduc|compar|study|studied|show|fabricat|implement)|this (?:work|paper|study|article) (?:present|report|introduc|demonstrat|propos|evaluat|explor|investigat|show)|(?:experimental|measured|simulated) results|first demonstrat|(?:is|are|was|were) (?:experimentally |successfully )?(?:demonstrated|fabricated|investigated|proposed|evaluated|analy[sz]ed|measured)|results (?:indicate|demonstrate|show)|(?:array|cell) yield (?:exceed|improv)|(?:are|is) successfully obtained)",
    re.I,
)
REVIEW = re.compile(
    r"\bwe (?:will )?review\b|\bthis (?:paper|talk) (?:reviews|surveys|provides an overview)\b",
    re.I,
)


def grams(words):
    return set(zip(words, words[1:], words[2:]))


def normalized_words(value):
    return re.findall("[a-z0-9]+", unicodedata.normalize("NFKD", value).lower())


def program_blocks(url):
    """End at the next talk or session, joining an abstract split across two pages."""
    doc = pages(url)
    blocks = []
    for number, page in enumerate(doc["pages"], 1):
        markers = list(SLOT.finditer(page))
        for at, m in enumerate(markers):
            stop = markers[at + 1].start() if at + 1 < len(markers) else len(page)
            body = page[m.end() : stop]
            if at + 1 == len(markers) and number < len(doc["pages"]):
                following = doc["pages"][number]
                next_slot = SLOT.search(following)
                if next_slot is not None:
                    body += "\n" + following[: min(next_slot.start(), 2000)]
            body = SECTION.split(body, maxsplit=1)[0]
            body = re.sub(
                r"(?im)^.*(?:Symposium on VLSI Technology[^\n]*Program|Page \d+ of \d+).*$",
                " ",
                body,
            )
            body = " ".join(body.split())
            if len(body) < 240:
                continue
            blocks.append((m["slot"], number, body, url))
    return blocks


def excerpt(body, match):
    # Only a compact verifiable quotation, bounded to the same technical slot.
    words = list(re.finditer(r"\S+", body))
    idx = next(i for i, m in enumerate(words) if m.end() > match.start())
    return body[
        words[max(0, idx - 6)].start() : words[min(len(words) - 1, idx + 16)].end()
    ]


def associate(volumes, dtco, excluded, clean):
    result = {}
    reports = {}
    for volume in volumes:
        family = volume["family"]
        year = volume["year"]
        conf = "iedm" if family == "iedm" else "vlsi"
        urls = PROGRAMS.get(f"{conf}-{year}", [])
        if len(urls) == 2 and family in ("technology", "circuits"):
            urls = [urls[0 if family == "technology" else 1]]
        works = volume["works"]
        audit = Counter({"proceedingsDois": len(works), "programUrls": len(urls)})
        reports[f"{family}-{year}"] = {
            "programs": urls,
            "counts": audit,
            "editions": volume["counts"],
        }
        if not works:
            continue
        lookup = defaultdict(set)
        tokens = {}
        for w in works:
            title = clean(w["title"])
            w["title"] = title
            ident = w["doi"]
            tokens[ident] = normalized_words(title)
            for g in grams(tokens[ident]):
                lookup[g].add(ident)
        by_doi = {w["doi"]: w for w in works}
        confirmed = set()
        matched = set()
        invited = set()
        for url in urls:
            for slot, n, body, url in program_blocks(url):
                supplement = ARTICLE_ABSTRACTS.get((conf, year, slot))
                if not dtco.search(body) and not supplement:
                    continue
                head = normalized_words(body[:800])
                votes = Counter()
                for g in grams(head):
                    votes.update(lookup[g])
                if not votes:
                    continue
                ranked = []
                for ident, _ in votes.most_common(6):
                    ts = tokens[ident]
                    initial = head[: len(ts) + 9]
                    base = grams(ts)
                    ratio = len(base.intersection(grams(initial))) / max(1, len(base))
                    if len(base) >= 3 and ratio >= 0.60:
                        ranked.append((ratio, ident))
                ranked.sort(reverse=True)
                if not ranked or len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.18:
                    continue
                ident = ranked[0][1]
                w = by_doi[ident]
                matched.add(ident)
                if (
                    w["updated"]
                    or excluded.search(w["title"])
                    or excluded.search(body)
                    or REVIEW.search(body)
                ):
                    invited.add(ident)
                    continue
                if not ORIGINAL.search(body):
                    continue
                if ident in invited:
                    continue
                evidence = dtco.search(w["title"])
                supp_url = ""
                if not evidence and supplement and supplement[0] == ident:
                    archive = pages(supplement[1])["pages"][0]
                    split = re.split(
                        r"\bAbstract\s*[-–—:]", archive, maxsplit=1, flags=re.I
                    )
                    if (
                        len(split) != 2
                        or len(grams(tokens[ident]) & grams(normalized_words(split[0])))
                        / max(len(grams(tokens[ident])), 1)
                        < 0.72
                    ):
                        raise ValueError("Author manuscript title mismatch " + ident)
                    abstract = re.split(
                        r"(?:\bI\.\s*)?\bINTRODUCTION\b",
                        split[1],
                        maxsplit=1,
                        flags=re.I,
                    )[0]
                    abstract = " ".join(abstract.split())
                    hit = dtco.search(abstract)
                    if hit:
                        evidence = excerpt(abstract, hit)
                        supp_url = supplement[1] + "#page=1"
                if not evidence:
                    # Prevent a phrase in an adjoining heading or schedule label from supplying evidence.
                    match = dtco.search(body)
                    if not match or match.start() < len(" ".join(tokens[ident])) * 0.74:
                        continue
                    evidence = excerpt(body, match)
                confirmed.add(ident)
                if ident not in result:
                    result[ident] = (
                        w,
                        conf,
                        url + "#page=" + str(n),
                        slot,
                        evidence if isinstance(evidence, str) else "",
                        supp_url,
                    )
        for ident in invited:
            result.pop(ident, None)
        audit["titleOrAbstractMatched"] = len(matched)
        audit["excludedInvitedOrReview"] = len(invited)
        audit["programVerifiedOriginal"] = len(confirmed - invited)
    return result, reports


def openalex(doi):
    from hashlib import sha256

    folder = ROOT / "dtco-identities"
    folder.mkdir(exist_ok=True)
    target = folder / (sha256(doi.encode()).hexdigest()[:24] + ".json")
    if target.exists():
        return json.loads(target.read_text())
    url = (
        "https://api.openalex.org/works/doi:"
        + parse.quote(doi, safe="/")
        + "?select=id,doi,is_retracted,authorships"
    )
    try:
        obj = json.loads(get(url))
        if str(obj["doi"]).lower() != "https://doi.org/" + doi:
            raise ValueError("OpenAlex DOI mismatch " + doi)
        authors = []
        seen = set()
        for row in obj.get("authorships", []):
            a = row.get("author") or {}
            oid = (a.get("orcid") or "").removeprefix("https://orcid.org/")
            aid = (a.get("id") or "").removeprefix("https://openalex.org/")
            if not re.fullmatch("A[0-9]+", aid) or aid in seen:
                continue
            seen.add(aid)
            authors.append(
                {
                    **{
                        "name": a.get("display_name") or "",
                        "id": "orcid:" + oid if oid else "openalex:" + aid,
                    },
                    **({"orcid": oid} if oid else {}),
                }
            )
        record = {
            "authors": authors,
            "retracted": obj["is_retracted"],
            "url": obj["id"],
        }
    except error.HTTPError as exc:
        if exc.code != 404:
            raise
        record = {"authors": [], "missing": True}
        return record
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(record))
    tmp.replace(target)
    return record


def dblp_vlsi(beg):
    folder = ROOT / "dtco-identities"
    folder.mkdir(exist_ok=True)
    target = folder / f"dblp-vlsi-{beg}-{date.today()}.json"
    if target.exists():
        return json.loads(target.read_text())
    query = (
        """PREFIX d: <https://dblp.org/rdf/schema#>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
    SELECT DISTINCT ?link ?author ?name WHERE {
      VALUES ?venue { <https://dblp.org/streams/conf/vlsit> <https://dblp.org/streams/conf/vlsic> }
      ?paper d:publishedInStream ?venue; d:yearOfPublication ?y; d:primaryDocumentPage ?link; d:authoredBy ?author.
      FILTER(?y >= "%s"^^xsd:gYear) ?author d:primaryCreatorName ?name.
    }"""
        % beg
    )
    req = request.Request(
        "https://sparql.dblp.org/sparql",
        data=parse.urlencode({"query": query}).encode(),
        headers={"Accept": "text/csv", "Accept-Encoding": "gzip"},
    )
    with request.urlopen(req, timeout=150) as response:
        content = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            content = gzip.decompress(content)
    rows = csv.DictReader(io.StringIO(content.decode()))
    if set(rows.fieldnames or []) != {"link", "author", "name"}:
        raise ValueError("Malformed DBLP identity response")
    by_doi = defaultdict(dict)
    for row in rows:
        if not row["link"].startswith("https://doi.org/") or not row[
            "author"
        ].startswith("https://dblp.org/pid/"):
            continue
        by_doi[row["link"][16:].lower()]["dblp:" + row["author"].split("/pid/")[1]] = (
            row["name"]
        )
    result = {
        d: [dict(id=a, name=n) for a, n in sorted(authors.items())]
        for d, authors in by_doi.items()
    }
    if not result and beg < 2025:
        raise ValueError("Empty DBLP VLSI lookup")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(result))
    tmp.replace(target)
    return result


def signed_authors(original, oa, graph):
    """Preserve each publisher byline and its order. Resolve people only within this DOI."""

    def key(text):
        return [v for v in normalized_words(text) if not v.isdigit()]

    def match(name, given, family):
        words = key(name)
        surname = key(family)
        firstname = key(given)
        return bool(
            surname
            and words[-len(surname) :] == surname
            and (
                not firstname
                or len(words) > len(surname)
                and firstname[0][:1] == words[0][:1]
            )
        )

    signed = []
    for row in original:
        given = (row.get("given") or "").strip()
        family = (row.get("family") or "").strip()
        name = " ".join(v for v in (given, family) if v) or row.get("name") or ""
        if not name:
            continue
        orcid = (row.get("ORCID") or "").split("/")[-1]
        author = {"name": name}
        for source in [oa, graph]:
            hits = [entry for entry in source if match(entry["name"], given, family)]
            if len(hits) == 1:
                author["id"] = hits[0]["id"]
                orcid = orcid or hits[0].get("orcid")
        if orcid:
            author["orcid"] = orcid
            if not author.get("id", "").startswith("dblp:"):
                author["id"] = "orcid:" + orcid
        signed.append(author)
    return signed
