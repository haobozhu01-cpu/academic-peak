"""Acquire verified Chinese-language scholar names using stable scholarly identifiers.

Wikidata's Chinese translation alone and DBLP's script-only names are both
insufficient. Never infer a person's citizenship from either, or from location.
"""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path
import re
import time
import unicodedata
from urllib import error, parse, request

from harvest import KEY, plaintext, records
from paths import ROOT

ENDPOINT = "https://query.wikidata.org/sparql"
PROPERTIES = {"dblp": "P2456", "orcid": "P496", "openalex": "P10283"}
PROOFS = {
    "p27": ("P27", ("Q148", "Q865")),
    "p103": ("P103", ("Q7850", "Q9192", "Q727694", "Q9186")),
}
# These are explicit Wikidata language codes. The order selects one verified
# spelling when traditional/simplified labels for the same item are available.
LANGUAGES = (
    "zh",
    "zh-hans",
    "zh-cn",
    "zh-hant",
    "zh-tw",
    "zh-hk",
    "zh-mo",
    "zh-sg",
    "zh-my",
)
NAME = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002FA1F]+(?:[ ·・‧•][\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002FA1F]+)*"
)
UNAME = re.compile(rb'<note\b(?=[^>]*type="uname")[^>]*>(.*?)</note>', re.S)
QID = re.compile(r"Q[1-9]\d*")
METHODS = {
    "native": (0, "Wikidata 中文原名 P1559"),
    "unicode": (1, "Wikidata 中文姓名标签与同一 DBLP 作者的原文署名一致"),
    "p103": (2, "Wikidata 中文姓名标签，按同一人的母语 P103 核对"),
    "p27": (3, "Wikidata 中文姓名标签，按同一人的 P27 记录辅助核对"),
}


def stable_id(kind, value):
    if kind == "dblp":
        return (
            "dblp:" + value
            if re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", value)
            else ""
        )
    if kind == "openalex":
        return "openalex:" + value if re.fullmatch(r"A[1-9][0-9]*", value) else ""
    if kind != "orcid" or not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", value):
        return ""
    text = value.replace("-", "")
    total = 0
    for ch in text[:-1]:
        total = (total + int(ch)) * 2
    check = (12 - total % 11) % 11
    return "orcid:" + value if text[-1] == ("X" if check == 10 else str(check)) else ""


def fetch_query(cache, today, method, kind, offline):
    path = cache / f"{today}-{method}-{kind}.json.gz"
    identifier = PROPERTIES[kind]
    statement = "wdt:P1559" if method == "native" else "rdfs:label"
    head = ""
    if method in PROOFS:
        prop, ids = PROOFS[method]
        head = (
            "VALUES ?proof {"
            + " ".join("wd:" + q for q in ids)
            + "} ?q wdt:"
            + prop
            + " ?proof; "
        )
    else:
        head = "?q "
    op = ' && STRSTARTS(STR(?id),"A")' if kind == "openalex" else ""
    clause = f'{head}wdt:{identifier} ?id; {statement} ?name . FILTER(LANGMATCHES(LANG(?name),"zh"){op})'
    query = (
        "SELECT DISTINCT ?q ?id ?name ?proof WHERE { " + clause + " ?q wdt:P31 wd:Q5. }"
    )
    return cached_rows(path, query, offline)


def cached_rows(path, query, offline):
    if path.exists():
        with gzip.open(path, "rt") as f:
            return json.load(f)["results"]["bindings"]
    if offline:
        raise FileNotFoundError("Missing dated Wikidata cache: " + str(path))
    url = ENDPOINT + "?" + parse.urlencode({"query": query, "format": "json"})
    req = request.Request(
        url,
        headers={
            "User-Agent": "Academic-Peak/1.0 (https://github.com/haobozhu01-cpu/academic-peak)",
            "Accept": "application/sparql-results+json",
            "Accept-Encoding": "gzip",
        },
    )
    for attempt in range(3):
        try:
            with request.urlopen(req, timeout=90) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            parsed = json.loads(body)
            rows = parsed["results"]["bindings"]
            if not rows:
                raise ValueError("Empty Wikidata person evidence response " + str(path))
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(body, mtime=0))
            tmp.replace(path)
            return rows
        except (TimeoutError, error.URLError) as exc:
            if (
                attempt == 2
                or isinstance(exc, error.HTTPError)
                and exc.code not in (429, 500, 502, 503, 504)
            ):
                raise
            wait = (
                exc.headers.get("Retry-After", "")
                if isinstance(exc, error.HTTPError)
                else ""
            )
            if wait.isdigit() and int(wait) > 60:
                raise
            time.sleep(int(wait) if wait.isdigit() else 2 ** (attempt + 2))


