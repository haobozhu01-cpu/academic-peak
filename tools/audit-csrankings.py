"""Compare local paper and author IDs with an externally supplied CSRankings snapshot.

Example: python3 tools/audit-csrankings.py --counts /tmp/generated-author-info.csv
  --faculty /tmp/csrankings.csv --data data --source /path/to/peak-source --output /tmp/audit.json

The six fixed institution/area cells use default primary conferences. Within each cell
select the first and lower-median faculty with >=2 papers, ordered by raw count,
adjusted count, then name. The aggregate CSV cannot identify individual missing papers.
The separate DBLP candidate-to-release comparison uses exact paper keys.
"""

import argparse
import csv
import gzip
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

CELLS = {
    "arch": (("University of Michigan", "ETH Zurich"), ("asplos", "isca", "micro")),
    "eda": (("University of Texas at Austin", "Chinese University of Hong Kong"), ("dac", "iccad")),
    "ml": (("Stanford University", "Carnegie Mellon University"), ("iclr", "icml", "nips")),
}


def sample(counts, faculty, start, end):
    with faculty.open(encoding="utf-8-sig", newline="") as stream:
        roster = {r["name"]: r for r in csv.DictReader(stream)}
    cells = {(s, v): field for field, (schools, venues) in CELLS.items() for s in schools for v in venues}
    totals = defaultdict(lambda: [0, Decimal(0)])
    with counts.open(encoding="utf-8-sig", newline="") as stream:
        for r in csv.DictReader(stream):
            field = cells.get((r["dept"], r["area"]))
            if field and start <= int(r["year"]) <= end:
                entry = totals[field, r["dept"], r["name"]]
                entry[0] += int(Decimal(r["count"]))
                entry[1] += Decimal(r["adjustedcount"])
    samples = []
    for field, (schools, venues) in CELLS.items():
        for school in schools:
            candidates = [(name, raw, adj) for (area, dept, name), (raw, adj) in totals.items()
                          if area == field and dept == school and raw >= 2]
            candidates.sort(key=lambda entry: (-entry[1], -entry[2], entry[0]))
            if not candidates:
                continue
            midpoint = max(1, (len(candidates) - 1) // 2) if len(candidates) > 1 else 0
            for pos in sorted({0, midpoint}):
                name, raw, _ = candidates[pos]
                person = roster.get(name)
                if not person or person.get("affiliation") != school:
                    raise ValueError(f"Faculty roster does not match the counts for {name} at {school}")
                samples.append({"school": school, "field": field, "name": name, "position": pos + 1,
                                "cellSize": len(candidates), "csrCount": raw, "venues": list(venues),
                                "orcid": person.get("orcid", ""), "facultyUrl": person["homepage"]})
    return samples


def identities(people, samples):
    by_name = {s["name"]: s for s in samples}
    by_orcid = {s["orcid"]: s for s in samples if s["orcid"]}
    candidates = defaultdict(list)
    with gzip.open(people, "rt", encoding="utf8") as stream:
        for line in stream:
            pid, orcid_text, *names = line.rstrip("\r\n").split("\t")
            orcids = set(orcid_text.split("|")) - {""}
            matches = {n for n in names if n in by_name}
            matches.update(by_orcid[o]["name"] for o in orcids if o in by_orcid)
            for name in matches:
                expected = by_name[name]["orcid"]
                if not orcids or not expected or expected in orcids:
                    candidates[name].append((pid, expected in orcids, names))
    for s in samples:
        hits = candidates[s["name"]]
        if len(hits) != 1:
            raise ValueError(f"Ambiguous or absent DBLP identity for {s['name']}: {len(hits)} candidates")
        pid, same_orcid, aliases = hits[0]
        s.update(pid=pid, dblpUrl="https://dblp.org/pid/" + pid,
                 sameOrcid=same_orcid, aliases=aliases,
                 raw=[], missingFromReleasedCorpus=[], identityConflicts=set(), releasedUnderOtherVenue=[])


def audit(args):
    manifest = json.loads((args.data / "manifest.json").read_text())
    end = args.end or manifest["lastYear"]
    start = args.start if args.start is not None else end - 2
    if not manifest["firstYear"] <= start <= end <= manifest["lastYear"]:
        raise ValueError("Requested interval is outside the locally published paper partitions")
    samples = sample(args.counts, args.faculty, start, end)
    identities(args.source / "people.tsv.gz", samples)
    with gzip.open(args.data / Path(manifest["ratingInput"]["path"]).name, "rt") as stream:
        rated = {r["key"]: r for r in json.load(stream)["papers"]}
    cells = defaultdict(list)
    keys = defaultdict(set)
    released_keys = set()
    scoped_keys = defaultdict(set)
    for s in samples:
        for v in s["venues"]:
            cells["conf/" + v].append(s)
    for year in range(start, end + 1):
        with gzip.open(args.data / "papers" / f"{year}.jsonl.gz", "rt") as stream:
            for line in stream:
                r = json.loads(line)
                key = r["key"]
                released_keys.add(key)
                venues = {r["venue"], *r.get("listedVenues", ())}
                scoped = {s["name"]: s for v in venues for s in cells.get(v, ())}
                for s in scoped.values():
                    scoped_keys[s["name"]].add(key)
                    ids = {"dblp:" + s["pid"]}
                    if s["orcid"]:
                        ids.add("orcid:" + s["orcid"])
                    authors = r["authors"]
                    verified = any(a.get("id") in ids or
                                   (not a.get("id") and s["orcid"] and a.get("orcid") == s["orcid"])
                                   for a in authors)
                    if not verified:
                        if any(a["name"] in s["aliases"] for a in authors):
                            s["identityConflicts"].add(key)
                        continue
                    keys[s["name"]].add(key)
                    score = rated.get(key)
                    s["raw"].append({"key": key, "year": year, "title": r["title"],
                                     "ratingPaper": bool(score), "ratingAuthor": bool(score and ids.intersection(score["authorIds"]))})
    candidates = args.candidates or args.source / f"candidates-{manifest['firstYear']}-{manifest['lastYear']}.gz"
    with gzip.open(candidates, "rt") as stream:
        for line in stream:
            r = json.loads(line)
            if not start <= r["year"] <= end:
                continue
            for s in cells.get(r["stream"], ()):
                if r["key"] in keys[s["name"]]:
                    continue
                names = set(r["authors"])
                if names.intersection(s["aliases"]) or (s["orcid"] and s["orcid"] in r.get("orcids", {}).values()):
                    key = r["key"]
                    if key in scoped_keys[s["name"]]:
                        s["identityConflicts"].add(key)
                    elif key in released_keys:
                        s["releasedUnderOtherVenue"].append(key)
                    else:
                        s["missingFromReleasedCorpus"].append({k: r.get(k) for k in ("key","title","year","book","pages","doi","crossref")})
    raw_keys, rated_keys, counted_keys = set(), set(), set()
    for s in samples:
        s["identityConflicts"] = sorted(s["identityConflicts"])
        s["releasedUnderOtherVenue"] = sorted(set(s["releasedUnderOtherVenue"]))
        rows = sorted(s.pop("raw"), key=lambda r: (r["year"], r["key"]))
        s["releasedCount"] = len(rows)
        s["ratingPaperCount"] = sum(r["ratingPaper"] for r in rows)
        s["ratingAuthorCount"] = sum(r["ratingAuthor"] for r in rows)
        s["ratedIdentityMissing"] = [r["key"] for r in rows if r["ratingPaper"] and not r["ratingAuthor"]]
        s["firstLast"] = [rows[0], rows[-1]] if len(rows) > 1 else rows
        s["withoutRatingKey"] = [r["key"] for r in rows if not r["ratingPaper"]]
        raw_keys.update(r["key"] for r in rows)
        rated_keys.update(r["key"] for r in rows if r["ratingPaper"])
        counted_keys.update(r["key"] for r in rows if r["ratingAuthor"])
    return {"fromYear": start, "throughYear": end, "localAsOf": manifest["asOf"],
            "ratingInputSha256": manifest["ratingInput"]["sha256"], "people": samples,
            "distinctReleased": len(raw_keys), "distinctRatingPapers": len(rated_keys),
            "distinctRatingPapersWithSampledAuthor": len(counted_keys),
            "interpretation": "CSRankings supplies aggregate counts. An unmatched count or topic is a review lead, not evidence of an omitted original paper."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for arg in ("data", "source", "counts", "faculty"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--candidates", type=Path, help="Override the extracted DBLP candidate file")
    parser.add_argument("--start", type=int)
    parser.add_argument("--end", type=int)
    parser.add_argument("--output", type=Path, help="Write the local comparison report here (default: stdout)")
    options = parser.parse_args()
    report = json.dumps(audit(options), ensure_ascii=False, indent=2) + "\n"
    if options.output:
        options.output.write_text(report, encoding="utf8")
    else:
        print(report, end="")
