"""Export official decisions and current-edition paper awards for two complete AI decisions lists plus selected hardware awards and MLSys award records.

python3 tools/peak-data/recognition.py
python3 tools/peak-data/recognition.py --cache-dir /tmp --works data/peak-source/works.jsonl.gz
The cache filenames are peak-recognition-iclr-2024.json and peak-recognition-neurips-2023.json.

The weekly importer discovers new papers from the MLSys proceedings. Award announcements
have varied between separate webpages, icons in accepted-paper lists and individual
certificates. Register verified awards in mlsys-awards.json under their edition year.
Use awardsUrl for the official announcement and, for each paper, its exact title, label
and proceedings paperUrl. A paper may supply its own official evidence url and track
(default: Conference). An empty edition records that its awards have not been verified.
"""
import argparse
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import tempfile
import unicodedata
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
ICLR_AWARDS = "https://media.iclr.cc/Conferences/ICLR2024/ICLR2024_Press_Release.pdf"
NEURIPS_AWARDS = "https://blog.neurips.cc/2023/12/11/announcing-the-neurips-2023-paper-awards/"
EDITIONS = (
    ("ICLR", 2024, {"ICLR.cc/2024/Conference": "Conference"}, ICLR_AWARDS),
    ("NeurIPS", 2023, {"NeurIPS.cc/2023/Conference": "Conference",
                       "NeurIPS.cc/2023/Track/Datasets_and_Benchmarks": "Datasets and Benchmarks"}, NEURIPS_AWARDS),
)
# Frozen, hand-checked transcription of the two cited official announcements.
# Test of Time awards are deliberately out of scope: those works were published in earlier editions.
AWARDS = {
    "ICLR": {
        "Outstanding Paper": [
            "Generalization in diffusion models arises from geometry-adaptive harmonic representations",
            "Learning Interactive Real-World Simulators",
            "Never Train from Scratch: Fair Comparison of Long-Sequence Models Requires Data-Driven Priors",
            "Protein Discovery with Discrete Walk-Jump Sampling",
            "Vision Transformers Need Registers",
        ],
        "Honorable Mention": [
            "Amortizing intractable inference in large language models",
            "Approximating Nash Equilibria in Normal-Form Games via Stochastic Optimization",
            "Beyond Weisfeiler-Lehman: A Quantitative Framework for GNN Expressiveness",
            "Flow Matching on General Geometries",
            "Is ImageNet worth 1 video? Learning strong image encoders from 1 long unlabelled video",
            "Meta Continual Learning Revisited: Implicitly Enhancing Online Hessian Approximation via Variance Reduction",
            "Model Tells You What to Discard: Adaptive KV Cache Compression for LLMs",
            "Proving Test Set Contamination in Black-Box Language Models",
            "Robust agents learn causal world models",
            "The mechanistic basis of data dependence and abrupt learning in an in-context classification task",
            "Towards a statistical theory of data selection under weak supervision",
        ],
    },
    "NeurIPS": {
        "Outstanding Main Track Paper": [
            "Privacy Auditing with One (1) Training Run",
            "Are Emergent Abilities of Large Language Models a Mirage?",
        ],
        "Outstanding Main Track Runner-Up": [
            "Scaling Data-Constrained Language Models",
            "Direct Preference Optimization: Your Language Model is Secretly a Reward Model",
        ],
        "Outstanding Datasets and Benchmarks Paper": [
            "ClimSim: A large multi-scale dataset for hybrid physics-ML climate emulation",
            "DecodingTrust: A Comprehensive Assessment of Trustworthiness in GPT Models",
        ],
    },
}


DAC_AWARDS = "https://ieee-ceda.org/paper-award/dac-best-paper-award"
DAC_2019 = "https://dac.com/56th-dac-2019-best-paper-presentation-recipients"
DAC_2024 = "https://dac.com/press-release/the-61st-dac-chips-to-systems-conference-best-paper-awards"
ISSCC_AWARDS = "https://www.isscc.org/s/ISSCC2024-AwardsHandout.pdf"
VLSI_AWARDS = "https://archive.vlsisymposium.org/24web/best-student-paper-award-winners/"