def unicode_names(root, cache, offline):
    version = json.loads((root / "version.json").read_text())["version"]
    target = cache / ("unicode-" + version + ".json")
    if target.exists():
        return json.loads(target.read_text())
    # The DBLP XML was already downloaded by fetch.py; no second download.
    if not (root / "dblp.xml.gz").is_file():
        raise FileNotFoundError("Missing DBLP XML")
    names = {}
    for rec in records(root / "dblp.xml.gz"):
        if (
            not rec.startswith(b"<www ")
            or b'key="homepages/' not in rec[:350]
            or b'type="uname"' not in rec
        ):
            continue
        if (
            b'publtype="disambiguation"' in rec[:350]
            or b'publtype="group"' in rec[:350]
        ):
            continue
        key = KEY.search(rec)[1].split(b"/", 1)[1].decode()
        found = [plaintext(w) for w in UNAME.findall(rec)]
        if found:
            names[key] = found
    if not names:
        raise ValueError("No DBLP original-script fields in this XML version")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(names, ensure_ascii=False))
    tmp.replace(target)
    return names


def norm(value):
    return unicodedata.normalize("NFC", value.strip())


def contradicted_script_names(rows, script_names, cache, day, offline):
    # Japanese and Korean personal names can be identical to their Chinese
    # Wikipedia translations. Explicit non-Chinese naming evidence overrides
    # a mere spelling correlation; a genuine zh native-name statement remains valid.
    qids = sorted(
        {
            row["q"]["value"].rsplit("/", 1)[-1]
            for row in rows
            if norm(row["name"]["value"])
            in {norm(n) for n in script_names.get(row["id"]["value"], [])}
        }
    )
    rejected = set()
    for start in range(0, len(qids), 80):
        group = qids[start : start + 80]
        if not all(QID.fullmatch(q) for q in group):
            raise ValueError("Invalid Wikidata entity")
        values = " ".join("wd:" + q for q in group)
        query = (
            "SELECT ?q ?type ?value WHERE { VALUES ?q { "
            + values
            + " } OPTIONAL { VALUES ?type { wdt:P27 wdt:P103 wdt:P1559 } ?q ?type ?value . } }"
        )
        digest = hashlib.sha256(values.encode()).hexdigest()[:16]
        raw = cached_rows(
            cache / f"{day}-script-conflicts-{digest}.json.gz", query, offline
        )
        if {r["q"]["value"].rsplit("/", 1)[-1] for r in raw} != set(group):
            raise ValueError("Incomplete cross-script check")
        for item in raw:
            value = item.get("value", {})
            prop = item.get("type", {}).get("value", "").rsplit("/", 1)[-1]
            entity = value.get("value", "").rsplit("/", 1)[-1]
            language = value.get("xml:lang", "").lower().split("-")[0]
            if (
                (prop == "P1559" and language in {"ja", "ko"})
                or (prop == "P103" and entity in {"Q5287", "Q9176"})
                or (prop == "P27" and entity in {"Q17", "Q884", "Q423"})
            ):
                rejected.add(item["q"]["value"].rsplit("/", 1)[-1])
    return rejected


def select_names(packs, script_names, script_conflicts=frozenset()):
    links = defaultdict(set)
    names = defaultdict(set)
    for (method, kind), rows in packs:
        for row in rows:
            qid = row["q"]["value"].rsplit("/", 1)[-1]
            raw = row["id"]["value"]
            uid = stable_id(kind, raw)
            if not uid or not QID.fullmatch(qid):
                continue
            links[uid].add(qid)
            label = row["name"]
            language = label.get("xml:lang", "").lower()
            name = norm(label["value"])
            if language not in LANGUAGES or not NAME.fullmatch(name):
                continue
            proof = method
            if method == "zh":
                if (
                    qid in script_conflicts
                    or kind != "dblp"
                    or name not in {norm(v) for v in script_names.get(raw, [])}
                ):
                    continue
                proof = "unicode"
            elif (
                method in PROOFS
                and row.get("proof", {}).get("value", "").rsplit("/", 1)[-1]
                not in PROOFS[method][1]
            ):
                continue
            priority, description = METHODS[proof]
            names[qid].add(
                (
                    priority,
                    LANGUAGES.index(language),
                    name,
                    description + "（" + language + "）",
                )
            )
    selected = {}
    for qid, candidates in names.items():
        best = min(x[:2] for x in candidates)
        eligible = [x for x in candidates if x[:2] == best]
        if len({x[2] for x in eligible}) != 1:
            continue
        _, _, name, source = min(eligible)
        selected[qid] = {
            "nameZh": name,
            "url": "https://www.wikidata.org/wiki/" + qid,
            "source": source,
        }
    return links, selected


