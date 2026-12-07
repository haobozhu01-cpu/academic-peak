"""Export verified bibliography and evidence as a static, machine-readable data release."""
import argparse
from collections import Counter
import contextlib
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

from paths import ROOT

HERE = Path(__file__).resolve().parent
FIELDS = ('key', 'doi', 'year', 'title', 'venue', 'authors', 'type', 'url',
          'listedVenues', 'section', 'sectionUrl', 'publishedDate', 'evidence',
          'researchSource', 'abstractSource', 'abstractDoi', 'identitySource', 'originalResearch')
AUTHOR_FIELDS = ('name', 'id', 'orcid')
AXES = {'axis-1': '数字 RTL 与实现', 'axis-2': '计算机体系结构', 'axis-4': '模拟与高速互连',
        'axis-5': 'AI 算法与系统', 'axis-6': '线性代数与矩阵',
        'axis-7': '概率统计与优化', 'axis-8': '分析与信号'}


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def write(path, rows):
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def compact(row):
    return json.dumps(row, ensure_ascii=False, separators=(',', ':'))


@contextlib.contextmanager
def packed(path):
    with path.open('wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw,
                                                compresslevel=5, mtime=0) as stream:
        yield stream


def build(source, stage, previous):
    coverage = read(source/'coverage.json')
    sources = read(source/'catalog.json')
    first, last = coverage['years']
    venues = {r['id'] for r in sources['venues']}
    affiliations = read(source/'affiliations.json')
    used_affiliations = set()
    total, author_counts = 0, Counter()
    if previous and previous['asOf'] > coverage['through']:
        raise ValueError('Refusing to replace a newer release')
    db = sqlite3.connect(stage/'sort.sqlite')
    db.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; '
                     'CREATE TABLE works(year INTEGER, k TEXT PRIMARY KEY, doi TEXT, row TEXT);'
                     'CREATE UNIQUE INDEX doi ON works(doi) WHERE doi IS NOT NULL;')
    with gzip.open(source/'works.jsonl.gz', 'rt', encoding='utf8') as raw:
        for line in raw:
            record = json.loads(line)
            row = {k:record[k] for k in FIELDS if k in record}
            if (not first <= row['year'] <= last or row['venue'] not in venues
                    or not row['key'] or not row['title'] or not row['url']):
                raise ValueError(f"Invalid source record {row.get('key')}")
            row['authors'] = [{k:a[k] for k in AUTHOR_FIELDS if a.get(k)} for a in row['authors']]
            for author in row['authors']:
                ident = author.get('id')
                author_counts['known' if ident else 'unknown'] += 1
                if ident in affiliations:
                    used_affiliations.add(ident)
            doi = (row.get('doi') or '').strip().lower() or None
            db.execute('INSERT INTO works VALUES (?,?,?,?)', (row['year'],row['key'],doi,compact(row)))
            total += 1
    if total != coverage['records'] or total == 0:
        raise ValueError('Input volume does not agree with coverage')
    db.execute('CREATE INDEX yearly ON works(year,k)')
    papers_dir = stage/'papers'
    papers_dir.mkdir()
    files = []
    for year in range(first, last+1):
        f = papers_dir / f'{year}.jsonl.gz'
        count = 0
        with packed(f) as out:
            for (line,) in db.execute('SELECT row FROM works WHERE year=? ORDER BY k', (year,)):
                out.write(line.encode('utf8') + b'\n')
                count += 1
        if not count or f.stat().st_size >= 95 * 1024**2:
            raise ValueError(f'Year requires attention before publishing: {year}')
        files.append({'year':year,'count':count,'path':f'data/papers/{f.name}',
                      'bytes':f.stat().st_size, 'sha256':hashlib.sha256(f.read_bytes()).hexdigest()})

    def matched(item):
        found = db.execute('SELECT k FROM works WHERE k=? OR doi=?',
                           (item.get('key'), (item.get('doi') or '').lower())).fetchall()
        if len(found) > 1:
            raise ValueError(f"Conflicting identifiers: {item['title']}")
        return {**item, **({'corpusKey':found[0][0]} if found else {}), 'inCorpus':bool(found)}

    curated = [matched(r) for f in sorted(HERE.glob('curated-*.json')) for r in read(f)]
    if len({r.get('corpusKey') or r.get('doi') or r.get('key') for r in curated}) != len(curated):
        raise ValueError('Duplicate curated entry')
    recognition = read(source/'recognition.json')
    evidence = [matched(r) for r in recognition['records']]
    db.close()
    (stage/'sort.sqlite').unlink()
    write(stage/'curated.json', curated)
    write(stage/'recognition.json', evidence)
    write(stage/'recognition-coverage.json', {k:v for k,v in recognition.items() if k!='records'})
    write(stage/'sources.json', sources)
    write(stage/'coverage.json', coverage)
    with packed(stage/'affiliations.jsonl.gz') as out:
        for uid in sorted(used_affiliations):
            out.write((compact({'id':uid, **affiliations[uid]})+'\n').encode('utf8'))
    manifest = {'schemaVersion':1,'asOf':coverage['through'],'total':total,
                'firstYear':first,'lastYear':last,'files':files,
                'sourcesPath':'data/sources.json','coveragePath':'data/coverage.json',
                'curatedPath':'data/curated.json','curatedCount':len(curated),'curatedAxes':AXES,
                'recognitionPath':'data/recognition.json','recognitionCoveragePath':'data/recognition-coverage.json',
                'recognitionCounts':dict(sorted(Counter(r['label'] for r in evidence).items())),
                'affiliationsPath':'data/affiliations.jsonl.gz','affiliationCount':len(used_affiliations),
                'authorSignaturesWithID':author_counts['known'],'authorSignaturesWithoutID':author_counts['unknown'],
                'venuesWithRecords':sum(int(v['count']>0) for v in coverage['venues']),
                'venuesInCatalog':len(venues)}
    write(stage/'manifest.json', manifest)
    return manifest


def export(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    previous = read(target/'manifest.json') if (target/'manifest.json').is_file() else None
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp)
        result = build(source, stage, previous)
        # CI publishes only after this command and all integrity checks succeed.
        target.mkdir(exist_ok=True)
        (target/'papers').mkdir(exist_ok=True)
        for f in sorted(stage.rglob('*')):
            if f.is_file() and f.name != 'manifest.json':
                f.replace(target/f.relative_to(stage))
        (stage/'manifest.json').replace(target/'manifest.json')
        for f in (target/'papers').glob('*.jsonl.gz'):
            if f.name not in {Path(info['path']).name for info in result['files']}:
                f.unlink()
    print(f"{result['asOf']}: {result['total']:,} works in {len(result['files'])} shards")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--out', type=Path, default=HERE.parents[1]/'data')
    args = parser.parse_args()
    export(args.source, args.out)
