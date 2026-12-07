"""Export verified bibliography and evidence as a static, machine-readable data release."""
import argparse
from collections import Counter, defaultdict
import contextlib
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

from focus import classify, subtopics
from paths import ROOT
from dtco_analysis import append_if_eligible, report as dtco_report

HERE = Path(__file__).resolve().parent
FIELDS = ('key', 'doi', 'year', 'title', 'venue', 'authors', 'type', 'url',
          'listedVenues', 'section', 'sectionUrl', 'publishedDate', 'evidence',
          'researchSource', 'abstractSource', 'abstractDoi', 'identitySource', 'originalResearch')
AUTHOR_FIELDS = ('name', 'id', 'orcid')
AXES = {'analog':'模拟电路设计', 'digital':'数字集成电路设计', 'eda':'EDA',
        'ai-codesign':'AI 算法与体系结构与芯片的协同优化设计', 'robotics':'芯片与机器人'}


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def write(path, rows):
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def compact(row):
    return json.dumps(row, ensure_ascii=False, separators=(',', ':'))


def reviewed_records(pattern):
    records = {}
    for path in sorted(HERE.glob(pattern)):
        for uid, record in read(path).items():
            if uid in records and records[uid] != record:
                raise ValueError(f'Conflicting reviewed metadata for {uid} in {path}')
            if not record['url'].startswith('https://'):
                raise ValueError(f'Missing public evidence for {uid} in {path}')
            records[uid] = record
    return records


@contextlib.contextmanager
def packed(path):
    with path.open('wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw,
                                                compresslevel=5, mtime=0) as stream:
        yield stream


def write_author_names(stage, source, people, through):
    # Chinese names are optional display metadata joined on stable researcher IDs.
    # They never enter research-field, geographical or scoring decisions.
    source_names = read(source/'chinese-names.json') if (source/'chinese-names.json').exists() else {}
    reviewed = reviewed_records('name-evidence*.json')
    verified_names = {}
    for uid, record in {**source_names, **reviewed}.items():
        if uid in people and record.get('nameZh') and record.get('url','').startswith('https://'):
            verified_names[uid] = {k:record[k] for k in ('nameZh','url','source') if k in record}
    names_path = stage/'author-names.json'
    write(names_path, {'asOf':through,'count':len(verified_names),'names':verified_names})
    return {'path':'data/'+names_path.name,'count':len(verified_names),'sha256':hashlib.sha256(names_path.read_bytes()).hexdigest()}


