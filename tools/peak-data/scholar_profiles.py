"""Refresh public Google Scholar affiliations of the current worldwide overall Top 100.

Curated faculty-page links identify a profile. For an unlinked name-search result,
require both matching name and an exact paper title before accepting the identity.
Public access can require sign-in or be rate limited. A blocked lookup preserves
the last dated, verified record and does not fail the weekly bibliography release.
"""
from argparse import ArgumentParser
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ORIGIN = 'https://scholar.google.com'
VOID = {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}


class ScholarPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.values = {'name':[], 'line':[], 'paper':[]}
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get('class') or '').split()
        field = None
        if attrs.get('id') == 'gsc_prf_in':
            field = 'name'
        elif 'gsc_prf_il' in classes and not attrs.get('id'):
            field = 'line'
        elif 'gsc_a_at' in classes:
            field = 'paper'
        if field:
            self.values[field].append([])
        if tag == 'a' and attrs.get('href'):
            url = urlsplit(urljoin(ORIGIN, attrs['href']))
            uid = parse_qs(url.query).get('user',[''])[0]
            if url.hostname == 'scholar.google.com' and url.path == '/citations' and re.fullmatch(r'[A-Za-z0-9_-]{12}', uid):
                self.links.append(uid)
        if tag not in VOID:
            self.stack.append((tag,field))

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, value):
        for _,field in reversed(self.stack):
            if field:
                self.values[field][-1].append(value)
                return

    def strings(self, key):
        return [' '.join(''.join(parts).split()) for parts in self.values[key]]


class AccessGate(Exception):
    pass


def request_page(url):
    request = Request(url,headers={'User-Agent':'Academic-Peak/1.0 (academic rankings; public profiles only)'})
    try:
        with urlopen(request,timeout=14) as response:
            if urlsplit(response.geturl()).hostname != 'scholar.google.com':
                raise AccessGate('sign-in')
            text = response.read(2_500_000).decode(response.headers.get_content_charset() or 'utf-8','replace')
    except HTTPError as err:
        if err.code in (403,429):
            raise AccessGate(f'HTTP {err.code}') from err
        raise
    if '/sorry/' in urlsplit(response.geturl()).path or 'id="gs_captcha' in text:
        raise AccessGate('captcha')
    page = ScholarPage()
    page.feed(text)
    return page


def norm(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value.casefold()) if c.isalnum())


def paper_key(title):
    return norm(re.sub(r'^\s*\d+\.\d+\s+', '', title))


def profile_url(uid):
    return f'{ORIGIN}/citations?user={uid}'


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def refresh(data):
    manifest_path = data/'manifest.json'
    manifest = load(manifest_path)
    tool = ROOT/'tools/scholar-candidates.cjs'
    rows = json.loads(subprocess.check_output(['node',str(tool),str(data)]))
    seeds = {}
    for file in sorted(HERE.glob('scholar-profiles-*.json')):
        seeds.update(load(file))
    target = data/'scholar-profiles.json'
    prior = load(target)['profiles'] if target.exists() else {}
    profiles, missing, blocked = {}, [], []
    for row in rows:
        uid = row['id']
        if uid in prior:
            profiles[uid] = prior[uid]
        if not row['affiliation']:
            missing.append(row)
    # Direct public profiles can be available while the author-search form requires login.
    def needs_check(uid):
        record = prior.get(uid, {})
        return (record.get('checkedAt') != date.today().isoformat()
                or seeds.get(uid,record).get('scholarUrl') != record.get('scholarUrl'))
    known = [r for r in rows if (r['id'] in seeds or r['id'] in prior) and needs_check(r['id'])]
    for group, items in [('profile',known),('search',missing)]:
        for row in items:
            uid = row['id']
            if group=='search' and profiles.get(uid,{}).get('affiliationOnScholar'):
                continue
            evidence = seeds.get(uid) or prior.get(uid) or {}
            try:
                if group == 'profile':
                    url = evidence['scholarUrl']
                    keys = parse_qs(urlsplit(url).query).get('user',[])
                else:
                    query = urlencode({'view_op':'search_authors','mauthors':row['name'],'hl':'en'})
                    search = request_page(f'{ORIGIN}/citations?{query}')
                    keys = list(dict.fromkeys(search.links))[:3]
                titles = {paper_key(t) for t in row['titles']}
                for key in keys:
                    if not re.fullmatch(r'[\w-]{12}',key):
                        continue
                    page = request_page(profile_url(key))
                    names = page.strings('name')
                    if not names:
                        continue
                    matches = [t for t in page.strings('paper') if paper_key(t) in titles and len(paper_key(t))>18]
                    # A curated faculty link is independent evidence even when the profile
                    # uses a different spelling. Unlinked results must satisfy both tests.
                    linked = group=='profile' and bool(evidence.get('sourceUrl'))
                    if not matches and (not linked or norm(names[0])!=norm(row['name'])):
                        continue
                    if not linked and norm(names[0])!=norm(row['name']):
                        continue
                    lines = page.strings('line')
                    entry = {'scholarUrl':profile_url(key),'nameOnScholar':names[0],
                             'checkedAt':date.today().isoformat()}
                    if lines and lines[0]:
                        entry['affiliationOnScholar'] = lines[0]
                    if matches:
                        entry['matchedPaper'] = matches[0]
                    if linked:
                        entry['sourceUrl'] = evidence['sourceUrl']
                    profiles[uid] = entry
                    break
                time.sleep(1.5)
            except AccessGate as err:
                blocked.append(f'{group}: {err}')
                if str(err)!='sign-in':
                    return save(data,manifest,rows,profiles,blocked)
                break
            except (OSError,URLError,TimeoutError,ValueError):
                continue
    return save(data,manifest,rows,profiles,blocked)


def save(data,manifest,rows,profiles,blocked):
    target = data/'scholar-profiles.json'
    ranking = []
    for row in rows:
        entry = {k:v for k,v in row.items() if k!='titles' and v!=''}
        profile = profiles.get(row['id'],{})
        if profile:
            entry['scholarUrl'] = profile['scholarUrl']
            if not row['affiliation'] and profile.get('affiliationOnScholar'):
                entry.update(affiliation=profile['affiliationOnScholar'],affiliationUrl=profile['scholarUrl'])
        ranking.append(entry)
    unresolved = [{'id':r['id'],'name':r['name'],
                   'searchUrl':f"{ORIGIN}/citations?"+urlencode({'view_op':'search_authors','mauthors':r['name']})}
                  for r in rows if not r['affiliation'] and not profiles.get(r['id'],{}).get('affiliationOnScholar')]
    report = {'asOf':manifest['asOf'],'scope':'world-overall-top100','considered':len(rows),
              'ranking':ranking,'profiles':profiles,'missingAffiliations':unresolved,'accessLimits':blocked}
    def write(path,obj):
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf8')
        tmp.replace(path)
    write(target,report)
    manifest['scholarProfiles'] = {'path':'data/'+target.name,'count':len(profiles),
                                   'sha256':sha256(target.read_bytes()).hexdigest()}
    write(data/'manifest.json',manifest)
    print(f'Google Scholar: {len(profiles)} verified profiles for {len(rows)} ranked authors; {blocked}',flush=True)


if __name__ == '__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('data',type=Path,default=ROOT/'data',nargs='?')
    refresh(parser.parse_args().data)
