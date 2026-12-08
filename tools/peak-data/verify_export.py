"""Check the public dataset independently of the ingestion cache."""
import gzip
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from mlsys_focus import verified_topics


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def verify(data):
    manifest = load(data/'manifest.json')
    files = manifest['files']
    root = data.parent
    check([f['year'] for f in files] == list(range(manifest['firstYear'], manifest['lastYear']+1)), 'Missing year')
    counts, keys, dois = Counter(), set(), set()
    mlsys_pages = {}
    for shard in files:
        path = root/shard['path']
        check(path.stat().st_size == shard['bytes'] and hashlib.sha256(path.read_bytes()).hexdigest() == shard['sha256'], path)
        last_key = None
        count = 0
        with gzip.open(path,'rt',encoding='utf8') as stream:
            for line in stream:
                work = json.loads(line)
                key = work['key']
                check(last_key is None or last_key < key, f'Unsorted or duplicate key {key}')
                check(key not in keys and work['year'] == shard['year'] and work['title'].strip(), key)
                check('abstract' not in work and 'rating' not in work, key)
                check(isinstance(work['authors'], list), key)
                if work['venue'] == 'conf/mlsys':
                    url = work['url']
                    check(urlsplit(url).hostname == 'proceedings.mlsys.org' and url not in mlsys_pages, f'MLSys paper URL: {key}')
                    check(work['authors'] and all(a.get('name') for a in work['authors']), f'MLSys byline: {key}')
                    if 'mlsysFocus' in work:
                        check(work['mlsysFocus']['url'] == url and verified_topics(work), f'MLSys topic evidence: {key}')
                    mlsys_pages[url] = key
                keys.add(key)
                if work.get('doi'):
                    doi = work['doi'].casefold()
                    check(doi not in dois, doi)
                    dois.add(doi)
                for v in work.get('listedVenues', [work['venue']]):
                    counts[v] += 1
                count += 1
                last_key = key
        check(count == shard['count'], path)
    report = load(root/manifest['coveragePath'])
    check(len(keys) == manifest['total'] == report['records'], 'Total mismatch')
    check(len(counts) == manifest['venuesWithRecords'], 'Venue count mismatch')
    for venue in report['venues']:
        check(counts[venue['id']] == venue['count'], f"Venue coverage mismatch {venue['id']}")
    groups = load(root/manifest['focusPath'])['fields']
    tracks = load(root/'tracks.json')
    check(set(groups) == {track['id'] for track in tracks}, 'Field set')
    for tag, info in groups.items():
        path = root/info['path']
        check(hashlib.sha256(path.read_bytes()).hexdigest()==info['sha256'], path)
        with gzip.open(path,'rt',encoding='utf8') as rows:
            work_keys = [json.loads(line)['key'] for line in rows]
        check(len(set(work_keys)) == len(work_keys) == info['count'] == manifest['fieldCounts'][tag] and set(work_keys) <= keys, path)
    info=manifest['ratingInput']
    source=root/info['path']
    check(info['bytes']==source.stat().st_size and hashlib.sha256(source.read_bytes()).hexdigest()==info['sha256'], source)
    with gzip.open(source,'rt') as stream:
        rating_data=json.load(stream)
    people={a['id'] for a in rating_data['people']}
    names_info=manifest['authorNames']
    names_path=root/names_info['path']
    names=load(names_path)['names']
    check(hashlib.sha256(names_path.read_bytes()).hexdigest()==names_info['sha256'] and len(names)==names_info['count'], 'Public names integrity')
    check(set(names)<=people and all(r['nameZh'].strip() and urlsplit(r['url']).scheme=='https' for r in names.values()), 'Public names records')
    scholar_info = manifest['scholarProfiles']
    scholar_path = root/scholar_info['path']
    scholar = load(scholar_path)
    profiles = scholar['profiles']
    ranking = scholar['ranking']
    ranked_ids = {r['id'] for r in ranking}
    check(len(ranked_ids)==len(ranking)==scholar['considered'] and set(profiles)<=ranked_ids<=people
          and [r['rank'] for r in ranking]==list(range(1,len(ranking)+1))
          and all(isinstance(r['rating'],(int,float)) for r in ranking), 'Top 100 ranking integrity')
    check(scholar['asOf']==manifest['asOf'] and scholar['scope']=='world-overall-top100'
          and 0<=len(profiles)<=scholar['considered']<=100 and set(profiles)<=people, 'Scholar scope')
    check(len(profiles)==scholar_info['count'] and hashlib.sha256(scholar_path.read_bytes()).hexdigest()==scholar_info['sha256'], 'Scholar integrity')
    check(all(urlsplit(p['scholarUrl']).hostname=='scholar.google.com' and p['checkedAt'] and p['nameOnScholar']
              for p in profiles.values()), 'Scholar evidence links')
    works=rating_data['papers']
    check(len(works)==len({p['key'] for p in works})==info['count'], 'Rating input count')
    check(all(p['key'] in keys and p['tags'] and p['level'] in ('A','B','补充') and set(p['authorIds'])<=people for p in works), 'Rating input records')
    classic_info=manifest['classicEvidence']
    historic_path=root/classic_info['path']
    historic=load(historic_path)
    check(hashlib.sha256(historic_path.read_bytes()).hexdigest()==classic_info['sha256']
          and len(historic['papers'])==classic_info['count'], 'Historical citation integrity')
    check(historic['throughYear']==manifest['lastYear']-3 and historic['asOf']==manifest['asOf'], 'Scoring years')
    check({w['key']:w['classic'] for w in works if 'classic' in w}==historic['papers'], 'Embedded citation evidence')
    check(all(r['year']<=historic['throughYear'] and r['citations']>=20 and r['cohorts']
              for r in historic['papers'].values()), 'Historical eligibility')
    teams_info=manifest['researchGroups']
    teams_path=root/teams_info['path']
    teams=load(teams_path)
    check(hashlib.sha256(teams_path.read_bytes()).hexdigest()==teams_info['sha256'] and
          set(teams['members'])=={a['id'] for a in rating_data['people'] if a.get('researchGroup')}, 'Team evidence')
    check(all(len(g['evidence'])>=2 and all(manifest['lastYear']-2<=p['year']<=manifest['lastYear']
              for p in g['evidence']) for g in teams['groups'].values()), 'Team publications')
    check(all(r['recentWorks']+r['historicalHighCitedCount']==r['works'] and r.get('institutionBonus',0)>=0
              for r in ranking if 'recentWorks' in r and 'historicalHighCitedCount' in r), 'Rank breakdown')
    dtco = load(root/manifest['dtcoPath'])
    check(len(dtco['papers']) == dtco['total'] == manifest['dtcoCount'] == sum(dtco['byYear'].values()), 'DTCO counts')
    check(all(r['key'] in keys and r['basis'] in ('title','abstract') and urlsplit(r['evidenceUrl']).scheme in ('http','https') for r in dtco['papers']), 'DTCO evidence')
    evidence = load(root/manifest['recognitionPath'])
    check(Counter(r['label'] for r in evidence) == manifest['recognitionCounts'], 'Recognition count mismatch')
    mlsys_awards = [r for r in evidence if r['venue'] == 'MLSys' and manifest['firstYear'] <= r['year'] <= manifest['lastYear']]
    if mlsys_pages:
        registered = load(Path(__file__).with_name('mlsys-awards.json'))
        expected = {(int(year), paper['paperUrl'], paper['label']) for year, edition in registered.items()
                    if manifest['firstYear'] <= int(year) <= manifest['lastYear'] for paper in edition.get('papers', [])}
        actual = [(r['year'], r['paperUrl'], r['label']) for r in mlsys_awards]
        check(expected <= set(actual) and len(actual) == len(set(actual)), 'Missing or duplicate registered MLSys honor')
    for award in mlsys_awards:
        check(award['inCorpus'] and mlsys_pages.get(award['paperUrl']) == award['corpusKey'],
              f"MLSys award must link to the exact proceedings paper: {award['title']}")
    curated = load(root/manifest['curatedPath'])
    check(len(curated) == manifest['curatedCount'], 'Curated count mismatch')
    for item in evidence + curated:
        check(urlsplit(item['url']).scheme == 'https', item['title'])
        check(item['inCorpus'] == (item.get('corpusKey') in keys), item['title'])
    with gzip.open(root/manifest['affiliationsPath'],'rt') as stream:
        count = sum(1 for line in stream if json.loads(line)['url'].startswith('https://'))
    check(count == manifest['affiliationCount'], 'Affiliation count mismatch')
    print(f"{len(keys):,} works, {len(files)} years, {len(counts)} observed venues, {len(evidence)} recognition records, {len(curated)} curated papers, {count:,} affiliations verified.")


if __name__ == '__main__':
    verify(Path(sys.argv[1]) if len(sys.argv) > 1 else Path('data'))
