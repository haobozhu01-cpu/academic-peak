"""Extract the CCF seventh-edition A/B rows from the official PDF as table cells."""

import hashlib
import json
import re
import urllib.request

import fitz

from paths import ROOT

OFFICIAL = "https://www.ccf.org.cn/Academic_Evaluation/By_category/"
PDF = "https://kyc.lsu.edu.cn/_upload/article/files/20/77/2cbaa3754eb9aff9ed74cafed8ff/23a8de02-594c-445f-b084-69b0193c05b3.pdf"
AREAS = [
    "计算机体系结构/并行与分布计算/存储系统",
    "计算机网络",
    "网络与信息安全",
    "软件工程/系统软件/程序设计语言",
    "数据库/数据挖掘/内容检索",
    "计算机科学理论",
    "计算机图形学与多媒体",
    "人工智能",
    "人机交互与普适计算",
    "交叉/综合/新兴",
]
START = [2, 10, 17, 24, 32, 38, 44, 51, 61, 67]


def read_catalog():
    ROOT.mkdir(parents=True, exist_ok=True)
    pdf = ROOT / "ccf7.pdf"
    if not pdf.is_file():
        urllib.request.urlretrieve(PDF, pdf)
    rows = []
    for page_index, page in enumerate(fitz.open(pdf), 1):
        if page_index == 1:
            continue
        body = page.get_text()
        if "推荐国际学术期刊" in body:
            kind = "journal"
        if "推荐国际学术会议" in body:
            kind = "conference"
        m = re.search(r"[一二三]、\s*([ABC])\s*类", body)
        if m:
            level = m.group(1)
        if level == "C":
            continue
        lines = [
            line
            for drawing in page.get_drawings()
            for line in drawing["items"]
            if line[0] == "l"
        ]
        xx = sorted(
            {
                round(a.x, 1)
                for _, a, b in lines
                if abs(a.x - b.x) < 0.01 and abs(a.y - b.y) > 10
            }
        )
        yy = sorted(
            {
                round(a.y, 1)
                for _, a, b in lines
                if abs(a.y - b.y) < 0.01 and abs(a.x - b.x) > 500
            }
        )
        if len(xx) != 6 or len(yy) < 2:
            raise RuntimeError((page_index, xx, yy))
        words = page.get_text("words")
        for top, bottom in zip(yy, yy[1:]):
            cells = []
            for left, right in zip(xx, xx[1:]):
                cell = [
                    w
                    for w in words
                    if left <= (w[0] + w[2]) / 2 < right
                    and top <= (w[1] + w[3]) / 2 < bottom
                ]
                cells.append(" ".join(w[4] for w in cell).strip())
            n, short, full, pub, link = cells
            if not n.isdigit():
                if "序" not in n:
                    raise RuntimeError((page_index, cells))
                continue
            link = "".join(link.split())
            stream = re.search(r"/db/((?:conf|journals)/[-\w]+)", link)
            area = AREAS[sum(start <= page_index for start in START) - 1]
            row = dict(
                name=short or full,
                fullName=full,
                level=level,
                kind=kind,
                area=area,
                catalogPage=page_index,
                catalogRow=int(n),
                url=link,
                stream=stream.group(1) if stream else None,
            )
            rows.append(row)
    return rows


# Some final PDF links point to a publisher, predecessor, or a shared series.
# Distinct venue identities must survive even where DBLP stores two events together.
OVERRIDES = {"BCRA": "journals/bcra", "PR": "journals/pr"}


def main():
    rows = read_catalog()
    listed = len(rows)
    if listed != 340:
        raise ValueError("Unexpected CCF seventh-edition A/B listing count")
    expected_sha = "271b630b576bf8a4f802e767f5694caded93680e22b3a19bef7902591c45c1d3"
    if hashlib.sha256((ROOT / "ccf7.pdf").read_bytes()).hexdigest() != expected_sha:
        raise ValueError(
            "Official PDF edition changed; review it before updating the source catalog"
        )
    unique = {}
    for r in rows:
        r["name"] = (
            r["name"]
            .replace("SIG- METRICS", "SIGMETRICS")
            .replace("INTER- SPEECH", "INTERSPEECH")
            .replace("CODES+ ISSS", "CODES+ISSS")
        )
        r["stream"] = OVERRIDES.get(r["name"], r["stream"])
        r["id"] = r["stream"] or (
            "catalog/" + re.sub(r"[^a-z0-9]+", "-", r["name"].lower()).strip("-")
        )
        key = r["id"]
        if key in unique:
            if (
                unique[key]["fullName"] != r["fullName"]
                or unique[key]["level"] != r["level"]
            ):
                raise ValueError((key, r))
            unique[key]["areas"].append(r["area"])
            unique[key]["catalogRows"].append([r["catalogPage"], r["catalogRow"]])
        else:
            r["areas"] = [r["area"]]
            r["catalogRows"] = [[r["catalogPage"], r["catalogRow"]]]
            unique[key] = r
    rows = list(unique.values())
    seen = set(unique)
    for ident, short, full, kind, url in [
        (
            "conf/isscc",
            "ISSCC",
            "IEEE International Solid-State Circuits Conference",
            "conference",
            "https://www.isscc.org/",
        ),
        (
            "journals/jssc",
            "JSSC",
            "IEEE Journal of Solid-State Circuits",
            "journal",
            "https://sscs.ieee.org/publications/ieee-journal-of-solid-state-circuits-jssc/",
        ),
        (
            "openalex/S4210239724",
            "Nature Electronics",
            "Nature Electronics",
            "journal",
            "https://www.nature.com/natelectron/",
        ),
    ]:
        if ident not in seen:
            rows.append(
                dict(
                    id=ident,
                    name=short,
                    fullName=full,
                    kind=kind,
                    area="电子与芯片",
                    level="补充",
                    stream=None if ident.startswith("openalex") else ident,
                    url=url,
                )
            )
    for ident, short, full, url in [
        (
            "special/iedm-dtco",
            "IEDM · DTCO",
            "IEEE International Electron Devices Meeting",
            "https://ieee-iedm.org/",
        ),
        (
            "special/vlsi-dtco",
            "VLSI Symposium · DTCO",
            "IEEE Symposium on VLSI Technology and Circuits",
            "https://www.vlsisymposium.org/",
        ),
    ]:
        rows.append(
            dict(
                id=ident,
                name=short,
                fullName=full,
                kind="conference",
                area="设计与工艺协同优化",
                level="补充",
                dtcoOnly=True,
                stream=None,
                url=url,
            )
        )
    rows.append(dict(
        id="conf/mlsys", name="MLSys", fullName="Conference on Machine Learning and Systems",
        kind="conference", area="机器学习系统", level="补充", stream=None,
        dblpStream="conf/mlsys", url="https://proceedings.mlsys.org/",
    ))
    doc = dict(
        edition="CCF 第七版（2026年3月正式版）",
        listingCount=listed,
        url=OFFICIAL,
        pdf=PDF,
        sha256=hashlib.sha256((ROOT / "ccf7.pdf").read_bytes()).hexdigest(),
        venues=rows,
    )
    tmp = ROOT / "catalog.tmp"
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2))
    tmp.replace(ROOT / "catalog.json")
    print(len(rows), "rows;", len(set(x["area"] for x in rows)), "areas")
    for r in rows:
        if not r["stream"] or r["id"] != r["stream"]:
            print(r["id"], r["name"], r["url"])


if __name__ == "__main__":
    main()