# The DOI identifies the conference version. A later journal extension cannot
# inherit the original paper's award based on a similar title or authors.
HARDWARE = [
    ("DAC",2019,"Research","Best Paper","DREAMPlace: Deep Learning Toolkit-Enabled GPU Acceleration for Modern VLSI Placement",
     "10.1145/3316781.3317803",DAC_2019),
    ("DAC",2021,"Research","Best Paper","Gemmini: Enabling Systematic Deep-Learning Architecture Evaluation via Full-Stack Integration",
     "10.1109/dac18074.2021.9586216",DAC_AWARDS),
    ("DAC",2023,"Research","Best Paper","Gamora: Graph Learning based Symbolic Reasoning for Large-Scale Boolean Networks",
     "10.1109/dac56929.2023.10247828",DAC_AWARDS),
    ("DAC",2023,"Research","Best Paper","RL-CCD: Concurrent Clock and Data Optimization using Attention-Based Self-Supervised Reinforcement Learning",
     "10.1109/dac56929.2023.10248008",DAC_AWARDS),
    ("DAC",2024,"Research","Best Paper","Token-Picker: Accelerating Attention in Text Generation with Minimized Memory Transfer via Probability Estimation",
     "10.1145/3649329.3655953",DAC_2024),
    ("ISSCC",2023,"Technical papers","Lewis Winner Award for Outstanding Paper",
     "Subtractive Photonic Waveguide-Coupled Photodetectors in 180nm Bulk CMOS",
     "10.1109/isscc42615.2023.10067724",ISSCC_AWARDS+"#page=2"),
    ("ISSCC",2023,"Technical papers","Lewis Winner Award for Outstanding Paper",
     "A 65nm CMOS Living-Cell Dynamic Fluorescence Sensor with 1.05fA Sensitivity at 600/700nm Wavelengths",
     "10.1109/isscc42615.2023.10067325",ISSCC_AWARDS+"#page=2"),
    ("ISSCC",2023,"Technical papers","Anantha P. Chandrakasan Award for Distinguished-Technical-Paper",
     "A 7.9fJ/Conversion-Step and 37.12aFrms Pipelined-SAR Capacitance-to-Digital Converter with kT/C Noise Cancellation and Incomplete-Settling-Based Correlated Level Shifting",
     "10.1109/isscc42615.2023.10067383",ISSCC_AWARDS+"#page=3"),
    ("VLSI Symposium",2021,"Circuits","Best Student Paper Award (Circuits)",
     "CHIMERA: A 0.92 TOPS, 2.2 TOPS/W Edge AI Accelerator with 2 MByte On-Chip Foundry Resistive RAM for Efficient Training and Inference",
     "10.23919/vlsicircuits52068.2021.9492347",VLSI_AWARDS),
    ("VLSI Symposium",2023,"Circuits","Best Student Paper Award (Circuits)",
     "An Energy-Efficient Impedance-Boosted Discrete-Time Amplifier Achieving 0.34 Noise Efficiency Factor and 389 MΩ Input Impedance",
     "10.23919/vlsitechnologyandcir57934.2023.10185212",VLSI_AWARDS),
    ("VLSI Symposium",2024,"Circuits","Best Student Paper Award (Circuits)",
     "A 76×55 X-Ray Energy Binning Dosimeter for Closed-Loop Cancer Radiotherapy",
     "10.1109/vlsitechnologyandcir46783.2024.10631452",VLSI_AWARDS),
]


def hardware_awards():
    by_edition = defaultdict(list)
    for venue,year,track,label,title,doi,url in HARDWARE:
        by_edition[venue,year].append(dict(venue=venue,year=year,track=track,label=label,title=title,
                                         doi=doi,url=url,paperUrl="https://doi.org/"+doi))
    records,summaries=[],[]
    for (venue,year), rows in by_edition.items():
        records.extend(rows)
        scope = {
            "DAC":"仅核查该年官方获奖名单中列名的研究最佳论文；工程报告与提名不在范围。",
            "ISSCC":"完整收录 2023 年 Lewis Winner 和 Anantha P. Chandrakasan 两个奖项，依据 2024 年颁奖手册。其他奖项不在范围。",
            "VLSI Symposium":"选取该年 Circuits 分支学生最佳论文。Technology 分支、其他奖和其他年份不在范围。",
        }[venue]
        summaries.append({"venue":venue,"year":year,"coverageType":"selected-award-categories",
                          "scope":scope,"awardsUrl":rows[0]["url"].split("#")[0],"includedTracks":[rows[0]["track"]],
                          "labelRows":len(rows),"decisionCounts":None,"distinctAcceptedPapersInTracks":None,
                          "includedLabels":dict(sorted(Counter(r["label"] for r in rows).items()))})
    return records,summaries


