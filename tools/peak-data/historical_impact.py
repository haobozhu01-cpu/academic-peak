"""Select historical papers by Crossref citations within each publication year and research track."""

import argparse
import gzip
import hashlib
import json
import re
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from export_corpus import AXES, bundle_classics
from focus import normalized_doi


TRACKS = (*AXES, "dtco")
MIN_CITATIONS = 20


def checked_date(value):
    if not isinstance(value, str):
        raise ValueError("Missing citation observation date")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError(f"Invalid citation observation date {value!r}") from exc


def check_source(citations, cutoff_year):
    if citations.get("source") != "Crossref" or citations.get("field") != "is-referenced-by-count":
        raise ValueError("Historical citations must use Crossref is-referenced-by-count")
    if citations.get("throughYear") != cutoff_year:
        raise ValueError("Citation snapshot throughYear does not match this ranking window")
    snapshot_date = checked_date(citations.get("asOf"))
    retrieved = {normalized_doi(k):checked_date(v) for k,v in citations["retrievedAt"].items()}
    counts = {}
    for key, count in citations["counts"].items():
        doi = normalized_doi(key)
        if not doi.startswith("10.") or "/" not in doi or type(count) is not int or count < 0:
            raise ValueError(f"Invalid DOI citation observation {key!r}: {count!r}")
        if doi not in retrieved or retrieved[doi] > snapshot_date:
            raise ValueError(f"Missing or inconsistent observation date for {doi}")
        if doi in counts and counts[doi] != count:
            raise ValueError(f"Conflicting citation observations for {doi}")
        counts[doi] = count
    return counts, retrieved


def build_report(rating, manifest, citations):
    first_year, last_year = manifest["firstYear"], manifest["lastYear"]
    if rating["asOf"] != manifest["asOf"]:
        raise ValueError("Rating input and manifest release dates differ")
    cutoff_year = last_year - 3
    counts, retrieved = check_source(citations, cutoff_year)
    cohorts = defaultdict(list)
    historical = {}
    seen_keys = set()
    doi_owners = {}
    resolved = citations.get("resolvedDois", {})
    if not isinstance(resolved, dict):
        raise ValueError("Invalid resolvedDois mapping")
    input_doi_owners = defaultdict(set)
    for paper in rating["papers"]:
        original = normalized_doi(paper.get("doi"))
        if original:
            input_doi_owners[original].add(paper["key"])
    resolved_count = 0
    recent = 0
    for paper in rating["papers"]:
        key, year = paper["key"], paper["year"]
        if key in seen_keys:
            raise ValueError(f"Duplicate paper key in rating input: {key}")
        seen_keys.add(key)
        if not first_year <= year <= last_year:
            raise ValueError(f"Paper outside the release window: {key}")
        if year > cutoff_year:
            recent += 1
            continue
        doi = normalized_doi(paper.get("doi"))
        if not doi and key in resolved:
            doi = normalized_doi(resolved[key])
            if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
                raise ValueError(f"Invalid resolved DOI for {key}")
            if doi in input_doi_owners:
                raise ValueError(f"Duplicate resolved DOI shared with an existing input record: {doi}")
            resolved_count += 1
        if doi:
            if doi in doi_owners:
                raise ValueError(f"Duplicate historical DOI in rating input: {doi_owners[doi]} and {key}")
            doi_owners[doi] = key
        historical[key] = (year, doi)
        for axis in set(paper.get("tags", ())).intersection(TRACKS):
            cohorts[year, axis].append(key)

    papers, groups = {}, []
    for year in range(first_year, cutoff_year + 1):
        for axis in TRACKS:
            cohort = cohorts[year, axis]
            observations = [(counts[historical[k][1]], k) for k in cohort if historical[k][1] in counts]
            matched, size = len(observations), len(cohort)
            eligible = size >= 20 and 10 * matched >= 9 * size
            group = {"year":year, "axis":axis, "size":size, "matched":matched, "eligible":eligible,
                     "rankLimit":None, "percentileCutoff":None, "cutoff":None, "qualified":0}
            groups.append(group)
            if not eligible:
                continue
            # Integer division fixes the published top-5% rounding for every size.
            rank_limit = max(1, matched // 20)
            observations.sort(key=lambda pair: (-pair[0], pair[1]))
            percentile_cutoff = observations[rank_limit - 1][0]
            cutoff = max(MIN_CITATIONS, percentile_cutoff)
            group.update(rankLimit=rank_limit, percentileCutoff=percentile_cutoff, cutoff=cutoff)
            previous_count, rank = None, 0
            for position, (count, key) in enumerate(observations, start=1):
                if count < cutoff:
                    break
                if count != previous_count:
                    rank = position
                    previous_count = count
                doi = historical[key][1]
                if key not in papers:
                    papers[key] = {"year":year, "citations":count, "doi":doi,
                                   "url":"https://api.crossref.org/works/" + quote(doi, safe="/"),
                                   "fetchedAt":retrieved[doi], "cohorts":{}}
                papers[key]["cohorts"][axis] = {"rank":rank, "size":size, "matched":matched, "cutoff":cutoff}
                group["qualified"] += 1

    dois = set(doi_owners)
    matched = len(dois.intersection(counts))
    looked_up = len(dois.intersection(retrieved))
    coverage = {"eligible":len(historical), "recent":recent, "withDoi":len(dois), "resolvedDoi":resolved_count,
                "noDoi":len(historical)-len(dois), "lookedUp":looked_up, "matched":matched,
                "unmatchedAfterLookup":looked_up-matched, "unqueriedDoi":len(dois)-looked_up,
                "qualified":len(papers), "groups":len(groups), "eligibleGroups":sum(g["eligible"] for g in groups)}
    return {"schemaVersion":1, "source":"Crossref", "field":"is-referenced-by-count", "asOf":manifest["asOf"],
            "citationAsOf":citations["asOf"], "lastYear":last_year, "throughYear":cutoff_year,
            "coverage":coverage, "groups":groups, "papers":papers}


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf8")


def publish(data, source):
    manifest_path = data / "manifest.json"
    original_manifest = manifest_path.read_bytes()
    manifest = json.loads(original_manifest)
    rating_path = data / Path(manifest["ratingInput"]["path"]).name
    with gzip.open(rating_path, "rt", encoding="utf8") as stream:
        rating = json.load(stream)
    citations = json.loads((source / "historical-citations.json").read_text(encoding="utf8"))
    report = build_report(rating, manifest, citations)
    # Prepare all files before replacing any member of the release. The manifest is published last.
    with TemporaryDirectory(dir=data.parent) as temp:
        stage = Path(temp)
        output = stage / "classic-evidence.json"
        write_json(output, report)
        shutil.copyfile(rating_path, stage / rating_path.name)
        bundle_classics(stage, report, manifest)
        manifest["classicEvidence"] = {"path":"data/" + output.name, "count":len(report["papers"]),
                                       "bytes":output.stat().st_size, "sha256":hashlib.sha256(output.read_bytes()).hexdigest()}
        write_json(stage / "manifest.json", manifest)
        if manifest_path.read_bytes() != original_manifest:
            raise ValueError("Release manifest changed while building historical evidence")
        for name in (output.name, rating_path.name, "research-groups.json", "manifest.json"):
            (stage / name).replace(data / name)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()
    result = publish(args.data, args.source)
    print(json.dumps(result["coverage"], ensure_ascii=False))
