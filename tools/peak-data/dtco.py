"""Source the two specialty conferences, with positive paper-level DTCO and program evidence."""

import argparse
import concurrent.futures
import gzip
import html
import json
import re
import unicodedata
from datetime import date
from pathlib import Path
from urllib import parse

from external import get
from paths import ROOT

IEDM = "special/iedm-dtco"
VLSI = "special/vlsi-dtco"
FAMILIES = {
    "iedm": (
        "IEEE International Electron Devices Meeting",
        r"international electron devices meeting",
    ),
    "technology": (
        "IEEE Symposium on VLSI Technology",
        r"symposium on vlsi technology(?! and circuits)",
    ),
    "circuits": ("IEEE Symposium on VLSI Circuits", r"symposium on vlsi circuits"),
    "merged": (
        "IEEE Symposium on VLSI Technology and Circuits",
        r"symposium on vlsi technology and circuits",
    ),
}
DTCO = re.compile(
    r"\bDTCO\b|\b(?:circuit|design)[\s,–—‐‑/&-]*(?:and[\s-]+)?(?:process|technology)[-\s–—‐‑/]*(?:co[-\s–—‐‑]*optim(?:iz|is)|co[-\s–—‐‑]*design)|\b(?:process|technology)[\s,–—‐‑/&-]*(?:and[\s-]+)?(?:circuit|design)[-\s–—‐‑/]*(?:co[-\s–—‐‑]*optim(?:iz|is)|co[-\s–—‐‑]*design)",
    re.I,
)
EXCLUDED = re.compile(
    r"\binvited\b|\bplenary\b|\bkeynote\b|\btutorial\b|\bshort course\b|\bpanel discussion\b|\beditorial\b|\bshort paper\b",
    re.I,
)


def clear(s):
    return " ".join(
        re.sub(
            r"</?[A-Za-z][A-Za-z0-9:_-]*(?:\s[^<>]*)?/?>", " ", html.unescape(s or "")
        ).split()
    )


def norm(s):
    return " ".join(
        re.findall("[a-z0-9]+", unicodedata.normalize("NFKD", s or "").lower())
    )


def volume_matches(venue, y, family):
    v = norm(venue)
    return bool(
        re.search(r"\b" + str(y) + r"\b", v)
        and re.search(FAMILIES[family][1], v)
        and not re.search(
            "systems applications|test symposium|technology systems|technology systems and",
            v,
        )
    )


def crossref(params):
    return json.loads(get("https://api.crossref.org/works?" + parse.urlencode(params)))[
        "message"
    ]


def volume(cache, y, family, end):
    key = f"{family}-{y}"
    file = cache / (key + ".json.gz")
    if file.exists():
        return json.load(gzip.open(file, "rt"))
    desc, _ = FAMILIES[family]
    base = f'type:proceedings-article,from-pub-date:{y}-01-01,until-pub-date:{min(str(y)+"-12-31",end)}'
    q = crossref(
        {
            "filter": base,
            "query.container-title": f"{y} {desc}",
            "rows": 8,
            "select": "container-title,DOI",
        }
    )
    titles = {
        c
        for item in q["items"]
        for c in item.get("container-title", [])
        if volume_matches(c, y, family)
    }
    seeds = json.loads(Path(__file__).with_name("dtco-editions.json").read_text())
    titles.update(seeds.get(key, []))
    out = {}
    counts = {}
    for t in sorted(titles):
        p = crossref(
            {
                "filter": base + ",container-title:" + t,
                "rows": 1000,
                "select": "DOI,published,title,author,abstract,page,container-title,event,update-to,publisher",
            }
        )
        if len(p["items"]) != p["total-results"]:
            raise RuntimeError("Incomplete Crossref proceedings volume " + t)
        counts[t] = len(p["items"])
        for w in p["items"]:
            d = w["DOI"].lower()
            title = clear((w.get("title") or [""])[0])
            if t not in w.get("container-title", []):
                continue
            if not re.match(r"^10\.(?:1109|23919)/(?:iedm|vlsi)", d):
                continue
            out[d] = dict(
                doi=d,
                title=title,
                abstract=clear(w.get("abstract")),
                authors=w.get("author", []),
                year=y,
                volume=t,
                pages=w.get("page"),
                updated=bool(w.get("update-to")),
                date=w["published"]["date-parts"][0],
            )
    if key in seeds and end >= f"{y}-12-31" and not out:
        raise ValueError("Previously observed Crossref edition disappeared: " + key)
    value = dict(year=y, family=family, counts=counts, works=list(out.values()))
    with gzip.open(file.with_suffix(".tmp"), "wt") as f:
        json.dump(value, f)
    file.with_suffix(".tmp").replace(file)
    print(key, len(out), flush=True)
    return value


