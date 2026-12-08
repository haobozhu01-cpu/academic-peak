"""Refresh paper metadata. The live website is published separately after ranking checks."""

import argparse
import concurrent.futures
import fcntl
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from urllib import request

from harvest import ROOT, URL

HERE = Path(__file__).resolve().parent


def run(script, *args):
    subprocess.run([sys.executable, "-u", str(HERE / script), *args], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="beg", type=int)
    ap.add_argument("--through", default=str(date.today()))
    a = ap.parse_args()
    end = date.fromisoformat(a.through)
    beg = a.beg or end.year - 9
    if beg > end.year or end > date.today():
        ap.error("The date window must end on or before today.")
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / ".fetch.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        refresh(beg, end)


def refresh(beg, end):
    run("catalog.py")
    with request.urlopen(request.Request(URL, method="HEAD"), timeout=30) as r:
        if r.status != 200 or r.headers.get_content_type() not in (
            "application/x-gzip",
            "application/gzip",
            "application/octet-stream",
        ):
            raise RuntimeError(
                "DBLP did not return an XML archive; previous snapshot retained"
            )
        expected = int(r.headers["Content-Length"])
        etag = r.headers.get("ETag")
        last = r.headers.get("Last-Modified")
    manifest = ROOT / "dump-state.json"
    prior = json.loads(manifest.read_text()) if manifest.exists() else {}
    if (
        prior.get("etag") != etag
        or not (ROOT / "dblp.xml.gz").exists()
        or (ROOT / "dblp.xml.gz").stat().st_size != expected
    ):
        run("harvest.py", "download")
        if (ROOT / "dblp.xml.gz").stat().st_size != expected:
            raise RuntimeError("Truncated DBLP archive")
    with request.urlopen("https://sparql.dblp.org/sparql?cmd=stats", timeout=20) as r:
        source = json.load(r)["name-index"]
    m = re.search(r"publication data.*?version ([\d-]+)", source)
    if not m:
        raise RuntimeError("DBLP graph version unavailable")
    (ROOT / "version.json").write_text(
        json.dumps(dict(version=m[1], dumpLastModified=last, graph=source))
    )
    run("linked.py", "--from", str(beg))
    # The graph lookup feeds the DBLP scan. Publisher archives and person records can be read independently.
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futures = [
            pool.submit(run, "dtco.py", "--from", str(beg), "--through", str(end)),
            pool.submit(run, "external.py", "--from", str(beg), "--through", str(end)),
            pool.submit(run, "isscc.py", "--from", str(beg), "--to", str(end.year)),
            pool.submit(
                run, "harvest.py", "stage", "--from", str(beg), "--to", str(end.year)
            ),
            pool.submit(run, "harvest.py", "people"),
            pool.submit(run, "proceedings.py", "--from", str(beg)),
        ]
        for f in futures:
            f.result()
    # MLSys uses the official proceedings for publication and the DBLP people
    # table from this refresh to reconcile authors on the same paper.
    run("mlsys.py", "--from", str(beg), "--through", str(end))
    run("assemble.py", "--from", str(beg), "--through", str(end))
    manifest.write_text(json.dumps(dict(etag=etag, lastModified=last, bytes=expected)))


if __name__ == "__main__":
    main()
