"""Read technical session headings from ISSCC's official annual press kits."""

import argparse
import concurrent.futures
import html
import json
import re
from urllib import parse
from datetime import date

import fitz
from external import get, ROOT

URL = "https://www.isscc.org/past-conferences"


def session_headers(year_url):
    year, url = year_url
    with fitz.open(stream=get(url), filetype="pdf") as pdf:
        texts = [p.get_text(sort=True) for p in pdf]
    result = {}
    for text in texts:
        for line in text.splitlines():
            m = re.search(
                r"\bSession\s+(\d{1,2})\s+(?:Overview\s*[:—-]\s*)(.*?)\s*\.{2,}",
                line,
                flags=re.I,
            )
            if m and 2 <= int(m[1]) <= 60 and 3 <= len(m[2]) < 120:
                result[m[1]] = " ".join(m[2].split())
    result["1"] = "Plenary Session — Invited Papers"
    return year, {"url": url, "sessions": result}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="beg", type=int, default=date.today().year - 9)
    ap.add_argument("--to", type=int, default=date.today().year)
    args = ap.parse_args()
    htmlpage = get(URL).decode()
    urls = {}
    for m in re.finditer(r"\b((?:19|20)\d{2}):\s*(.*?)</li>", htmlpage, re.S):
        y = int(m[1])
        if not args.beg <= y <= args.to:
            continue
        for a in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>([^<]+)</a>', m[2]):
            if "press kit" in a[2].lower():
                urls[str(y)] = parse.urljoin(URL, html.unescape(a[1]))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        result = dict(pool.map(session_headers, urls.items()))
    if not result:
        raise ValueError("No ISSCC programs from requested years")
    expected_years = {
        str(y) for y in range(args.beg, min(args.to, date.today().year - 1) + 1)
    }
    if not expected_years.issubset(result):
        raise RuntimeError(
            "ISSCC archive is missing previously completed years: "
            + str(sorted(expected_years - set(result)))
        )
    if any(len(d["sessions"]) < 10 for d in result.values()):
        raise RuntimeError("ISSCC program headers were not recognized")
    target = ROOT / "isscc-sessions.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    tmp.replace(target)
    print({year: len(d["sessions"]) for year, d in result.items()}, flush=True)


if __name__ == "__main__":
    main()