def harvest(beg, end):
    cache = ROOT / f"dtco-{beg}-{end}"
    cache.mkdir(parents=True, exist_ok=True)
    tasks = []
    for y in range(beg, int(end[:4]) + 1):
        tasks.extend(
            (y, k)
            for k in (
                ("iedm", "merged") if y >= 2022 else ("iedm", "technology", "circuits")
            )
        )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        vv = list(pool.map(lambda i: volume(cache, *i, end), tasks))
    print("Total verified-volume DOI", sum(len(v["works"]) for v in vv), flush=True)
    return vv


def build(beg, end):
    from dtco_match import associate, dblp_vlsi, openalex, signed_authors

    volumes = harvest(beg, end)
    candidates, audits = associate(volumes, DTCO, EXCLUDED, clear)
    directory = ROOT / f"dtco-{beg}-{end}"
    db = dblp_vlsi(beg)
    bins = {"iedm": [], "vlsi": []}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for doi, identity in zip(candidates, pool.map(openalex, candidates)):
            w, conf, src, slot, extract, abstract_src = candidates[doi]
            if identity.get("retracted"):
                continue
            authors = signed_authors(w["authors"], identity["authors"], db.get(doi, []))
            published = "-".join(
                str(x) if i == 0 else f"{x:02d}" for i, x in enumerate(w["date"])
            )
            title = w["title"]
            row = dict(
                key="doi:" + doi,
                doi=doi,
                url="https://doi.org/" + doi,
                title=title,
                year=w["year"],
                publishedDate=published,
                venue=IEDM if conf == "iedm" else VLSI,
                authors=authors,
                type="inproceedings",
                originalResearch=True,
                researchSource=src,
                section=slot,
                sectionUrl=src,
            )
            if doi == "10.23919/vlsitechnologyandcir65189.2025.11075033":
                # Crossref dropped the leading zero and opening math delimiter.
                from dtco_programs import pages

                program_url, page_no = src.split("#page=")
                program = " ".join(
                    pages(program_url)["pages"][int(page_no) - 1].split()
                )
                printed = re.search(
                    r"(SRAM Scaling Opportunities Below .*?for Performance Optimization),\s*D\. Abdi",
                    program,
                    re.I,
                )
                if not printed:
                    raise ValueError(
                        "Published title no longer matches VLSI technical program"
                    )
                row.update(title=printed[1], titleSource=src)
            if identity.get("url"):
                row["identitySource"] = identity["url"]
            if extract:
                row.update(
                    abstract=extract,
                    abstractSource=abstract_src or src,
                    abstractDoi=doi,
                )
            bins[conf].append(row)
    reports = {}
    for conf, works in bins.items():
        audits_for_source = {
            k: v for k, v in audits.items() if (conf == "iedm") == k.startswith("iedm-")
        }
        out = directory / f"{conf}.works.gz"
        with gzip.open(out.with_suffix(".tmp"), "wt", compresslevel=3) as f:
            for w in sorted(works, key=lambda w: (w["year"], w["doi"])):
                f.write(json.dumps(w, ensure_ascii=False) + "\n")
        out.with_suffix(".tmp").replace(out)
        reports[IEDM if conf == "iedm" else VLSI] = dict(
            status="partial",
            records=len(works),
            unknownSignatures=sum(not a.get("id") for w in works for a in w["authors"]),
            worksWithoutAuthorID=sum(
                not any(a.get("id") for a in w["authors"]) for w in works
            ),
            coverage="仅收录限定会议录与可核对的官方议程技术场次相符、题名或逐篇摘要明确提供 DTCO 证据的原创论文。未解析、缺 DOI 或缺证据的记录不计入。",
            editions=audits_for_source,
        )
        print(conf, len(works), flush=True)
    tmp = directory / "report.tmp"
    tmp.write_text(json.dumps(reports, ensure_ascii=False, indent=2))
    tmp.replace(directory / "report.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="beg", type=int, default=date.today().year - 9)
    ap.add_argument("--through", default=str(date.today()))
    a = ap.parse_args()
    build(a.beg, a.through)
