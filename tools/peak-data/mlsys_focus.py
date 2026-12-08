"""Classify MLSys research against an implementation mechanism in its official abstract."""
import re
import unicodedata
from urllib.parse import urlsplit

from ai_arch_opt import INFERENCE, training_context

PREFIX = 'ai-arch-opt.'
MECHANISMS = {
    'attention-io': r'(?:kv ?|key value |attention )cach(?:e|es|ing)|(?:sparse|flash|blockwise|streaming|io aware) attention',
    'kernels': r'(?:cuda|gpu|triton|fused|attention|convolution|gemm) kernels?|(?:kernel|operator|layer) fusion|tensor cores?|tensor (?:code generation|compilation)',
    'inference-serving': r'fault tolerant (?:tp |tensor parallel )?serving|(?:dynamic|continuous|adaptive|request|iteration level|in flight|multi tenant) batching|speculative decoding|(?:inference|request|token) schedul(?:ing|ers?)|(?:disaggregated|multi tenant|distributed) (?:inference|serving)|(?:prefill|decode) (?:phase|disaggregation)',
    'low-precision': r'(?:low|mixed|reduced|adaptive) precision|(?:[1248] bit|int[248]|fp[48]|bf16|bfloat16|post training|weight only|activation aware) quanti[sz]ation|(?:quanti[sz]ed|low bit) (?:weights?|activations?|inference)|(?:fp8|int4|int8|4 bit|8 bit) (?:operators?|arithmetic|training|inference|weights?|activations?)',
    'sparse-mapping': r'(?:structured|unstructured|block|channel|weight|activation) (?:pruning|sparsity)|(?:sparse (?:matrix|tensor|convolution|training|computation)|zero skipping)',
    'communication': r'all ?(?:reduce|gather|to all)|reduce scatter|gradient (?:compression|sparsification)|(?:communication computation|computation communication) overlap(?:ping)?|collective communications?|(?:overlap|overlapping) (?:communication|computation) (?:and|with) (?:communication|computation)',
    'parallel-training': r'(?:model|tensor|pipeline|data|expert|sequence) parallel(?:ism)?|(?:activation|gradient|distributed) checkpointing|optimizer (?:state )?sharding|activation offloading|pipelined (?:model |distributed )?training',
    'hardware-aware-search': r'(?:hardware|latency|resource|platform|device) (?:aware|constrained) (?:neural |model )?(?:architecture search|nas)|(?:tensor|neural network|deep learning) compil(?:er|ers|ation)|(?:hardware specific|target specific) (?:code generation|auto tuning)',
}
PATTERNS = {topic: re.compile(r'\b(?:' + pattern + r')\b') for topic, pattern in MECHANISMS.items()}
AI = re.compile(r'\b(?:llms?|(?:language|neural|diffusion|foundation|recommendation) models?|neural networks?|deep learning|machine learning|(?:neural|model|llm) (?:inference|training|serving)|transformers?|dnns?|cnns?)\b')
RESOURCE = re.compile(r'\b(?:gpus?|cpus?|tpus?|fpga[s]?|asics?|hardware|microcontrollers?|accelerators?|cuda|tensor cores?|dram|sram|hbm|bandwidth|memory (?:usage|access|capacity|footprint|consumption|traffic)|(?:gpu|device|on chip) memory|interconnects?|multi node|compute nodes?|clusters?)\b')
METHOD = re.compile(r'\b(?:we|our (?:system|method|framework|compiler|algorithm|approach|design|engine)|propos(?:e|es|ed)|develop(?:s|ed)?|design(?:s|ed)?|implement(?:s|ed)?|introduc(?:e|es|ed)|leverag(?:e|es)|exploit(?:s)?|enabl(?:e|es)|optim(?:ize|izes|ise|ises)|support(?:s)?|integrat(?:e|es)|combin(?:e|es)|reduc(?:e|es)|overlap(?:s)?|offload(?:s)?|fuse(?:s)?|partition(?:s)?)\b')
BACKGROUND = re.compile(r'\b(?:prior work|recent studies|existing (?:approaches|systems|methods)|baseline (?:uses|relies)|we (?:survey|review) the)\b')
NOT_RESEARCH = re.compile(r'\b(?:survey|taxonomy|keynote|editorial|tutorial|systematic review)\b')
PAGE = re.compile(r'^/(?:paper_files/paper|paper)/(\d{4})/hash/[0-9a-f]{32}-Abstract(?:-Conference)?\.html$')


def normalize(text):
    return ' '.join(re.sub(r'[-‐‑‒–—/]', ' ', unicodedata.normalize('NFKC', text).casefold()).split())


def verified_topics(work):
    """Only trust recognized topics from the matching year's publisher paper page."""
    evidence = work.get('mlsysFocus') or {}
    source = urlsplit(evidence.get('url', ''))
    page = PAGE.fullmatch(source.path)
    if (work.get('venue') != 'conf/mlsys' or source.scheme != 'https'
            or source.hostname != 'proceedings.mlsys.org' or not page or int(page[1]) != work.get('year')):
        return {}
    return {PREFIX + topic: phrase for topic, phrase in evidence.get('matches', {}).items()
            if topic in PATTERNS and isinstance(phrase, str) and PATTERNS[topic].fullmatch(phrase)}


def annotate_mlsys(work, abstract, paper_url):
    """Keep short method phrases and the source URL. Do not copy abstract text."""
    work.pop('mlsysFocus', None)
    title = normalize(work.get('title', ''))
    if not abstract or NOT_RESEARCH.search(title):
        return
    text = normalize(abstract)
    if not (AI.search(title + ' ' + text) and RESOURCE.search(text)):
        return
    # A training-only paper can establish the phase outside its method sentence.
    # In a mixed paper, tie the parallel mechanism to training in the same sentence.
    training_only = training_context(title) and not INFERENCE.search(title)
    if not training_only:
        training_only = training_context(text) and not INFERENCE.search(title + ' ' + text)
    matches = {}
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        if not METHOD.search(sentence) or BACKGROUND.search(sentence):
            continue
        resource_here = RESOURCE.search(sentence)
        for topic, pattern in PATTERNS.items():
            if topic == 'parallel-training' and not (training_only or training_context(sentence)):
                continue
            hit = pattern.search(sentence)
            if hit and (resource_here or pattern.search(title)):
                matches.setdefault(topic, hit[0])
    if matches:
        work['mlsysFocus'] = {'url': paper_url, 'matches': matches}
        if not verified_topics(work):
            del work['mlsysFocus']