def mlsys_awards(source=Path(__file__).with_name("mlsys-awards.json")):
    """One row per award and published work. Originals and citations live in the reviewed index."""
    editions = json.loads(source.read_text(encoding="utf-8"))
    records, summaries = [], []
    for year_key, entry in sorted(editions.items(), key=lambda item: int(item[0])):
        year = int(year_key)
        papers = entry.get("papers", [])
        rows = []
        for paper in papers:
            rows.append({**paper, "venue":"MLSys", "year":year, "track":paper.get("track", "Conference"),
                         "url":paper.get("url", entry["awardsUrl"])})
        records.extend(rows)
        summary = {"venue":"MLSys", "year":year, "labelRows":len(rows), "decisionCounts":None,
                   "distinctAcceptedPapersInTracks":None, "includedTracks":sorted({r["track"] for r in rows}),
                   "includedLabels":dict(sorted(Counter(r["label"] for r in rows).items())),
                   "programUrl":entry.get("programUrl", f"https://mlsys.org/Conferences/{year}")}
        if rows:
            summary.update(coverageType="verified-paper-awards", awardsUrl=entry["awardsUrl"],
                           scope="按该届官方奖项目录或证书逐篇核对，保留奖项原名。每篇论文的展示安排另计。")
        else:
            summary.update(coverageType="unverified-awards", scope="尚未从该届公开主办方材料核实论文获奖名单。")
        summaries.append(summary)
    return records, summaries


def title_key(title):
    return " ".join(unicodedata.normalize("NFKC", unescape(title)).casefold().split()).strip().rstrip(".")


def recognition_key(year, venue, title):
    normalized = title_key(title)
    if venue == "MLSys":
        # DBLP and the proceedings differ in punctuation, including colon versus dash.
        normalized = "".join(c for c in normalized if c.isalnum())
    return year, venue, normalized


def group_id(url):
    parts = urlsplit(url or "")
    if parts.hostname == "openreview.net" and parts.path == "/group":
        return parse_qs(parts.query).get("id", [None])[0]


def forum(row):
    urls = [row.get("paper_url")] + [m.get("uri") for m in row.get("eventmedia", [])]
    for url in urls:
        link = urlsplit(url or "")
        if link.hostname == "openreview.net" and link.path == "/forum":
            fid = parse_qs(link.query).get("id", [None])[0]
            if fid:
                return "https://openreview.net/forum?id=" + fid


def program_bytes(url, cache):
    if cache and cache.exists():
        return cache.read_bytes()
    request = Request(url, headers={"User-Agent":"peak-bibliography/1.0 (public conference metadata)"})
    with urlopen(request, timeout=120) as response:
        raw = response.read()
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as temp:
            temp.write(raw)
        Path(temp.name).replace(cache)
    return raw


def edition(venue, year, groups, awards_url, cache_dir):
    host = venue.lower() + ".cc"
    program_url = f"https://{host}/static/virtual/data/{venue.lower()}-{year}-orals-posters.json"
    cache = cache_dir / f"peak-recognition-{venue.lower()}-{year}.json" if cache_dir else None
    raw = program_bytes(program_url, cache)
    program = json.loads(raw)
    if program.get("next") or program["count"] != len(program["results"]):
        raise ValueError(f"Incomplete official program: {program_url}")
    papers = {}
    for row in program["results"]:
        track = groups.get(group_id(row.get("sourceurl")))
        if not track:
            continue
        decision = row["decision"].casefold()
        label = {"accept (oral)":"Oral","accept (spotlight)":"Spotlight","accept (poster)":"Poster"}.get(decision)
        if label is None:
            raise ValueError(f"Unrecognized decision {decision!r} in {program_url}")
        paper_url = forum(row)
        if not paper_url:
            raise ValueError(f"Missing official paper identity at event {row['id']}")
        event_path = row["virtualsite_url"]
        if not event_path.startswith(f"/virtual/{year}/"):
            raise ValueError(f"Unexpected event URL {event_path}")
        record = {"title": unescape(row["name"]).strip(), "year":year, "venue":venue,
                  "track":track, "label":label, "url":urljoin("https://"+host,event_path),
                  "paperUrl":paper_url, "programDecision":row["decision"],
                  "programEventType":row["event_type"]}
        # A second poster slot for an oral paper points to the same OpenReview ID.
        # Give the actual oral event URL precedence when both are available.
        previous = papers.get(paper_url)
        if previous and (previous["label"], previous["track"]) != (label,track):
            raise ValueError(f"Conflicting program decisions: {paper_url}")
        if previous is None or row["event_type"] == "Oral":
            papers[paper_url] = record
    accepted = Counter(r["label"] for r in papers.values())
    if not all(accepted[k] > 0 for k in ("Oral","Spotlight","Poster")):
        raise ValueError(f"Program is missing expected decision categories: {program_url}")
    records = [r for r in papers.values() if r["label"] != "Poster"]
    by_title = defaultdict(list)
    for paper in papers.values():
        by_title[title_key(paper["title"])].append(paper)
    for label, titles in AWARDS[venue].items():
        for title in titles:
            found = by_title[title_key(title)]
            if len(found) != 1:
                raise ValueError(f"Unmatched award title {title!r} at {venue} {year}")
            records.append({**found[0], "label":label, "url":awards_url, "eventUrl":found[0]["url"]})
    summary = {"venue":venue,"year":year,"coverageType":"complete-official-decisions-and-current-paper-awards","programUrl":program_url,"programSha256":sha256(raw).hexdigest(),
               "awardsUrl":awards_url,"includedTracks":list(groups.values()),"programEventCount":program["count"],
               "distinctAcceptedPapersInTracks":len(papers),"decisionCounts":dict(sorted(accepted.items())),
               "labelRows":len(records),"includedLabels":dict(sorted(Counter(r["label"] for r in records).items()))}
    return records, summary


