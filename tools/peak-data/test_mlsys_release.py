import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import mlsys


class MLSysReleaseCoverage(unittest.TestCase):
    def test_previous_volume_is_required_at_its_previous_size_and_cutoff(self):
        with TemporaryDirectory() as temp:
            cache = Path(temp)
            path = cache / 'coverage.json'
            path.write_text(json.dumps({'through':'2027-05-01','venues':[{
                'id':'conf/mlsys','byYear':{'2025':61, '2026':135, '2027':2}}]}))
            end = date(2027, 5, 9)
            counts = mlsys.previous_counts(path, 2027, end)
            self.assertEqual(counts, {2027:2})
            self.assertEqual(mlsys.previous_counts(path, 2026, date(2027, 4, 9)), {2026:135})
            self.assertEqual(mlsys.previous_counts(path, 2025, date(2026, 6, 1)), {2025:61})

            with patch.object(mlsys, 'get', return_value=b'no volume'):
                with self.assertRaisesRegex(ValueError, 'Missing'):
                    mlsys.publisher_papers(2027, end, cache, counts)

            page = mlsys.Page()
            page.links = [('conference', '/paper_files/paper/2027/hash/' + '0'*32 + '-Abstract-Conference.html')]
            with patch.object(mlsys, 'get', return_value=b'<a href="/paper_files/paper/2027">'), patch.object(mlsys, 'page', return_value=page):
                with self.assertRaisesRegex(ValueError, 'Incomplete'):
                    mlsys.publisher_papers(2027, end, cache, counts)
                page.links.append(('conference', page.links[0][1].replace('0'*32, '1'*32)))
                with patch.object(mlsys, 'paper_metadata', side_effect=[{'published':'2027-05-01'}, {'published':'2027-06-01'}]):
                    with self.assertRaisesRegex(ValueError, 'previous release had 2'):
                        mlsys.publisher_papers(2027, end, cache, counts)
                with patch.object(mlsys, 'paper_metadata', return_value={'published':'2027-05-01'}):
                    self.assertEqual(len(mlsys.publisher_papers(2027, end, cache, counts)), 2)