def resolve(links, chosen, people):
    result = {
        uid: chosen[next(iter(qids))]
        for uid, qids in links.items()
        if len(qids) == 1 and next(iter(qids)) in chosen
    }
    # An additional name can be rendered under an ORCID or DBLP PID only when
    # their link is published by DBLP itself, never by comparing people's names.
    orcids = defaultdict(set)
    lookup = {}
    for uid in result:
        if uid.startswith("orcid:"):
            orcids[uid] = set()
    with gzip.open(people, "rt") as f:
        for line in f:
            pid, raw, *_ = line.rstrip("\n").split("\t", 2)
            if not raw:
                continue
            pid = "dblp:" + pid
            ids = [stable_id("orcid", o) for o in raw.split("|")]
            for oid in ids:
                if oid and (pid in result or oid in result):
                    orcids[oid].add(pid)
                    if pid in result:
                        lookup[oid] = pid
    # A second stream pass detects DBLP PID collisions even for a nontarget PID.
    if lookup:
        with gzip.open(people, "rt") as f:
            for line in f:
                pid, raw, *_ = line.rstrip("\n").split("\t", 2)
                if raw:
                    for identifier in raw.split("|"):
                        oid = "orcid:" + identifier
                        if oid in lookup:
                            orcids[oid].add("dblp:" + pid)
    additions = defaultdict(set)
    for oid, pids in orcids.items():
        if len(pids) != 1:
            continue
        pid = next(iter(pids))
        union = links.get(oid, set()) | links.get(pid, set())
        if len(union) != 1:
            continue
        qid = next(iter(union))
        if qid not in chosen:
            continue
        if oid not in result:
            additions[oid].add((qid, pid))
        if pid not in result:
            additions[pid].add((qid, pid))
    for uid, options in additions.items():
        if len(options) != 1:
            continue
        qid, pid = next(iter(options))
        result[uid] = {
            **chosen[qid],
            "source": chosen[qid]["source"] + "；DBLP 的 PID 与 ORCID 关联 " + pid[5:],
        }
    return result


def build(root, offline, day):
    cache = root / "wikidata-names-cache"
    cache.mkdir(parents=True, exist_ok=True)
    keys = [("zh", "dblp")] + [
        (m, k) for k in PROPERTIES for m in ("native", "p27", "p103")
    ]
    script_names = unicode_names(root, cache, offline)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = pool.map(lambda pair: fetch_query(cache, day, *pair, offline), keys)
        packs = dict(zip(keys, responses))
    conflicts = contradicted_script_names(
        packs[("zh", "dblp")], script_names, cache, day, offline
    )
    links, chosen = select_names(packs.items(), script_names, conflicts)
    result = resolve(links, chosen, root / "people.tsv.gz")
    if not result:
        raise ValueError("No qualified Chinese names; preserving existing snapshot")
    path = root / "chinese-names.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    )
    tmp.replace(path)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path, nargs="?", default=ROOT)
    ap.add_argument(
        "--offline",
        action="store_true",
        help="Use already preserved Wikidata responses.",
    )
    ap.add_argument(
        "--cache-date",
        type=date.fromisoformat,
        default=date.today(),
        help="Dated input cache to reuse.",
    )
    args = ap.parse_args()
    if args.cache_date != date.today() and not args.offline:
        ap.error("Past cache dates require --offline")
    data = build(args.root, args.offline, args.cache_date.isoformat())
    print(
        f"{len(data):,} stable identifiers and {len({v['url'] for v in data.values()}):,} verified Wikidata people"
    )