def link_local(records, path):
    if not path:
        return
    candidates = defaultdict(list)
    by_doi = defaultdict(list)
    for r in records:
        candidates[recognition_key(r["year"],r["venue"],r["title"])].append(r)
        if r.get("doi"):
            by_doi[r["doi"].lower()].append(r)
    matches = defaultdict(set)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            w = json.loads(line)
            doi = (w.get("doi") or "").lower()
            for r in by_doi.get(doi,[]):
                if w["year"] == r["year"]:
                    key = recognition_key(r["year"],r["venue"],r["title"])
                    matches[key].add((w["key"],doi))
            v = {"conf/nips":"NeurIPS", "conf/iclr":"ICLR", "conf/dac":"DAC",
                 "conf/isscc":"ISSCC", "conf/mlsys":"MLSys"}.get(w["venue"])
            if not v:
                continue
            key = recognition_key(w["year"],v,w["title"])
            if key in candidates:
                matches[key].add((w["key"], w.get("doi")))
    for key, ids in matches.items():
        if len(ids) == 1:
            publication, doi = next(iter(ids))
            for record in candidates[key]:
                record["key"] = publication
                if doi:
                    record["doi"] = doi


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"data/peak-source/recognition.json")
    parser.add_argument("--cache-dir", type=Path, help="reuse the complete two organizer JSON files")
    parser.add_argument("--works", type=Path, help="link exact, unambiguous local venue + title + year matches")
    args = parser.parse_args()
    records, summaries = [], []
    for specs in EDITIONS:
        group, summary = edition(*specs, args.cache_dir)
        records.extend(group)
        summaries.append(summary)
    hw_rows,hw_summaries = hardware_awards()
    records.extend(hw_rows)
    summaries.extend(hw_summaries)
    mlsys_rows,mlsys_summaries = mlsys_awards()
    records.extend(mlsys_rows)
    summaries.extend(mlsys_summaries)
    link_local(records,args.works)
    records.sort(key=lambda r:(r["year"],r["venue"],r["label"],r["title"].casefold(),r["paperUrl"]))
    result = {"version":1,
              "scope":"仅涵盖列出的会议、年份和轨道。Oral 与 Spotlight 取自官方录用决定。奖项按当届官方公告逐篇核对，含当届论文荣誉提名。普通海报、主旨和邀请报告、外部联合展示及往届论文时间检验奖均不在本表。",
              "matching":"AI 会议按当届 OpenReview 论文标识去重，硬件会议用 IEEE/ACM 的原会议 DOI。MLSys 以当届正式论文集条目关联。各项认定单独成行，论文获奖与展示形式分别核查。",
              "editions":summaries,"records":records}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=args.output.parent,delete=False) as temp:
        json.dump(result,temp,ensure_ascii=False,indent=2)
        temp.write("\n")
    Path(temp.name).replace(args.output)
    for s in summaries:
        print(s["venue"],s["year"],s["decisionCounts"],s["includedLabels"])
    print(f"{len(records)} recognition rows; {len({r['paperUrl'] for r in records})} unique papers; "
          f"{sum('key' in r for r in records)} label rows linked to the local bibliography")


if __name__ == "__main__":
    main()
