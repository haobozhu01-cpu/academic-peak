"""Read primary proceedings titles for long/short paper and companion distinctions."""

import argparse
import json
from harvest import ROOT, records, load_catalog, KEY, YEAR, field


def fetch(beg=2017):
    sources = {
        r["stream"]
        for r in load_catalog()
        if r.get("stream") and r["kind"] == "conference"
    }
    sources.update(
        (
            "conf/pkdd",
            "conf/esop",
            "conf/fossacs",
            "conf/fase",
            "conf/tacas",
            "conf/post",
        )
    )
    out = {}
    for record in records(ROOT / "dblp.xml.gz"):
        if not record.startswith(b"<proceedings "):
            continue
        key = KEY.search(record, 0, 300)
        y = YEAR.search(record)
        if not key or not y or int(y[1]) < beg - 1:
            continue
        key = key[1].decode("ascii")
        if key.rsplit("/", 1)[0] in sources:
            out[key] = field(record, "title")
    tmp = ROOT / "proceedings.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False))
    tmp.replace(ROOT / "proceedings.json")
    print("Proceedings titles", len(out), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--from", dest="beg", type=int, default=2017)
    fetch(p.parse_args().beg)
