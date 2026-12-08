"""Title evidence for optimization of AI workloads on real computing resources.

The public subtopic expressions are applied only after the parent gate passes.
An accelerator or a GPU in isolation does not establish an optimization.
"""

import re


def words(expression):
    return re.compile(r"\b(?:" + expression + r")\b", re.IGNORECASE)


# Model/tensor/pipeline parallelism also appears in inference engines. The
# training subtopic needs evidence of the phase that the parallel work serves.
TRAINING = words(r"(?:pre ?|co )?train(?:ing)?|fine ?tun(?:e|ing)|back ?propagation|backward pass|gradients?|optim(?:izer|iser) states?")
INFERENCE = words(r"inference|serving|deployment|decoding|prefill")


def training_context(text):
    # Exclude references to training-free inference and post-training quantization.
    text = re.sub(r"\b(?:training free|post training|without (?:re)?training)\b", "", text, flags=re.I)
    return bool(TRAINING.search(text))


ATTENTION = (
    r"flashattention(?:\s+[23])?|pagedattention|(?:self|cross|multi ?head|exact|"
    r"scaled dot product|grouped query|block sparse|structured sparse) attention|"
    r"kv cach(?:e|es|ing)|key value cach(?:e|es|ing)"
)
OPERATOR_EXECUTION = (
    r"(?:operator|kernel|tensor operator) (?:fusion|tiling|scheduling)|"
    r"(?:gpu|cuda|triton|tensor|attention|flashattention|convolution|gemm|fused) kernels?|tensor compilation"
)
KERNEL = OPERATOR_EXECUTION + r"|tensor cores?|systolic arrays?|tensor programs?"
SERVING = (
    r"(?:llms?|models?|transformers?|inference) serving|(?:distributed|disaggregated) serving|"
    r"(?:continuous|dynamic|iteration level|in flight|adaptive|auto) batching|"
    r"(?:distributed|heterogeneous) parallel inference|multi tenant lora serving|"
    r"speculative decoding|prefill|(?:inference|request|token) schedul(?:ing|ers?)|"
    r"(?:task|operator|expert|inference) offloading|"
    r"kv cach(?:e|es|ing)|key value cach(?:e|es|ing)"
)
PRECISION = (
    r"quanti[sz](?:ation|ed|ing|ers?)|(?:low|mixed|reduced|variable) precision|"
    r"(?:low|[2348]) bit|int[248]|fp[48]|w[2348]a[48]|(?:binary|ternary) weights?"
)
SPARSE = (
    r"spars(?:ity|ification)|(?:structured|block|weight|activation|tensor|dynamic) spars(?:ity|e)|"
    r"sparse (?:tensor|matrix|neural|inference|accelerator|training|kernel|weights?|activations?)|"
    r"(?:weight|activation|structured|hardware aware|channel) pruning|zero skipping|nonzero mapping"
)
COMMUNICATION = (
    r"all ?(?:reduce|gather|to all)|reduce scatter|collective (?:communications?|operations?)|"
    r"gradient (?:compression|sparsification|synchroni[sz]ation)|"
    r"(?:communication|bandwidth) (?:compression|scheduling|overlap)|"
    r"(?:in network|hierarchical) aggregation|inter gpu communication|"
    r"(?:computation communication|communication computation) overlap(?:ping)?"
)
PARALLEL = (
    r"(?:tensor|model|data|expert|sequence|pipeline|operator|inter operator|intra operator) "
    r"parallel(?:ism|i[sz]ation)?|(?:distributed|parallel|pipelined|multi gpu) "
    r"(?:(?:dnn|llm|model|deep learning) )?training|"
    r"distributed deep learning|(?:gradient|activation) checkpointing|optimizer (?:state )?sharding|"
    r"training (?:billion|trillion) parameter models?"
)
SEARCH = (
    r"(?:hardware|device|latency|resource|platform) aware (?:neural |network |model )?"
    r"(?:architecture search|nas|auto ?tun(?:ing|ers?))|"
    r"(?:neural architecture search|nas) (?:on|for) (?:hardware|edge devices?|mobile devices?)|"
    r"(?:deep learning|neural network|tensor|machine learning) compilers?|"
    r"(?:optimi[sz]ing|tensor) compil(?:ers?|ation)|auto ?tun(?:ing|ers?)"
)

