"""Resolve original DBLP identities and article venues, then emit the audited snapshot."""

import argparse
import gzip
import json
import re
from collections import Counter, defaultdict
from datetime import date

from external import SOURCES
from harvest import ROOT, load_catalog

AREA_ALIASES = {
    "usenix": ["USENIX ATC", "ACM SIGOPS ATC"],
    "hotchips": ["HCS", "Hot Chips Symposium"],
    "imc": ["Internet Measurement Conference"],
    "sp": ["SP", "IEEE Symposium on Security and Privacy"],
    "uss": ["USENIX Security Symposium"],
    "csfw": ["CSF"],
    "pkc": ["Public Key Cryptography"],
    "sigsoft": ["ESEC/SIGSOFT FSE", "SIGSOFT FSE", "ESEC/FSE"],
    "sigmod": ["SIGMOD Conference"],
    "kdd": ["KDD"],
    "mm": ["ACM Multimedia"],
    "sca": ["Symposium on Computer Animation"],
    "nips": ["NIPS"],
    "emnlp": ["EMNLP/IJCNLP"],
    "acl": ["ACL/IJCNLP"],
    "naacl": ["NAACL-HLT"],
    "coling": ["LREC/COLING"],
    "ijcai": ["IJCAI/ECAI"],
    "ecml": ["ECML/PKDD", "PKDD", "ECML PKDD"],
    "etaps": ["ESOP", "FASE", "FoSSaCS", "TACAS", "POST"],
}
EXTRA = {
    "journals/tosc": "conf/fse",
    "journals/imwut": "conf/huc",
    "conf/pkdd": "conf/ecml",
    **{"conf/" + k: "conf/etaps" for k in ("esop", "fase", "fossacs", "tacas", "post")},
}
FRONT = re.compile(
    r"^(?:(?:front|back)\s*(?:matter|cover)\b|cover (?:image|art)\b|full title page\b|frontfatter\b|masthead\b|issue information\b|contents[. ]*$|table of contents\b|notice of retraction\b|retracted\b|correction[. ]*$|editor.?s note\b|note from the editor\b|acknowledg(?:e)?ment to reviewers\b|thanks to reviewers\b|recognition of meritorious reviewers\b|appreciation to reviewers\b|reviewers.? acknowledgement\b|acoustical news\b|reviews of acoustical patents\b|current events[. ]*$|.*\[title page\]|.*membership applic\. form\b|hot chips \d{4} posters\b|journal of computer science and technology[. ]*$|(?:guest |invited )?editorial\b|(?:guest editors?.? )?introduction to (?:the |this )?(?:special (?:issue|section)|proceedings|conference)|(?:publisher|author).?s? (?:correction|note)\b|(?:a |an )?(?:corrigendum|erratum|errata|retraction|obituary|preface|foreword|withdrawal)\b|corrections? (?:to|of)\b|in memoriam\b|announcement\b|keynote\b|call for papers\b|panel:|poster:|demo:|talk:|session (?:overview|introduction)|message from the|(?:technical )?program committee|list of reviewers|reviewers? (?:of|for)\b|(?:author|subject) index\b|(?:news and views|book review|letters? to the editor|comment on|reply to|response to)\b)",
    re.I,
)
REVIEW = re.compile(
    r"\b(?:a (?:comprehensive |systematic |critical )?(?:survey|literature review)|a systematic mapping study|systematic literature review)\b",
    re.I,
)
BAD_PROCEEDINGS = re.compile(
    r"(?:volume \d+[: ,–-]+\s*(?:short papers|system demonstrations|industry track|student research|tutorials)|\bshort papers(?: and posters)?(?:\.?$|, volume)|\bfindings of (?:the )?(?:association for computational linguistics|acl)\b)",
    re.I,
)
# Standard short-format archival venues use fewer than six pages for regular papers.
SHORT_FORMAT = {
    "isscc": 2,
    "icassp": 4,
    "interspeech": 4,
    "iscas": 4,
    "dac": 4,
    "iccad": 4,
    "date": 4,
    "icmcs": 4,
    "dcc": 4,
    "iccr": 4,
    "hotchips": 1,
    "hotos": 4,
    "cogsci": 4,
    "itc": 4,
    "fpga": 4,
    "siggraph": 5,
}
ACCEPTED_PARTS = {
    "siggraph": {"conference paper track", "conference papers", "technical papers"},
    "iclr": {"poster", "conference track"},
    "rt": {"symposium track", "st"},
    "acl": {"long papers"},
    "naacl": {"long papers"},
    "emnlp": {"long papers"},
}
# Some publishers label tracks in the paper DOI rather than the short DBLP booktitle.
ACL_DENY = re.compile(r"\.(?:short|findings|demo|industry|srw|tutorials?)[-.]", re.I)


