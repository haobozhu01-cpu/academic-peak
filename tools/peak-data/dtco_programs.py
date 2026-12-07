"""Verified proceedings programs used to check presentation type and DTCO candidates."""

import concurrent.futures
import hashlib
import json
import fitz

from external import get
from paths import ROOT

IEDM_BASE = "https://ieee-iedm.org/wp-content/uploads/"
VLSI_BASE = "https://archive.vlsisymposium.org/"
PROGRAMS = {
    **{
        f"iedm-{y}": [IEDM_BASE + f"2026/05/{y}-IEDM-Archive.pdf"]
        for y in range(2017, 2024)
    },
    "iedm-2024": [IEDM_BASE + "2026/05/IEDM2024Archive.pdf"],
    "iedm-2025": [IEDM_BASE + "2026/11/IEDM-2025-Final-Program-v5.pdf"],
    "iedm-2026": [IEDM_BASE + "2026/11/2026_IEDM_Program_v3.pdf"],
    "vlsi-2017": [
        VLSI_BASE + "17web/files/VLSI2017_Tech_program.pdf?170531",
        VLSI_BASE + "17web/files/VLSI2017_Circ_program.pdf?170531",
    ],
    "vlsi-2018": [
        VLSI_BASE
        + "20web/2018/wp-content/uploads/sites/14/2018/05/18-Tech-Program-web.pdf",
        VLSI_BASE
        + "20web/2018/wp-content/uploads/sites/14/2018/04/18-Circ-Program.pdf",
    ],
    "vlsi-2023": [VLSI_BASE + "23web/files/program/VLSI2023_Advanceprogram0612.pdf"],
    "vlsi-2019": [
        VLSI_BASE + "19web/files/Tech2019AD0530.pdf",
        VLSI_BASE + "19web/files/Circ2019AD0530.pdf",
    ],
    "vlsi-2021": [
        VLSI_BASE + "21web/files/program/VLSI2021_Advance_Program_Tech_20210609.pdf",
        VLSI_BASE + "21web/files/program/VLSI2021_Advance_Program_Circ_20210609.pdf",
    ],
    "vlsi-2024": [
        VLSI_BASE + "24web/wp-content/uploads/2022/05/AdvanceProgram-6-14-combined.pdf"
    ],
    "vlsi-2025": [
        VLSI_BASE + "25web/wp-content/uploads/VLSI2025_Advanceprogram0611.pdf"
    ],
    "vlsi-2026": [
        VLSI_BASE + "26web/wp-content/uploads/2026/05/VLSI26_Program_Finalv2.pdf"
    ],
}


def pages(source):
    url = source
    cache = ROOT / "dtco-programs"
    cache.mkdir(exist_ok=True, parents=True)
    fn = cache / (hashlib.sha256(url.encode()).hexdigest()[:18] + ".json")
    if fn.exists():
        return json.loads(fn.read_text())
    with fitz.open(stream=get(url), filetype="pdf") as pdf:
        result = {"url": url, "pages": [p.get_text() for p in pdf]}
    if not any(len(t) > 400 for t in result["pages"]):
        raise ValueError("Empty program " + url)
    tmp = fn.with_suffix(".tmp")
    tmp.write_text(json.dumps(result))
    tmp.replace(fn)
    return result


if __name__ == "__main__":
    urls = [u for v in PROGRAMS.values() for u in v]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as p:
        for u, doc in zip(urls, p.map(pages, urls)):
            print(len(doc["pages"]), u, flush=True)
