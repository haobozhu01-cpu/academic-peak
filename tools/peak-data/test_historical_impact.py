import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from historical_impact import build_report, publish


AS_OF = "2026-12-08"


def work(i, tags=("analog",), year=2023):
    return {"key":f"conf/test/P{i}", "year":year, "doi":f"10.1000/{i}", "tags":list(tags)}


def observations(rows, values):
    matched = {w["doi"]:n for w,n in zip(rows, values) if w.get("doi") and n is not None}
    return {"source":"Crossref", "field":"is-referenced-by-count", "asOf":AS_OF, "throughYear":2023,
            "coverage":{}, "counts":matched, "retrievedAt":{doi:AS_OF for doi in matched}}


def release(rows, values):
    return build_report({"papers":rows,"asOf":AS_OF},{"asOf":AS_OF,"firstYear":2022,"lastYear":2026},
                        observations(rows,values))


def group(report, axis, year=2023):
    return next(g for g in report["groups"] if g["year"] == year and g["axis"] == axis)


class HistoricalImpactTests(unittest.TestCase):
    def test_small_groups_missing_doi_zero_counts_and_exact_coverage(self):
        rows = [work(i) for i in range(20)]
        del rows[-1]["doi"]
        report = release(rows, [20] + [0]*17 + [None, None])
        g = group(report,"analog")
        self.assertEqual((g["size"],g["matched"],g["eligible"],g["rankLimit"],g["cutoff"]), (20,18,True,1,20))
        self.assertEqual(set(report["papers"]),{rows[0]["key"]})
        self.assertEqual(report["coverage"]["noDoi"],1)
        self.assertFalse(group(release(rows,[20]+[0]*16+[None]*3),"analog")["eligible"])
        self.assertFalse(group(release(rows[:-1],[20]*19),"analog")["eligible"])

    def test_ties_at_boundary_floor_and_absolute_citation_minimum(self):
        rows = [work(i) for i in range(40)]
        r = release(rows,[60,24,24,20]+[0]*36)
        self.assertEqual([r["papers"][work(i)["key"]]["cohorts"]["analog"]["rank"] for i in (0,1,2)], [1,2,2])
        self.assertEqual(len(r["papers"]),3)
        g = group(release(rows[:39],[40,39]+[0]*37),"analog")
        self.assertEqual((g["rankLimit"],g["percentileCutoff"],g["qualified"]),(1,40,1))
        r = release(rows[:20],[19]*20)
        self.assertEqual((group(r,"analog")["percentileCutoff"], group(r,"analog")["cutoff"],len(r["papers"])),(19,20,0))

    def test_percentile_uses_matched_population_and_normalized_doi(self):
        rows=[work(i) for i in range(40)]
        src=observations(rows, [39,30]+[0]*34+[None]*4)
        rows[0]["doi"]="https://doi.org/10.1000/0"
        result=build_report({"papers":rows,"asOf":AS_OF},{"asOf":AS_OF,"firstYear":2023,"lastYear":2026},src)
        g=group(result,"analog")
        self.assertEqual((g["eligible"],g["matched"],g["rankLimit"],g["qualified"]),(True,36,1,1))
        self.assertEqual(result["papers"][rows[0]["key"]]["doi"],"10.1000/0")
        for duplicate in [dict(rows[0]),dict(rows[0], key="duplicate/doi")]:
            with self.subTest(key=duplicate["key"]), self.assertRaisesRegex(ValueError,"Duplicate"):
                release(rows+[duplicate],[30]*41)

    def test_multitrack_dtco_year_boundaries_and_recent_papers(self):
        labels = ("eda","dtco","eda.dtco","eda")
        rows = [work(i,labels) for i in range(20)]
        rows += [work(49,("eda",),2022),work(50,("analog",),2024),work(51,("analog",),2026)]
        r = release(rows,[40]+[0]*19+[40,999,999])
        self.assertEqual((len(r["papers"]),r["coverage"]["recent"],r["coverage"]["eligible"]),(1,2,21))
        entry = r["papers"][rows[0]["key"]]
        self.assertEqual(set(entry["cohorts"]),{"eda","dtco"})
        self.assertEqual((entry["citations"],entry["year"],entry["fetchedAt"]), (40,2023,AS_OF))
        self.assertEqual((group(r,"eda",2022)["size"],group(r,"analog",2022)["size"]),(1,0))
        self.assertFalse(any(g["axis"] == "eda.dtco" for g in r["groups"]))

    def test_verified_missing_doi_used_once_and_never_overrides_input(self):
        rows = [work(i) for i in range(20)]
        src = observations(rows, [42, 0] + [0]*18)
        del rows[0]["doi"]
        src["resolvedDois"] = {rows[0]["key"]:"https://doi.org/10.1000/0", rows[1]["key"]:"10.1000/0"}
        def apply(items):
            return build_report({"papers":items,"asOf":AS_OF},{"asOf":AS_OF,"firstYear":2023,"lastYear":2026},src)
        result = apply(rows)
        self.assertEqual((result["coverage"]["resolvedDoi"], result["coverage"]["noDoi"]), (1, 0))
        self.assertEqual(result["papers"][rows[0]["key"]]["doi"], "10.1000/0")
        del rows[1]["doi"]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            apply(rows)
        src["resolvedDois"].pop(rows[1]["key"])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            apply(rows + [dict(work(99,year=2024),doi="10.1000/0")])
        src["resolvedDois"][rows[0]["key"]] = "arXiv:1701.00000"
        with self.assertRaisesRegex(ValueError, "DOI"):
            apply(rows)

    def test_reject_cross_source_wrong_cutoff_and_invalid_counts(self):
        rows=[work(1)]
        a=observations(rows,[4])
        for field, value in [("source","OpenAlex"),("field","citationCount"),("throughYear",2022),
                             ("counts",{"10.1000/1":True}),("counts",{"10.1000/1":-1}),("retrievedAt",{})]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                build_report({"papers":rows,"asOf":AS_OF},{"asOf":AS_OF,"firstYear":2022,"lastYear":2026},dict(a,**{field:value}))

    def test_cli_writes_verifiable_report_and_replaces_embedded_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);data=base/"data";src=base/"source";data.mkdir();src.mkdir()
            rows=[work(i) for i in range(20)]
            rating={"asOf":AS_OF,"papers":rows,"people":[]}
            rows[1]["classic"]={"invalid":"old"}
            target=data/"rating-input.json.gz"
            target.write_bytes(gzip.compress(json.dumps(rating).encode()))
            meta={"asOf":AS_OF,"firstYear":2022,"lastYear":2026,"ratingInput":{"path":"data/rating-input.json.gz"}}
            (data/"manifest.json").write_text(json.dumps(meta))
            (src/"historical-citations.json").write_text(json.dumps(observations(rows,[30]+[0]*19)))
            report=publish(data,src)
            exported=json.loads(gzip.decompress(target.read_bytes()))["papers"]
            self.assertEqual([w["key"] for w in exported if "classic" in w],list(report["papers"]))
            meta=json.loads((data/"manifest.json").read_text())
            for name in ("classicEvidence","ratingInput"):
                f=data/Path(meta[name]["path"]).name
                self.assertEqual(meta[name]["sha256"],hashlib.sha256(f.read_bytes()).hexdigest())
                self.assertEqual(meta[name]["bytes"],f.stat().st_size)


if __name__ == "__main__":
    unittest.main()
