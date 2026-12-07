"""Retrieve explicit DBLP conference stream links for proceedings published in journals."""

import argparse
import csv
import gzip
import io
import json
from urllib import request, parse

from paths import ROOT


def fetch(beg=2017):
    venues = json.loads((ROOT / "catalog.json").read_text())["venues"]
    streams = " ".join(
        f'<https://dblp.org/streams/{v["stream"]}>'
        for v in venues
        if v["kind"] == "conference" and v["stream"]
    )
    query = """PREFIX d: <https://dblp.org/rdf/schema#> PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
    SELECT DISTINCT ?p ?s WHERE { VALUES ?s { %s } ?p a d:Article; d:publishedInStream ?s; d:yearOfPublication ?year .
    FILTER(?year >= "%s"^^xsd:gYear) }""" % (
        streams,
        beg,
    )
    url = "https://sparql.dblp.org/sparql"
    with request.urlopen(
        request.Request(
            url,
            data=parse.urlencode({"query": query}).encode(),
            headers={"Accept": "text/csv", "Accept-Encoding": "gzip"},
        ),
        timeout=150,
    ) as r:
        b = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            b = gzip.decompress(b)
    rows = list(csv.DictReader(io.StringIO(b.decode())))
    if not rows or "p" not in rows[0]:
        raise ValueError("SPARQL did not provide article links")
    tmp = ROOT / "linked.tsv.tmp"
    with tmp.open("w") as f:
        for row in rows:
            f.write(
                row["p"].removeprefix("https://dblp.org/rec/")
                + "\t"
                + row["s"].removeprefix("https://dblp.org/streams/")
                + "\n"
            )
    tmp.replace(ROOT / "linked.tsv")
    print(len(rows), "publication-conference links", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--from", dest="beg", type=int, default=2017)
    fetch(p.parse_args().beg)
