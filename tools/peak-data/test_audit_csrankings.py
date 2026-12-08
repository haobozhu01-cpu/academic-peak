"""A DBLP candidate can be absent, misattributed, or published under another venue."""
import gzip
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

audit_path = Path(__file__).resolve().parents[1] / 'audit-csrankings.py'
spec = importlib.util.spec_from_file_location('csr_audit', audit_path)
audit_tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit_tool)


class CorpusAudit(unittest.TestCase):
    def test_distinct_paper_and_identity_outcomes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'papers').mkdir()
            (root / 'faculty.csv').write_text('name,affiliation,homepage,orcid\nExample,University of Michigan,https://example.edu,orcid-A\n')
            (root / 'counts.csv').write_text('name,dept,area,year,count,adjustedcount\nExample,University of Michigan,isca,2024,3,0.5\n')
            (root / 'manifest.json').write_text(json.dumps(dict(firstYear=2024, lastYear=2024, asOf='2024-12-31',
                ratingInput={'path': 'data/rating-input.json.gz', 'sha256': 'sample'})))
            with gzip.open(root / 'people.tsv.gz', 'wt') as f:
                f.write('author-A\torcid-A\tExample\n')
            with gzip.open(root / 'rating-input.json.gz', 'wt') as f:
                json.dump({'papers': []}, f)
            published = [
                {'key':'correct', 'venue':'conf/isca', 'authors':[{'id':'dblp:author-A', 'name':'Example'}]},
                {'key':'listed', 'venue':'conf/other', 'listedVenues':['conf/other', 'conf/isca'], 'authors':[{'id':'dblp:author-A', 'name':'Example'}]},
                {'key':'conflict', 'venue':'conf/isca', 'authors':[{'id':'dblp:other', 'orcid':'orcid-A', 'name':'Example'}]},
                {'key':'unlinked', 'venue':'conf/isca', 'authors':[{'name':'Printed Alternative'}]},
                {'key':'elsewhere', 'venue':'conf/other', 'authors':[{'name':'Example'}]},
            ]
            with gzip.open(root / 'papers/2024.jsonl.gz', 'wt') as f:
                for row in published:
                    f.write(json.dumps(dict(row, year=2024, title=row['key']))+'\n')
            with gzip.open(root / 'candidates-2024-2024.gz', 'wt') as f:
                for key in [p['key'] for p in published]+['absent']:
                    f.write(json.dumps(dict(year=2024, key=key, stream='conf/isca', title=key, authors=['Example']))+'\n')
            result = audit_tool.audit(SimpleNamespace(data=root, source=root, candidates=None, start=2024, end=None,
                                                      counts=root/'counts.csv', faculty=root/'faculty.csv'))['people'][0]
            self.assertEqual(result['releasedCount'], 2)
            self.assertEqual(result['identityConflicts'], ['conflict', 'unlinked'])
            self.assertEqual(result['releasedUnderOtherVenue'], ['elsewhere'])
            self.assertEqual([p['key'] for p in result['missingFromReleasedCorpus']], ['absent'])
