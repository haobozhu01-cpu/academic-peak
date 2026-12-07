"""Build the cross-field DTCO bibliography from paper-level evidence."""
from collections import Counter
import re

from dtco import DTCO, EXCLUDED, IEDM, VLSI

TOPIC_PATTERNS = {
    '存储单元与阵列':r'\b(?:sram|[a-z]*ram|memory|bit[- ]?cell|synaptic)\b',
    '标准单元与逻辑实现':r'\b(?:logic|standard[- ]cell|cell librar\w*|alu|ring oscillators?)\b',
    '供电、布线与互连':r'\b(?:pdns?|bspdn|power delivery|power grid|backside power|routing|interconnects?|back end of line|beol)\b',
    '设计自动化与建模':r'\b(?:cad|eda|pdk|model(?:s|ling|ing)?|toolkits?|frameworks?|sign[- ]?off|automation|design rules?)\b',
    '三维集成与封装':r'\b(?:3[- ]?d|3dic|three[- ]dimensional|chiplets?|heterogeneous integration|packaging|stacking)\b',
    '功耗、热与可靠性':r'\b(?:thermal|reliability|self[- ]heating|high temperature|power integrity|electromigration)\b',
}
TOPICS = {key:re.compile(value,re.I) for key,value in TOPIC_PATTERNS.items()}


def append_if_eligible(rows, work, venues):
    title = work['title']
    if EXCLUDED.search(title):
        return
    title_match = DTCO.search(title)
    verified_abstract = work['venue'] in (IEDM,VLSI) and work.get('abstractSource') and DTCO.search(work.get('abstract',''))
    if not title_match and not verified_abstract:
        return
    topics = [key for key,pattern in TOPICS.items() if pattern.search(title)]
    doi = work.get('doi')
    url = ('https://doi.org/'+doi) if doi else work['url']
    src = work.get('researchSource',work['url']) if title_match else work['abstractSource']
    rows.append({'key':work['key'],'doi':doi,'title':title,'year':work['year'],
                 'venue':work['venue'],'venueName':venues[work['venue']]['name'],
                 'url':url,'evidenceUrl':src,'basis':'title' if title_match else 'abstract',
                 'topics':topics or ['其他协同设计']})


def report(rows, through):
    rows.sort(key=lambda w:(-w['year'],w['venueName'],w['title']))
    return {'asOf':through,'total':len(rows),'specialtyCount':sum(w['venue'] in (IEDM,VLSI) for w in rows),
            'byVenue':dict(sorted(Counter(w['venue'] for w in rows).items())),
            'byYear':dict(sorted(Counter(w['year'] for w in rows).items())),
            'byTopic':dict(Counter(t for w in rows for t in w['topics']).most_common()),
            'basisCounts':dict(Counter(w['basis'] for w in rows)),
            'scope':'全库题名明确出现设计与工艺协同优化表述，或在 IEDM、VLSI Symposium 专项经原始摘要核实。主题按题名归类，可多选。',
            'papers':rows}