TOPICS = {
    "ai-arch-opt.attention-io": ("注意力与访存优化", ATTENTION),
    "ai-arch-opt.kernels": ("算子内核与融合", KERNEL),
    "ai-arch-opt.inference-serving": ("推理服务与调度", SERVING),
    "ai-arch-opt.low-precision": ("低精度计算与量化实现", PRECISION),
    "ai-arch-opt.sparse-mapping": ("稀疏计算与硬件映射", SPARSE),
    "ai-arch-opt.communication": ("集合通信与互连优化", COMMUNICATION),
    "ai-arch-opt.parallel-training": ("并行训练与资源分配", PARALLEL),
    "ai-arch-opt.hardware-aware-search": ("硬件感知搜索与编译优化", SEARCH),
}

_AI = words(
    r"neural (?:networks?|architecture search|inference)|(?:deep|machine|federated) learning|"
    r"(?:deep|convolutional|recurrent|spiking|graph) neural|(?:language|diffusion|foundation|"
    r"vision language|generative|recommendation) models?|llms?|[dcgr]nns?|snns?|"
    r"(?:vision |generative pre ?trained )?transformers|transformer (?:based|models?|inference|"
    r"training|networks?|serving|deployment|accelerators?)|mixture of experts|moe (?:models?|transformers?)|"
    r"(?:neural|deep) recommender|"
    r"(?:ai|ml|dnn|cnn|llm|moe) (?:models?|inference|training)|generative inference|"
    r"lora (?:adapters?|serving|fine tuning)|"
    r"training (?:billion|trillion) parameter models?|flashattention(?:\s+[23])?|pagedattention|"
    r"(?:self|cross|multi ?head|exact|scaled dot product|grouped query) attention|"
    r"attention (?=(?:kernels?|operators?|computation|heads?|layers?)\b)|"
    r"attention(?= via [^.]{0,64}\b(?:tensor cores?|gpu kernels?))"
)
_MECHANISM = words(
    OPERATOR_EXECUTION + "|" + COMMUNICATION + "|"
    r"(?:tensor|model|data|expert|sequence|pipeline|operator) parallel(?:ism|i[sz]ation)?|"
    r"(?:gradient|activation) checkpointing|optimizer (?:state )?sharding|"
    r"memory (?:management|optimizations?|optimisations?|offloading|allocation|traffic|bandwidth)|"
    r"(?:kv|key value) cach(?:e|es|ing)|work partitioning|io aware(?:ness)?|i o aware(?:ness)?|"
    r"(?:continuous|dynamic|iteration level|in flight|adaptive|auto) batching|prefill|"
    r"(?:distributed|heterogeneous) parallel inference|multi tenant lora serving|"
    r"(?:(?:cpu|gpu|ssd|nvme) offloading|offloading to (?:cpu|gpu|ssd|nvme))|"
    r"(?:inference|request|token) schedul(?:ing|ers?)|"
    r"(?:distributed|disaggregated) serving (?:systems?|engines?|frameworks?)|"
    r"(?:hardware|device|latency|resource|platform) aware (?:automated |neural |network |model )?"
    r"(?:architecture search|nas|quanti[sz]ation|pruning|auto ?tuning)|"
    r"(?:optimi[sz]ing|graph|tensor) compil(?:ers?|ation)|"
    r"(?:weight|output|row) stationary|zero skipping|tensor vector parallelism|"
    r"asynchrony and low precision"
)
_PRECISION_OR_MAPPING = words(
    PRECISION + "|" + SPARSE +
    r"|tiling|(?:operator|layer) scheduling|layer fusion|(?:dataflow|tensor|workload|computation) mapping|"
    r"(?:task|operator|expert|inference|weight|activation) offloading|"
    r"mapping optimization|data reuse|stochastic computing|work partitioning"
)
_TARGET_RESOURCE = words(
    r"accelerators?|dataflow engines?|inference engines?|(?:llm|neural|dnn|ai) processors?|"
    r"tensor cores?|systolic arrays?|memory footprint|model compression|memory compression|"
    r"(?:compute|computing|processing) (?:in|near) memory|(?:in|near) memory (?:computing|processing)|"
    r"(?:hbm|dram|npu|gpu) pim|pim (?:systems?|architectures?|accelerators?)|"
    r"npus?|tpus?|fpgas?|asics?|microcontrollers?|"
    r"on device (?:inference|llms?|(?:large )?language models?)|"
    r"(?:llms?|(?:large )?language models?) serving|"
    r"gpu (?:inference|execution|acceleration|deployment)|"
    r"(?:inference|deployment|implementation) on (?:a |an |mobile |commodity )?(?:gpus?|cpus?|fpgas?)"
)
_GENERIC_TRANSFORMER = words(r"(?:power|solid state|planar|current|isolation|voltage) transformers?")
_NON_RESEARCH = words(
    r"surveys?|tutorials?|systematic (?:literature )?reviews?|(?:a|an|systematic|comprehensive) "
    r"(?:review|overview)|literature reviews?|session \d+ overview|keynotes?|panel discussions?|"
    r"editorials?|forewords?|errat(?:a|um)|corrigend(?:a|um)|call for papers|"
    r"preface|retraction|correction to|guest editors? introduction|workshop summary"
)
_TYPE_EXCLUDED = {"review", "editorial", "survey", "tutorial", "keynote", "book", "proceedings",
                  "correction", "erratum", "preface", "retraction", "poster abstract"}