def conference_ok(r, venue, aliases, procs):
    short = venue.rsplit("/", 1)[1]
    book = r["book"]
    if short == "isscc":
        first = re.match(r"([0-9]+)", r.get("pages", ""))
        if re.match(r"^1\.[1-4]\s", r["title"]) and first and int(first[1]) < 50:
            return False
        if re.match(
            r"^(?:EE\d+[: .]|(?:evening|plenary|panel) session\b)", r["title"], re.I
        ):
            return False
    m = re.fullmatch(r"(.+?)(?:\s*\(([^()]+)\))?", book)
    if not m or m[1].casefold() not in aliases[venue]:
        return False
    sub = (m[2] or "").lower()
    if sub and not sub.isdigit() and sub not in ACCEPTED_PARTS.get(short, set()):
        return False
    if any(
        v in r["title"].lower()
        for v in (
            "(extended abstract)",
            "(invited talk)",
            "(poster abstract)",
            "(demo paper)",
        )
    ):
        return False
    if BAD_PROCEEDINGS.search(procs.get(r["crossref"], "")):
        return False
    if short in ("acl", "naacl", "emnlp") and ACL_DENY.search(r.get("doi") or ""):
        return False
    # Fixed-size short/demonstration records in mixed volumes are often identifiable only by pagination.
    pp = r.get("pages") or ""
    span = re.fullmatch(r"(?:\d+:)?(\d+)\s*[-–]\s*(?:\d+:)?(\d+)", pp)
    if span and int(span[2]) - int(span[1]) + 1 < SHORT_FORMAT.get(short, 6):
        return False
    if pp.isdigit() and short in ("cogsci", "dcc", "siggraph"):
        return False
    return True


def choose_venue(r, venues, aliases, linked, procs):
    s = r["stream"]
    if s == "conf/mlsys":
        return None  # The official MLSys volumes are imported by mlsys.py.
    if FRONT.search(r["title"]) or REVIEW.search(r["title"]):
        return None
    if r["type"] == "article":
        candidates = [v for v in linked.get(r["key"], []) if v in venues]
        if s in EXTRA:
            candidates.append(EXTRA[s])
        if s in venues and venues[s]["kind"] == "journal":
            candidates.append(s)
        if not candidates:
            return None
        # Journal-first track papers can be listed at both a journal and a conference.
        # Count once at the strongest eligible grade; preserve the IDs as provenance.
        order = {"A": 1, "B": 2, "补充": 0}
        return sorted(
            set(candidates),
            key=lambda v: (
                order[venues[v]["level"]],
                venues[v]["kind"] != "conference",
                v,
            ),
        )[0]
    venue = EXTRA.get(s, s)
    return (
        venue if venue in aliases and conference_ok(r, venue, aliases, procs) else None
    )


