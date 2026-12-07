"""Cache dblp's explicitly primary, non-former author affiliations."""
import argparse
import csv
import datetime as dt
import io
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.parse
import urllib.request

ENDPOINT = 'https://sparql.dblp.org/sparql'
QUERY = """
PREFIX d: <https://dblp.org/rdf/schema#>
SELECT DISTINCT ?person ?raw ?inst ?org ?country WHERE {
  ?a a d:PrimaryAffiliation ; d:affiliationCreator ?person .
  FILTER NOT EXISTS { ?a a d:FormerAffiliation }
  OPTIONAL { ?a d:affiliationInstitutionRawString ?raw }
  OPTIONAL {
    ?a d:affiliationInstitution ?inst . ?inst d:primaryInstitutionName ?org .
    OPTIONAL { ?inst d:hasLocation/d:countryName ?country }
  }
} ORDER BY ?person ?raw ?inst ?country
"""
REGIONS = {'china': 'CN', "people's republic of china": 'CN', 'p.r. china': 'CN',
           'hong kong': 'HK', 'macao': 'MO', 'macau': 'MO', 'taiwan': 'TW'}
DOMESTIC = set(REGIONS.values())


def region(text):
    lower = text.strip(' .,').casefold()
    for name in ('hong kong', 'macao', 'macau', 'taiwan'):
        if re.search(r'(?<![\w-])' + name + r'(?:,?\s+(?:s\.?a\.?r\.?|china))*$', lower):
            return REGIONS[name]
    # Only accept an explicit geographical suffix, not an institution's name.
    return REGIONS.get(lower.rsplit(',', 1)[-1].strip(), '')


def request_csv(query):
    url = ENDPOINT + '?' + urllib.parse.urlencode({'query': query})
    req = urllib.request.Request(url, headers={'Accept': 'text/csv', 'User-Agent': 'Academic-Peak-Rankings/1.0'})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=100) as response:
                if response.status != 200 or 'csv' not in response.headers.get('Content-Type', ''):
                    raise RuntimeError('dblp 未返回预期的 CSV')
                reader = csv.DictReader(io.StringIO(response.read().decode('utf-8')))
                if reader.fieldnames != ['person', 'raw', 'inst', 'org', 'country']:
                    raise ValueError('dblp 机构列发生变化')
                return list(reader)
        except (OSError, ValueError, RuntimeError):
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))


def atomic_json(path, obj):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False, encoding='utf-8') as handle:
        tmp = Path(handle.name)
        try:
            json.dump(obj, handle, ensure_ascii=False, separators=(',', ':'))
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    os.replace(tmp, path)


def refresh(folder):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / 'affiliations.json'
    result = {}
    prefix = 'https://dblp.org/pid/'
    offset, batch = 0, 20000
    while True:
        rows = request_csv(f'{QUERY} LIMIT {batch} OFFSET {offset}')
        for row in rows:
            person, raw = row['person'], row['raw']
            if not person.startswith(prefix) or not (row['org'] or raw):
                continue
            country = region(raw) if raw else ''
            loc = row['country']
            # An explicitly stated foreign location has precedence over a global
            # organization's headquarters, e.g. a US branch of a Chinese company.
            suffix = raw.rsplit(',', 1)[-1].strip().casefold() if ',' in raw else ''
            if not country and (not suffix or not loc or suffix == loc.casefold()):
                country = region(loc) or loc
            key = 'dblp:' + person[len(prefix):]
            record = {'aff': raw or row['org'], 'country': country, 'url': person}
            existing = result.get(key)
            if existing is None or (country in DOMESTIC and existing['country'] not in DOMESTIC):
                result[key] = record
        offset += len(rows)
        print(f'已读取 {offset:,} 条现任主机构记录', flush=True)
        if len(rows) == 0:
            break
    if len(result) < 1000 or not any(r['country'] in DOMESTIC for r in result.values()):
        raise ValueError('机构来源不完整，沿用既有缓存')
    atomic_json(target, result)
    atomic_json(folder / 'affiliations-meta.json', {
        'source': ENDPOINT, 'retrievedAt': dt.datetime.now(dt.timezone.utc).isoformat(),
        'people': len(result), 'inScope': sum(r['country'] in DOMESTIC for r in result.values())})
    return len(result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    print(refresh(parser.parse_args().folder))
