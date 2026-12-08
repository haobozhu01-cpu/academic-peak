import json
from pathlib import Path
import tempfile
import unittest

from recognition import link_local, mlsys_awards


class MLSysAwardsTest(unittest.TestCase):
    def test_papers_keep_their_edition_and_exact_award(self):
        rows, summaries = mlsys_awards()
        verified_through_2026 = [r for r in rows if r['year'] <= 2026]
        self.assertEqual(len(verified_through_2026), len({r['paperUrl'] for r in verified_through_2026}))
        editions = {s['year']: s for s in summaries}
        self.assertEqual({y: s['labelRows'] for y, s in editions.items() if y <= 2026},
                         {2018:0,2019:0,2020:0,2021:5,2022:5,2023:3,2024:1,2025:7,2026:4})
        self.assertEqual(editions[2018]['coverageType'], 'unverified-awards')
        self.assertEqual(editions[2025]['includedLabels'],
                         {'Outstanding Paper Award': 2, 'Outstanding Paper Honorable Mention': 5})
        self.assertEqual(editions[2026]['includedLabels'],
                         {'Best Research Paper Award': 3, 'Best Industry Paper Award': 1})
        best = next(r for r in rows if r['title'].startswith('AWQ:'))
        self.assertEqual((best['year'],best['label']), (2024,'Best Paper Award'))
        for row in rows:
            self.assertTrue(row['paperUrl'].startswith('https://proceedings.mlsys.org/'))
            self.assertTrue(row['url'].startswith('https://mlsys.org/'))
        self.assertEqual(len({r['url'] for r in rows if r['year']==2026}), 4)

    def test_newly_registered_year_and_track_are_exported(self):
        paper = {'title':'Sample', 'label':'Example Award', 'track':'New Track',
                 'paperUrl':'https://proceedings.mlsys.org/example',
                 'url':'https://mlsys.org/example/certificate'}
        entry = {'awardsUrl':'https://mlsys.org/example/awards', 'papers':[paper]}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'editions.json'
            path.write_text(json.dumps({'2042':entry, '2040':{}}))
            rows, editions = mlsys_awards(path)
        self.assertEqual([s['year'] for s in editions], [2040, 2042])
        self.assertEqual(editions[0]['coverageType'], 'unverified-awards')
        self.assertEqual((rows[0]['track'], rows[0]['url']), ('New Track', paper['url']))
        self.assertEqual(editions[1]['awardsUrl'], entry['awardsUrl'])

    def test_a_title_match_requires_its_venue_year_and_unique_key(self):
        rows, _ = mlsys_awards()
        award = next(r for r in rows if r['title'].startswith('ExecuTorch'))
        work = {'title':award['title'].replace(' - ',': ')+'.', 'year':2026, 'venue':'conf/mlsys', 'key':'a'}
        wrong_year = {**work,'year':2024,'key':'b'}
        wrong_venue = {**work,'venue':'journals/corr','key':'c'}
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'works.jsonl'
            for fixtures, expected in [([wrong_year,wrong_venue],None), ([wrong_venue,wrong_year,work],'a'),
                                       ([work,{**work,'key':'duplicate'}],None)]:
                record=dict(award)
                path.write_text(''.join(json.dumps(w)+'\n' for w in fixtures))
                link_local([record],path)
                self.assertEqual(record.get('key'),expected)


if __name__ == '__main__':
    unittest.main()