def build(beg, end, allow_partial=False):
    catalog = load_catalog()
    venues = {r["id"]: r for r in catalog}
    cnt = defaultdict(Counter)
    external = ROOT / f"ext-{beg}-{end}"
    ext_stats = {}
    external_files = []
    published_report = external / "report.json"
    previous = (
        json.loads(published_report.read_text()) if published_report.exists() else {}
    )
    for ident, source in SOURCES.items():
        stat = external / (source + ".status.json")
        works = external / (source + ".works.gz")
        status = (
            json.loads(stat.read_text()) if stat.exists() else previous.get(ident, {})
        )
        if not works.exists() or "error" in status:
            if not allow_partial:
                raise RuntimeError(
                    "External source incomplete: " + ident + " " + str(status)
                )
            ext_stats[ident] = {
                "status": "missing",
                "reason": status.get("error", "抓取尚未完成"),
            }
        else:
            external_files.append(works)
            ext_stats[ident] = {"status": "observed", **status}
    if "conf/mlsys" in venues:
        mlsys_dir = ROOT / f"mlsys-{beg}-{end}"
        if (mlsys_dir / "report.json").is_file() and (mlsys_dir / "works.jsonl.gz").is_file():
            ext_stats["conf/mlsys"] = json.loads((mlsys_dir / "report.json").read_text())
            external_files.append(mlsys_dir / "works.jsonl.gz")
        elif not allow_partial:
            raise RuntimeError("Missing official MLSys proceedings")
    dtco_dir = ROOT / f"dtco-{beg}-{end}"
    dtco_report = dtco_dir / "report.json"
    if dtco_report.exists():
        dtco_stats = json.loads(dtco_report.read_text())
        for short in ("iedm", "vlsi"):
            venue_id = f"special/{short}-dtco"
            ext_stats[venue_id] = dtco_stats[venue_id]
            external_files.append(dtco_dir / (short + ".works.gz"))
    elif not allow_partial:
        raise RuntimeError("Missing checked DTCO proceedings sources")
    links = defaultdict(list)
    for line in (ROOT / "linked.tsv").open():
        k, s = line.rstrip().split("\t")
        links[k].append(s)
    procs = json.loads((ROOT / "proceedings.json").read_text())
    session_file = ROOT / "isscc-sessions.json"
    session_data = json.loads(session_file.read_text()) if session_file.exists() else {}
    aliases = {
        v["id"]: {
            w.casefold()
            for w in [v["name"], *AREA_ALIASES.get(v["id"].rsplit("/", 1)[-1], [])]
        }
        for v in catalog
        if v["kind"] == "conference"
    }
    names = {}
    orcid_map = {}
    with gzip.open(ROOT / "people.tsv.gz", "rt") as f:
        for line in f:
            pid, ids, *variants = line.rstrip("\n").split("\t")
            for name in variants:
                if name in names and names[name] != pid:
                    names[name] = None
                else:
                    names[name] = pid
            for ident in ids.split("|"):
                if ident:
                    orcid_map[ident] = pid if orcid_map.get(ident, pid) == pid else None
    print("Loaded DBLP name variants", len(names), flush=True)
    all_dois = set()
    unidentified_works = 0
    unsigned_works = 0
    excluded = 0
    duplicates = 0
    total = 0
    unresolved = 0
    candidate = ROOT / f"candidates-{beg}-{end[:4]}.gz"
    tmp = ROOT / "works.publish.tmp"
    with gzip.open(tmp, "wt", compresslevel=2) as dst:

        def write(w):
            nonlocal duplicates, total, unresolved, unidentified_works, unsigned_works
            if w.get("doi"):
                if w["doi"] in all_dois:
                    duplicates += 1
                    return
                all_dois.add(w["doi"])
            unresolved += sum(not a.get("id") for a in w["authors"])
            unidentified_works += not any(a.get("id") for a in w["authors"])
            unsigned_works += not w["authors"]
            dst.write(json.dumps(w, ensure_ascii=False, separators=(",", ":")) + "\n")
            for v in w.get("listedVenues", [w["venue"]]):
                cnt[v][str(w["year"])] += 1
            total += 1

        with gzip.open(candidate, "rt") as src:
            for line in src:
                r = json.loads(line)
                venue = choose_venue(r, venues, aliases, links, procs)
                if not venue:
                    excluded += 1
                    continue
                authors = []
                for name in r["authors"]:
                    ident = r.get("orcids", {}).get(name)
                    pid = orcid_map.get(ident) if ident else names.get(name)
                    uid = (
                        "dblp:" + pid if pid else ("orcid:" + ident if ident else None)
                    )
                    if uid:
                        author = {"id": uid, "name": name}
                        if ident:
                            author["orcid"] = ident
                    else:
                        author = {"name": name}
                    authors.append(author)
                w = dict(
                    key=r["key"],
                    doi=r["doi"],
                    year=r["year"],
                    title=r["title"],
                    venue=venue,
                    authors=authors,
                    type=r["type"],
                    url="https://dblp.org/rec/" + r["key"],
                )
                other = {v for v in links.get(r["key"], []) if v in venues}
                if r["type"] == "article" and r["stream"] in venues:
                    other.add(r["stream"])
                other.add(venue)
                if len(other) > 1:
                    w["listedVenues"] = sorted(other)
                if r["book"]:
                    w["section"] = r["book"]
                if venue == "conf/isscc":
                    session = re.match(r"^(\d{1,2})\.\d{1,2}\s", r["title"])
                    meta = session_data.get(str(r["year"]), {})
                    heading = (
                        meta.get("sessions", {}).get(session[1]) if session else None
                    )
                    if heading:
                        w["section"] = heading
                        w["sectionUrl"] = meta["url"]
                write(w)
        for fn in external_files:
            with gzip.open(fn, "rt") as src:
                for line in src:
                    r = json.loads(line)
                    if r["venue"] != "conf/mlsys" and (FRONT.search(r["title"]) or REVIEW.search(r["title"])):
                        excluded += 1
                        continue
                    for a in r["authors"]:
                        if orcid_map.get(a.get("orcid")):
                            a["id"] = "dblp:" + orcid_map[a["orcid"]]
                    write(r)
    if total < 1000:
        raise RuntimeError("Unexpectedly small input. Previous snapshot retained.")
    notes = [
        "CCF 第七版 A 类 95 项、B 类 245 项，两个期刊跨方向重复列出。去重后 338 个刊会，另设 ISSCC、JSSC、Nature Electronics、MLSys，以及只纳入具有逐篇 DTCO 证据的 IEDM 和 VLSI Symposium。",
        "MLSys 按官方逐卷正式论文收录，2018 年 SysML 仅接受非存档稿件，正式卷从 2019 年开始。作者身份按对应论文的 DBLP 记录或题名及完整有序署名吻合的预印本核验。",
        "DBLP 按出版年份读取。主会议用会议录、分卷、页码和 DOI 稿型筛查；混合卷有些论文缺少稿型，无法逐篇确认正式长文。统计为可识别的研究论文候选集。",
        "期刊使用 DBLP 或 Crossref 的文章类型并剔除可识别的综述、编者按、更正等；Nature Electronics 额外按出版社的 Article 目录核对。",
        "保留来源原署名与原顺序。无稳定 ID 的署名和无作者的书目仍收录，作者榜只计入可消歧身份。跨来源以 DOI、DBLP PID 或 ORCID 对齐。",
        f"{end[:4]} 年截至采集日，尚未收录的论文及尚未完整出版的卷次会造成缺口。",
        "多刊会共同索引的相同论文在总数据内只保存一次。来源覆盖统计保留共同收录关系，因此各来源数量可能重叠。",
    ]
    coverage = dict(
        retrievedAt=str(date.today()),
        years=[beg, int(end[:4])],
        through=end,
        status="partial",
        complete=False,
        summary=f"按所列口径收录 {total:,} 篇；主会议混合卷与当年出版数据存在覆盖缺口。",
        records=total,
        duplicatesRemoved=duplicates,
        excludedCandidates=excluded,
        worksWithoutAuthorID=unidentified_works,
        worksWithoutByline=unsigned_works,
        unresolvedAuthors=unresolved,
        sources=[
            dict(
                name="CCF 第七版正式目录",
                url="https://www.ccf.org.cn/Academic_Evaluation/By_category/",
            ),
            dict(
                name="DBLP XML",
                url="https://dblp.org/xml/",
                version=(
                    json.loads((ROOT / "version.json").read_text()).get("version")
                    if (ROOT / "version.json").exists()
                    else None
                ),
            ),
            dict(name="IEDM 官方会议议程", url="https://ieee-iedm.org/"),
            dict(name="MLSys 官方论文集", url="https://proceedings.mlsys.org/"),
            dict(
                name="VLSI Symposium 官方技术议程",
                url="https://archive.vlsisymposium.org/",
            ),
            dict(name="DBLP 知识图谱", url="https://sparql.dblp.org/"),
            dict(
                name="Crossref 元数据及公开 ORCID",
                url="https://www.crossref.org/documentation/retrieve-metadata/rest-api/",
            ),
            dict(
                name="Nature Electronics 原创论文",
                url="https://www.nature.com/natelectron/articles?type=article",
            ),
        ],
        catalogListings=340,
        uniqueCcfVenues=338,
        notes=notes,
        venues=[
            dict(
                id=v["id"],
                name=v["name"],
                level=v["level"],
                area=v["area"],
                count=sum(cnt[v["id"]].values()),
                byYear={
                    str(y): cnt[v["id"]][str(y)] for y in range(beg, int(end[:4]) + 1)
                },
                status="observed" if cnt[v["id"]] else "missing",
                **({"detail": ext_stats[v["id"]]} if v["id"] in ext_stats else {}),
            )
            for v in catalog
        ],
    )
    prior = ROOT / "coverage.json"
    if prior.is_file():
        old = json.loads(prior.read_text())
        if old.get("years") == coverage["years"]:
            if total < 0.95 * old.get("records", 0):
                raise RuntimeError(
                    "Large same-window count regression; existing snapshot retained"
                )
            old_venues = {v["id"]: v["count"] for v in old.get("venues", [])}
            lost = [
                v["name"]
                for v in coverage["venues"]
                if not v["count"] and old_venues.get(v["id"], 0) > 0
            ]
            if lost:
                raise RuntimeError(
                    "Previously covered venue disappeared: " + ", ".join(lost)
                )
    temp_report = ROOT / "coverage.publish.tmp"
    temp_report.write_text(json.dumps(coverage, ensure_ascii=False, indent=2))
    tmp.replace(ROOT / "works.jsonl.gz")
    temp_report.replace(ROOT / "coverage.json")
    print(
        "Published",
        total,
        "papers;",
        sum(bool(c) for c in cnt.values()),
        "observed sources;",
        unresolved,
        "unresolved author signatures",
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--from", dest="beg", type=int, default=2017)
    p.add_argument("--through", default=str(date.today()))
    p.add_argument("--allow-partial", action="store_true")
    a = p.parse_args()
    build(a.beg, a.through, a.allow_partial)