_OTHER_OBJECTIVE = words(
    r"fuzz(?:ing|er)|malware detection|vulnerabilit(?:y|ies)|adversarial attacks?|"
    r"(?:power|electricity) (?:forecasting|load forecasting)|"
    r"(?:neural network|deep learning|reinforcement learning|machine learning) (?:based |for )"
    r"(?:cache replacement|branch prediction|dram schedul(?:ing|er)|traffic prediction|"
    r"(?:optimization of |tuning of )?gpu kernels?)"
)
_USING_AI = words(r"(?:using|via|with) (?:machine learning|deep learning|neural networks?)")
_SUPPORTING_CIRCUIT = words(
    r"(?:adcs?|dacs?|sense amplifiers?|bit ?cells?|voltage regulators?|voltage references?|"
    r"clock generators?|phase locked loops?|power delivery networks?) (?:for|targeting|supporting)"
)
_STATISTICAL_KERNEL = words(r"(?:multiple|multi|gaussian|mercer|similarity) kernels?")

# Titles can omit the resource mechanism. These are individual primary-source
# records, matched by both DBLP key and full title.
_REVIEWED = {
    "conf/icml/XiaoLSWDH23": (
        "smoothquant: accurate and efficient post training quantization for large language models",
        "ICML 原文将大语言模型的权重与激活映射到 8 位整数矩阵乘法，降低推理显存占用。",
        "https://proceedings.mlr.press/v202/xiao23c.html",
    ),
    "conf/iclr/FrantarAHA23": (
        "optq: accurate quantization for generative pre trained transformers",
        "ICLR 原文将生成式 Transformer 的权重压缩至 3 至 4 位，并用专用 GPU 内核执行推理。",
        "https://openreview.net/forum?id=tcbBPnfwxS",
    ),
    "conf/cvpr/WangLLLH19": (
        "haq: hardware aware automated quantization with mixed precision",
        "CVPR 原文使用硬件模拟器的延迟与能耗反馈，为神经网络各层选择量化位宽。",
        "https://doi.org/10.1109/CVPR.2019.00881",
    ),
}


def classify_title(work, cleaned_title):
    """Return a paper-specific explanation, or None when evidence is insufficient."""
    title = cleaned_title or ""
    reviewed = _REVIEWED.get(work.get("key"))
    ai = _AI.search(title)
    if not ai and not reviewed:
        return None
    if (work.get("originalResearch") is False or
            str(work.get("type", "")).casefold() in _TYPE_EXCLUDED or
            _NON_RESEARCH.search(title) or _OTHER_OBJECTIVE.search(title) or
            _SUPPORTING_CIRCUIT.search(title)):
        return None
    if reviewed and title.casefold().rstrip(" .") == reviewed[0]:
        return f"{reviewed[1]} {reviewed[2]}"
    if ai and ai.group().casefold() == "transformers" and _GENERIC_TRANSFORMER.search(title):
        ai = _AI.search(_GENERIC_TRANSFORMER.sub(" ", title))
    if not ai:
        return None
    using = _USING_AI.search(title)
    if using and using.start() < ai.start() < using.end():
        return None
    mechanism = _MECHANISM.search(title)
    if mechanism and mechanism.group().casefold() == "kernel fusion" and _STATISTICAL_KERNEL.search(title):
        mechanism = None
    if mechanism and mechanism.span() != ai.span():
        return f"题名将 AI 负载“{ai.group()}”与实现机制“{mechanism.group()}”联系起来。"
    optimization = _PRECISION_OR_MAPPING.search(title)
    resource = _TARGET_RESOURCE.search(title) if optimization else None
    if resource:
        return (f"题名同时指出 AI 负载“{ai.group()}”、优化方法“{optimization.group()}”"
                f"和计算资源“{resource.group()}”。")
    return None