def build(source, stage, previous):
    coverage = read(source/'coverage.json')
    sources = read(source/'catalog.json')
    first, last = coverage['years']
    venues = {r['id']:r for r in sources['venues']}
    dtco_rows = []
    focused = {axis:[] for axis in AXES}
    affiliations = {**read(source/'affiliations.json'), **reviewed_records('reviewed-affiliations-*.json')}
    aliases = {uid:entry['canonical'] for uid,entry in reviewed_records('author-aliases.json').items()}
    if set(aliases).intersection(aliases.values()):
        raise ValueError('Researcher identity aliases must point directly to a canonical ID')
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
            append_if_eligible(dtco_rows, record, venues)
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
    verified = {}
    for work in curated:
        if work['inCorpus']:
            verified[work['corpusKey']] = {axis:'逐篇核查：'+work['evidenceUrl'] for axis in work['axes']}
    focus_dir = stage/'fields'
    focus_dir.mkdir()
    field_stats = {}
    people, input_papers = {}, []
    ratings_file = stage/'rating-input.json.gz'
    recognition = read(source/'recognition.json')
    evidence = [matched(r) for r in recognition['records']]
    honors = defaultdict(list)
    for event in evidence:
        if event['inCorpus']:
            honors[event['corpusKey']].append(event['label'])
    dtco_keys = {r['key'] for r in dtco_rows}
    for (line,) in db.execute('SELECT row FROM works ORDER BY k'):
        work = json.loads(line)
        tags = {**classify(work), **verified.get(work['key'], {})}
        is_dtco = work['key'] in dtco_keys
        if tags or is_dtco:
            board_tags = sorted(set(tags) | set(subtopics(work, tags)) | ({'dtco'} if is_dtco else set()))
            ids = []
            for author in work['authors']:
                uid = author.get('id')
                uid = aliases.get(uid, uid)
                if not uid or uid in ids:
                    continue
                ids.append(uid)
                if uid not in people:
                    prefix, _, ident = uid.partition(':')
                    base_url = {'dblp':'https://dblp.org/pid/','orcid':'https://orcid.org/',
                                'openalex':'https://openalex.org/'}.get(prefix, '')
                    aff = affiliations.get(uid, {})
                    people[uid] = {'id':uid,'name':author['name'],'url':base_url+ident,
                                   'country':aff.get('country',''),'affiliation':aff.get('aff',''),
                                   'affiliationUrl':aff.get('url','')}
                    if aff.get('scholarUrl'):
                        people[uid]['scholarUrl'] = aff['scholarUrl']
            input_papers.append({**{k:work[k] for k in ('key','year','title','url','venue')},
                                 'level':venues[work['venue']]['level'],'tags':board_tags,
                                 'authorIds':ids,'authorCount':len(work['authors']),
                                 'labels':sorted(set(honors[work['key']]))})
        for axis, reason in tags.items():
            focused[axis].append({'key':work['key'],'year':work['year'],'title':work['title'],
                                  'venue':work['venue'],'url':work['url'],'reason':reason})
    with packed(ratings_file) as out:
        ranking_input = {'schemaVersion':1,'asOf':coverage['through'],'people':list(people.values()),'papers':input_papers}
        out.write(compact(ranking_input).encode('utf8'))
    input_info = {'schemaVersion':1, 'path':'data/'+ratings_file.name, 'count':len(input_papers),
                  'people':len(people), 'bytes':ratings_file.stat().st_size,
                  'sha256':hashlib.sha256(ratings_file.read_bytes()).hexdigest()}
    name_info = write_author_names(stage,source,people,coverage['through'])
    for axis, items in focused.items():
        path = focus_dir/f'{axis}.jsonl.gz'
        with packed(path) as out:
            for item in items:
                out.write((compact(item)+'\n').encode('utf8'))
        field_stats[axis] = {'name':AXES[axis],'count':len(items),
                             'byYear':dict(sorted(Counter(w['year'] for w in items).items())),
                             'path':'data/fields/'+path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    write(stage/'focus.json', {'asOf':coverage['through'],'fields':field_stats,
        'distinctCount':len({r['key'] for group in focused.values() for r in group}),
        'scope':'候选书目按题名、专门刊会及逐篇核查入选，每条附判据。允许一篇跨赛道；题名缺少关键信息时可能漏收。'})
    if len({r.get('corpusKey') or r.get('doi') or r.get('key') for r in curated}) != len(curated):
        raise ValueError('Duplicate curated entry')
    db.close()
    (stage/'sort.sqlite').unlink()
    if any(axis not in AXES for row in curated for axis in row['axes']):
        raise ValueError('Unknown curated research field')
    write(stage/'dtco.json', dtco_report(dtco_rows, coverage['through']))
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
                'authorNames':name_info,'ratingInput':input_info,'focusPath':'data/focus.json','fieldCounts':{k:v['count'] for k,v in field_stats.items()},
                'dtcoPath':'data/dtco.json','dtcoCount':len(dtco_rows),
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
        (target/'fields').mkdir(exist_ok=True)
        for f in sorted(stage.rglob('*')):
            if f.is_file() and f.name != 'manifest.json':
                f.replace(target/f.relative_to(stage))
        (stage/'manifest.json').replace(target/'manifest.json')
        for f in (target/'papers').glob('*.jsonl.gz'):
            if f.name not in {Path(info['path']).name for info in result['files']}:
                f.unlink()
    print(f"{result['asOf']}: {result['total']:,} works in {len(result['files'])} shards")


def refresh_names(source, target):
    manifest = read(target/'manifest.json')
    rating_input = target.parent/manifest['ratingInput']['path']
    with gzip.open(rating_input,'rt',encoding='utf8') as stream:
        people = {a['id'] for a in json.load(stream)['people']}
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage=Path(tmp)
        meta = write_author_names(stage,source,people,manifest['asOf'])
        manifest['authorNames'] = meta
        write(stage/'manifest.json', manifest)
        (stage/'author-names.json').replace(target/'author-names.json')
        (stage/'manifest.json').replace(target/'manifest.json')
        print(f"{meta['count']} source-verified names")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--out', type=Path, default=HERE.parents[1]/'data')
    parser.add_argument('--names-only', action='store_true', help='refresh display names against the existing immutable rating input')
    args = parser.parse_args()
    (refresh_names if args.names_only else export)(args.source, args.out)
