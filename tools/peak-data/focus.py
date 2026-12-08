"""Conservative, nonexclusive candidate labels for the public research areas.

Use title, dedicated venues, reviewed publications and MLSys publisher evidence.
Labels determine board membership; the rating module assigns the points.
"""

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from ai_arch_opt import TOPICS as AI_ARCH_TOPICS, classify_title as classify_ai_arch, training_context
from mlsys_focus import verified_topics

AREAS = ("analog", "digital", "eda", "ai-codesign", "ai-arch-opt", "robotics")
EDA_VENUES = {
    "journals/tcad": "IEEE TCAD",
    "journals/todaes": "ACM TODAES",
    "conf/iccad": "ICCAD",
}
CIRCUIT_VENUES = {
    "conf/isscc",
    "journals/jssc",
    "conf/iscas",
    "journals/tvlsi",
    "conf/fpga",
    "conf/iccad",
    "conf/dac",
    "conf/date",
    "journals/tcad",
    "journals/todaes",
    "conf/hotchips",
    "special/iedm-dtco",
    "special/vlsi-dtco",
}
ARCH_VENUES = CIRCUIT_VENUES | {"conf/isca", "conf/micro", "conf/asplos", "conf/hpca"}
DASHES = str.maketrans({c: " " for c in "-‐‑‒–—−_/"})
DOI_PREFIX = re.compile(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", re.I)


def terms(expression):
    return re.compile(r"\b(?:" + expression + r")\b", re.I)


ANALOG = terms(
    r"analog(?:ue)? (?:integrated )?(?:circuits?|front ends?|amplifiers?)|mixed signal (?:integrated )?circuits?|"
    r"(?:operational|transimpedance|transconductance|low noise|instrumentation) amplifiers?|"
    r"low dropout (?:voltage )?regulators?|voltage controlled oscillators?|phase locked loops?|"
    r"bandgap (?:voltage )?references?|(?:analog to digital|digital to analog) (?:converters?|conversion)|"
    r"(?:successive approximation|noise shaping|pipeline[d]?|time interleaved|sar|delta sigma|sigma delta) adcs?|"
    r"(?:delta sigma|sigma delta) modulators?|switched capacitor (?:filters?|converters?|integrators?|amplifiers?)|"
    r"serdes|(?:clock and data recovery|clock recovery) circuits?|dc dc converters?|buck (?:boost )?converters?|current steering dacs?|bias current generators?|"
    r"(?:rf|millimeter wave|mmwave|radio frequency) (?:receivers?|transceivers?|mixers?|power amplifiers?)"
)
ANALOG_SHORT = terms(
    r"adcs?|dacs?|plls?|ldos?|vcos?|op amps?|(?:pam\s*4|nrz) (?:transceivers?|receivers?|transmitters?)"
)
SILICON = terms(
    r"cmos|finfet|bicmos|asics?|chips?|on chip|mixed signal|fabricated|"
    r"\d+\s*nm(?:\s+(?:cmos|technology|process))?|integrated circuits?"
)
DIGITAL = terms(
    r"digital (?:integrated )?circuits?|digital logic|digital (?:signal |baseband )?processors?|"
    r"risc v|instruction set architectures?|microarchitectures?|register transfer level|"
    r"(?:network|networks) on chip|systolic arrays?|tensor (?:cores?|processing units?)|"
    r"clock domain crossings?|reset domain crossings?|asynchronous fifos?|(?:logic|memory) built in self test|design for testability|"
    r"standard cell librar(?:y|ies)|(?:sram|dram) (?:macros?|bitcells?|cell arrays?)|"
    r"(?:cache coheren(?:ce|cy)|branch predict(?:ors?|ion)|speculative execution|instruction scheduling) "
    r"(?:protocols?|mechanisms?|microarchitectures?|units?|circuits?)"
)
DIGITAL_CONTEXT = terms(
    r"system on (?:a )?chip|memory controllers?|dram controllers?|clock gating|power gating|multi voltage domains?|cache coherence|built in self test|scan chains?|scan compression|scan architectures?|out of order (?:processors?|cores?)|"
    r"(?:die to die|through silicon|thru silicon|3 ?d ?ic) interconnects?|(?:through|thru) silicon interfaces?|"
    r"programmable interconnect fabrics?|networks? on (?:active )?interposers?|"
    r"(?:compute|computing) in memory macros?|(?:sram|rram) macros?|cim (?:accelerators?|macros?|architectures?)"
)
FPGA = terms(r"fpgas?|field programmable gate arrays?")
HARDWARE_DESIGN = terms(
    r"accelerators?|acceleration|processor(?:s)?|implementation|hardware|"
    r"pipeline[d]?|architecture|dataflow|reconfigurable (?:logic|fabric)|design|prototypes?"
)
EDA_TITLE = terms(
    r"electronic design automation|logic synthesis|clock tree synthesis|logic mapping|"
    r"static timing analysis|layout versus schematic|standard cell placement|gate sizing|"
    r"(?:vlsi|analog ic|circuit|chip|chiplet|pcb) (?:floorplanning|placement|routing|layout synthesis)|"
    r"rtl synthesis|logic equivalence checking|physical design automation|formal hardware verification|layout parasitic extraction|"
    r"(?:analog|mixed signal) (?:integrated )?circuit (?:synthesis|sizing|optimization)|"
    r"(?:analog|vlsi) layout (?:generation|synthesis|automation)"
)
EDA_TOOL = terms(
    r"high level synthesis|place and route|global routing|detailed routing|"
    r"design rule check(?:ing)?|floorplann(?:er|ers|ing)|timing closure|power delivery networks?|power distribution networks?|ir drop|physical design signoff|formal equivalence checking|technology mapping"
)
EDA_CHIP = terms(
    r"asics?|chips?|ic design|vlsi|fpgas?|circuits?|standard cells?|chiplets?|netlists?|digital logic|rtl"
)

AI = terms(
    r"neural networks?|(?:deep|machine) learning|(?:deep|convolutional|graph|spiking|recurrent) neural|"
    r"large language models?|llms?|[dcgr]nns?|transformer (?:models?|inference|training|networks?)|"
    r"transformers|deep neural network inference|tensor processing units?|neural processing units?|"
    r"vision transformers?|self attention|diffusion models?|artificial intelligence|ai inference|point neural|"
    r"transformer (?:accelerators?|processors?|deployment)|mixture of experts?|vision language models?|vlms?|"
    r"neural radiance fields?|nerf"
)
POWER_TRANSFORMER = terms(
    r"(?:power|solid state|distribution|current|planar|high frequency|isolation|impedance) transformers?"
)
AI_HARDWARE = terms(
    r"(?:hardware|fpga|asic|chip|processor) (?:aware|algorithm co design|software co design)|"
    r"algorithm (?:and |hardware )?(?:hardware )?co design|systolic arrays?|tensor cores?|"
    r"(?:tensor|neural) processing units?|(?:neural network|dnn|cnn|transformer|inference|ai) accelerators?|"
    r"(?:in|near) memory (?:computing|computation|processing|acceleration)|"
    r"(?:fpga|asic) (?:implementations?|acceleration)|(?:mapped|deployed|implemented) (?:on|in) fpgas?"
)
AI_COMPUTE = terms(
    r"accelerators?|acceleration|inference engines?|processors?|coprocessors?|dataflow engines?"
)
AI_CIRCUIT_PLATFORM = terms(
    r"(?:compute|computing|processing) (?:in|near) memory|near memory (?:tile )?processing units?|"
    r"(?:cim|rram|sram) (?:macros?|accelerators?)|(?:npu|hbm) pim|pim (?:systems?|architectures?)|"
    r"(?:multi )?chiplet (?:systems?|architectures?)"
)
PROCESSOR = terms(r"(?:co)?processors?|accelerators?")
GPU = terms(r"gpus?|gpu based|graphics processing units?")
GPU_MECHANISM = terms(
    r"kernels?|compilers?|tiling|operator fusion|memory hierarchy|tensor cores?|memory movement|io aware"
)
ROBOT = terms(
    r"robots?|robotics|robotic|slam|simultaneous locali[sz]ation and mapping|"
    r"visual inertial odometry|autonomous (?:robot )?navigation|drones?|quadrotors?|"
    r"autonomous (?:driving|ground vehicles?)"
)
ROBOT_LAB_CHIP = terms(r"organ on (?:a )?chip|lab on (?:a )?chip|microfluidic chips?")
ROBOT_HW = terms(
    r"asics?|fpgas?|field programmable gate arrays?|system(?:s)? on (?:a )?chip|socs?|"
    r"on chip|chips?|hardware (?:accelerators?|acceleration|implementations?|architectures?)|"
    r"(?:visual inertial odometry|slam|robot dynamics) (?:accelerator|processor)s?"
)


def normalized_doi(value):
    return DOI_PREFIX.sub("", str(value or "").strip()).lower()


@lru_cache(maxsize=1)
def curated():
    by_key, by_doi = {}, {}
    here = Path(__file__).resolve().parent
    for path in sorted(here.glob("curated-*.json")):
        for item in json.loads(path.read_text()):
            if item.get("key"):
                by_key[item["key"]] = item
            if item.get("doi"):
                by_doi[normalized_doi(item["doi"])] = item
    return by_key, by_doi


def evidence(hit):
    return "题名含“" + hit.group(0) + "”。"


def joint(first, second):
    return "题名同时含“" + first.group(0) + "”与“" + second.group(0) + "”。"


def classify(work):
    """Map focus IDs to reasons; a work can match multiple or zero areas."""
    if work.get('venue') == 'conf/isscc' and re.match(r'^session\s+\d+\s+overview\b', work.get('title', ''), re.I):
        return {}
    by_key, by_doi = curated()
    reviewed = by_doi.get(normalized_doi(work.get("doi"))) or by_key.get(
        work.get("key")
    )
    title = cleaned(work.get("title"))
    venue = work.get("venue")
    labels = {axis: "已核对精选原文。" + reviewed["why"]
              for axis in (reviewed or {}).get("axes", []) if axis in AREAS}
    joint_reason = classify_ai_arch(work,title)
    if joint_reason:
        labels.setdefault("ai-arch-opt",joint_reason)
    if work.get("mlsysFocus"):
        topics = verified_topics(work)
        if topics:
            phrases = "、".join(dict.fromkeys(topics.values()))
            labels.setdefault("ai-arch-opt", f"MLSys 官方摘要中的实现机制：{phrases}。{work['mlsysFocus']['url']}")
    # Preserve previously audited classifications. New joint-only selections
    # also pass through the original rules so they do not remove other labels.
    if reviewed and any(axis != "ai-arch-opt" for axis in reviewed["axes"]):
        return labels
    analog = ANALOG.search(title)
    if analog:
        labels["analog"] = evidence(analog)
    else:
        short = ANALOG_SHORT.search(title)
        if short:
            silicon = SILICON.search(title)
            if silicon:
                labels["analog"] = joint(short, silicon)
            elif venue in CIRCUIT_VENUES:
                labels["analog"] = evidence(short) + "来源属于芯片或电路设计刊会。"

    digital = DIGITAL.search(title)
    if digital:
        labels["digital"] = evidence(digital)
    else:
        fpga = FPGA.search(title)
        design = HARDWARE_DESIGN.search(title) if fpga else None
        if design:
            labels["digital"] = joint(fpga, design)
        elif venue in ARCH_VENUES:
            digital_topic = DIGITAL_CONTEXT.search(title)
            if digital_topic:
                labels["digital"] = (
                    evidence(digital_topic) + "来源属于芯片或体系结构刊会。"
                )

    section = session_topic(work)
    if section and "analog" not in labels:
        labels["analog"] = "ISSCC 官方技术议程将该文列入“" + work["section"] + "”专场。"
    if qualified_dtco(work):
        labels["eda"] = (
            "该篇正式技术论文的题名或 DOI 对应摘要已核验设计与工艺协同优化（DTCO）证据。"
        )
    elif (venue in CIRCUIT_VENUES or EDA_CHIP.search(title)) and DTCO_TITLE.search(
        title
    ):
        labels["eda"] = evidence(DTCO_TITLE.search(title)) + "对象属于芯片设计。"
    elif venue in EDA_VENUES:
        labels["eda"] = EDA_VENUES[venue] + " 是电子设计自动化专门刊会。"
    else:
        eda = EDA_TITLE.search(title)
        if eda:
            labels["eda"] = evidence(eda)
        else:
            tool = EDA_TOOL.search(title)
            if tool:
                hardware = EDA_CHIP.search(title)
                if hardware:
                    labels["eda"] = joint(tool, hardware)
                elif venue in CIRCUIT_VENUES:
                    labels["eda"] = evidence(tool) + "来源属于芯片或电路设计刊会。"

    ai = AI.search(title)
    if (
        ai
        and "transformer" in ai.group(0).casefold()
        and POWER_TRANSFORMER.search(title)
    ):
        ai = AI.search(POWER_TRANSFORMER.sub(" ", title))
    if ai:
        implementation = AI_HARDWARE.search(title)
        if not implementation and venue in ARCH_VENUES:
            implementation = AI_CIRCUIT_PLATFORM.search(title)
        if implementation:
            labels["ai-codesign"] = (
                joint(ai, implementation)
                if ai.span() != implementation.span()
                else evidence(ai)
            )
        else:
            engine = AI_COMPUTE.search(title)
            platform = (
                (FPGA.search(title) or SILICON.search(title) or ROBOT_HW.search(title))
                if engine
                else None
            )
            if engine and (platform or venue in ARCH_VENUES):
                labels["ai-codesign"] = joint(ai, engine)
            else:
                gpu = GPU.search(title)
                mechanism = GPU_MECHANISM.search(title) if gpu else None
                if mechanism:
                    labels["ai-codesign"] = (
                        joint(ai, gpu) + "实现线索为“" + mechanism.group(0) + "”。"
                    )

    robot = ROBOT.search(title)
    if robot and not ROBOT_LAB_CHIP.search(title):
        hardware = ROBOT_HW.search(title)
        if hardware:
            labels["robotics"] = joint(robot, hardware)
        elif venue in CIRCUIT_VENUES or (venue in ARCH_VENUES and PROCESSOR.search(title)):
            engine = AI_COMPUTE.search(title)
            if engine:
                labels["robotics"] = (
                    joint(robot, engine) + "来源属于芯片或体系结构刊会。"
                )
    return labels


# The keys intentionally mirror the public tracks.json. Specific expressions
# are evaluated only after the enclosing axis has passed its own evidence gate.
SUBTOPIC_PATTERNS = {
    "analog.amplifiers": r"(?:operational|transimpedance|transconductance|instrumentation|low noise|low offset|chopper stabilized|differential|power) amplifiers?|op amps?|miller compensation",
    "analog.adc": r"adcs?|analog to digital (?:converters?|conversion)|successive approximation converters?",
    "analog.dac": r"dacs?|digital to analog (?:converters?|conversion)|current steering (?:converters?|dacs?)",
    "analog.pll-cdr": r"plls?|phase locked loops?|clock (?:and data|data) recovery|clock recovery (?:circuit|loop)s?",
    "analog.serdes": r"serdes|serializers? deserializers?|(?:nrz|pam\s*4|wireline|electrical) (?:links?|transceivers?|receivers?|transmitters?)|wireline (?:analog )?front ends?",
    "analog.rf": r"(?:rf|mm ?wave|millimeter wave|radio frequency|sub thz) (?:transceivers?|transmitters?|receivers?|front ends?|mixers?|power amplifiers?)|rf cmos",
    "analog.pmic": r"low dropout (?:voltage )?regulators?|ldos?|power management (?:integrated circuits?|ics?)|pmics?|(?:buck|boost|buck boost|dc dc) converters?|on chip voltage regulators?",
    "analog.reference": r"bandgap (?:voltage )?references?|voltage reference circuits?|current reference circuits?|bias current generators?|biasing circuits?",
    "digital.rtl": r"register transfer level|rtl (?:design|implementation|microarchitecture|logic|code|verification)|(?:finite state machine|fsm) (?:logic|implementation|controller)",
    "digital.soc": r"system(?:s)? on (?:a )?chip|(?:amba|axi|ahb) (?:protocol|bus|interconnect)|on chip (?:system )?bus|soc (?:bus|subsystems?|integration|architectures?)",
    "digital.noc": r"networks? on (?:a )?chip|on chip (?:networks?|interconnects?)|(?:noc|chiplet) (?:interconnects?|routers?|fabric)|networks? on (?:active )?interposers?|die to die interconnects? with (?:replay|flow control|packet routing)",
    "digital.cpu": r"risc v|instruction set (?:architectures?|extensions?)|out of order (?:cores?|execution|processors?)|(?:processor|cpu) pipelines?|branch predictors?",
    "digital.memory": r"cache (?:controller|coheren(?:ce|cy)|hierarch(?:y|ies)|replacement|prefetch(?:er|ing)|partitioning)s?|memory controllers?|last level caches?|dram controllers?",
    "digital.cdc": r"clock domain crossings?|reset domain crossings?|(?:asynchronous|dual clock) fifos?|metastability (?:hardening|synchronizers?)",
    "digital.power": r"clock gating|power gating|multi(?:ple)? (?:voltage|power) domains?|dynamic voltage (?:and frequency )?scaling|voltage islands?",
    "digital.dft": r"design for test(?:ability)?|built in self test|(?:logic|memory) bist|scan (?:chains?|compression|architectures?)|boundary scan",
    "eda.synthesis": r"logic synthesis|high level synthesis|rtl synthesis|technology mapping|logic mapping|boolean (?:network )?(?:resynthesis|rewriting)|gate level synthesis",
    "eda.verification": r"formal equivalence|(?:logic|logical|sequential|combinational) equivalence checking|formal (?:hardware|rtl) verification|functional verification|hardware model checking",
    "eda.placement": r"(?:chip|vlsi|circuit|macro|standard cell|global|analytical|physical|detailed) (?:floorplanning|placement)|floorplann(?:er|ers|ing)|placement legalization|placement of (?:standard cells|macros)",
    "eda.routing": r"clock tree synthesis|(?:global|detailed|chip|vlsi|circuit|timing driven) rout(?:er|ers|ing)|clock (?:network|tree) (?:routing|optimization)",
    "eda.sta": r"static timing analysis|timing closure|timing signoff|post route timing|timing driven (?:gate sizing|optimization)",
    "eda.pdn": r"power (?:delivery|distribution) networks?|backside pdns?|ir drop|power grid (?:analysis|optimization)|electromigration (?:analysis|signoff)",
    "eda.physical-signoff": r"layout (?:versus|vs) schematic|design rule check(?:ing|s)?|physical (?:design )?signoff|layout parasitic extraction|drc (?:violations?|checking)",
    "eda.dtco": r"dtco|design (?:and )?(?:technology|process) co ?(?:optimi[sz]ation|design)|(?:process|technology) (?:and )?(?:circuit|design) co ?(?:optimi[sz]ation|design)",
    "ai-codesign.quantization": r"quanti[sz](?:ation|ed|ers?)|mixed precision|low bitwidth|(?:binary|ternary) neural networks?",
    "ai-codesign.sparsity": r"spars(?:e|ity|ification)|weight pruning|structured pruning|pruned neural networks?|zero skipping",
    "ai-codesign.dataflow": r"tensor (?:dataflows?|mapping)|systolic arrays?|dataflow (?:mapping|accelerators?|architectures?)|weight stationary|output stationary",
    "ai-codesign.tiling": r"tiling|tensor tiles?|memory aware blocking|on chip (?:memory|buffer) (?:allocation|tiling|management)|io aware",
    "ai-codesign.compiler": r"compilers?|operator (?:fusion|scheduling)|graph compilation|kernel scheduling|tensor program (?:optimization|scheduling)",
    "ai-codesign.pim": r"(?:near|in) memory (?:processing|computing|computation|acceleration)|(?:compute|computing|processing) (?:in|near) memory|near memory (?:tile )?processing units?|(?:npu|hbm) pim|pim (?:systems?|architectures?)|cim (?:macros?|accelerators?)|processing using memory",
    "ai-codesign.joint-search": r"hardware aware (?:neural )?architecture search|(?:neural|network|model) (?:and|accelerator) (?:accelerator |hardware )?(?:co ?search|co ?design space exploration)|joint (?:architecture|design space) search|accelerator (?:and|network) (?:network |model )?co ?search",
    "ai-codesign.llm-inference": r"kv cach(?:e|es|ing)|key value cach(?:e|es|ing)|(?:llm|large language model)s? (?:decoding|inference|serving)|(?:inference|decoding) (?:for|of) (?:llms|large language models)",
    "robotics.sensor": r"visual inertial|inertial (?:measurement units?|sensors?)|sensor fusion|tactile (?:sensors?|sensing|arrays?)|multimodal (?:sens(?:ors?|ing)|perception)",
    "robotics.control": r"closed loop (?:motion |motor )?control|servo (?:controllers?|control|chips?)|real time (?:robot |motor )?control|model predictive control|motor control (?:chip|processor|unit)s?",
    "robotics.slam": r"slam|simultaneous locali[sz]ation and mapping",
    "robotics.planning": r"motion planning|trajectory optimi[sz]ation|trajectory planning|path planning|collision detection accelerators?",
    "robotics.perception": r"object (?:tracking|detection)|point cloud segmentation|semantic (?:lidar |point cloud )?(?:segmentation|slam)|edge perception|3d perception|depth estimation",
    "robotics.soc": r"system(?:s)? on (?:a )?chip|robot(?:ic)? soc|heterogeneous (?:soc|system on chip|processor)",
    "robotics.actuator": r"actuator (?:interfaces?|drivers?|control)|(?:motor|servo) drive circuits?|ethercat|can fd (?:interface|controller)s?",
    "robotics.safety": r"fault toleran(?:t|ce)|fault detection (?:and isolation|circuits?)|functional safety|safety (?:monitor|interlock|controller)s?|redundant (?:robot )?controllers?",
}
SUBTOPIC_PATTERNS.update({k:pattern for k,(_,pattern) in AI_ARCH_TOPICS.items()})
DTCO_TITLE = terms(SUBTOPIC_PATTERNS["eda.dtco"])
TOPIC_RULES = {
    axis: [
        (identifier, terms(pattern))
        for identifier, pattern in SUBTOPIC_PATTERNS.items()
        if identifier.startswith(axis + ".")
    ]
    for axis in AREAS
}

# The main ISSCC archive links the paper's numbered session to a program URL.
# Only homogeneous technical headings add evidence. Mixed ADC/DAC, processing/
# clocking and multi-purpose sessions intentionally have no mapping here.
ISSCC_MONO = {
    "analog.adc": (
        "high frequency adcs",
        "high resolution adcs",
        "hybrid adcs",
        "low power noise shaping adcs",
        "noise shaped and vco based adcs",
        "noise shaping adcs",
        "noise shaping and sar based adcs",
        "nyquist rate adcs",
        "nyquist and incremental adcs",
        "nyquist and vco based adcs",
        "pipelined and noise shaping adcs",
        "sar and noise shaping adcs",
    ),
    "analog.amplifiers": ("audio amplifiers", "power amplifiers"),
    "analog.pll-cdr": ("rf plls",),
    "analog.serdes": (
        "ultra high speed wireline",
        "advanced wireline links and techniques",
        "advanced wireline techniques",
    ),
    "analog.pmic": (
        "dc dc converter",
        "dc dc converters",
        "hybrid dc dc converters",
        "high density power management",
        "power converter techniques",
        "power management techniques",
    ),
    "analog.rf": (
        "rf transceiver subsystems from cm wave to thz",
        "high performance receivers and transmitters for sub 6ghz radios",
    ),
}
SESSION_TOPIC = {
    heading: tid for tid, headings in ISSCC_MONO.items() for heading in headings
}

# Only paper-specific links to the evidence already curated in the source data.
CURATED_TOPICS = {
    "10.1145/3316781.3317803": ("eda.placement",),
    "10.1109/isscc42613.2021.9365929": ("analog.serdes",),
    "10.1145/3079856.3080246": ("ai-codesign.dataflow",),
    "10.52202/068431-1189": ("ai-codesign.tiling",),
    "10.1109/jssc.2018.2886342": ("robotics.sensor",),
    "10.1145/3579371.3589104": ("robotics.planning",),
    "10.1109/jssc.2024.3450314": (
        "robotics.slam",
        "robotics.perception",
        "robotics.soc",
    ),
    "10.23919/vlsitechnologyandcir57934.2023.10185364": ("eda.dtco",),
    "10.23919/vlsitechnologyandcir65189.2025.11075033": ("eda.dtco",),
    "10.1109/iedm50854.2024.10873426": ("eda.dtco", "eda.pdn"),
}


def cleaned(value):
    return " ".join(
        unicodedata.normalize("NFKC", value or "").translate(DASHES).split()
    )


def session_topic(work):
    if work.get("venue") == "conf/isscc" and (work.get("sectionUrl") or "").startswith(
        "https://www.isscc.org/s/"
    ):
        return SESSION_TOPIC.get(cleaned(work.get("section")).casefold())
    return None


def qualified_dtco(work):
    return (
        work.get("venue") in {"special/iedm-dtco", "special/vlsi-dtco"}
        and work.get("originalResearch") is True
        and bool(work.get("researchSource"))
        and (
            bool(DTCO_TITLE.search(cleaned(work.get("title"))))
            or bool(
                work.get("abstractSource")
                and normalized_doi(work.get("abstractDoi"))
                == normalized_doi(work.get("doi"))
                and work.get("doi")
            )
        )
    )


def subtopics(work, classified):
    """Return fine-topic IDs only under accepted parent labels, in catalog order."""
    if not classified:
        return []
    title = cleaned(work.get("title"))
    picked = set(CURATED_TOPICS.get(normalized_doi(work.get("doi")), ()))
    if work.get("mlsysFocus"):
        picked.update(verified_topics(work))
    by_key, by_doi = curated()
    reviewed = by_doi.get(normalized_doi(work.get("doi"))) or by_key.get(work.get("key"), {})
    picked.update(reviewed.get("topics", ()))
    if work.get("key") == "conf/nips/DaoFERR22":
        picked.add("ai-codesign.tiling")
    session = session_topic(work)
    if session:
        picked.add(session)
    if "eda" in classified and qualified_dtco(work):
        picked.add("eda.dtco")
    for axis in classified:
        for topic, pattern in TOPIC_RULES.get(axis, ()):
            if topic == "ai-arch-opt.parallel-training" and not training_context(title):
                continue
            if pattern.search(title):
                picked.add(topic)
    return [
        topic
        for axis in AREAS
        if axis in classified
        for topic, _ in TOPIC_RULES[axis]
        if topic in picked
    ]
