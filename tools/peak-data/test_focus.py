"""Behavioral checks for the five paper-level browsing labels."""

import unittest
from focus import AREAS, SUBTOPIC_PATTERNS, classify, subtopics


class FocusTests(unittest.TestCase):
    def test_titles_and_specialty_sources(self):
        examples = [
            (
                "A 7-nm SAR ADC for low-power readout",
                "journals/jssc",
                "analog",
                "analog.adc",
            ),
            (
                "An asynchronous FIFO for clock-domain crossings",
                "conf/isca",
                "digital",
                "digital.cdc",
            ),
            ("Timing closure in chip physical design", "conf/dac", "eda", "eda.sta"),
            (
                "Hardware-aware quantization of neural networks",
                "conf/nips",
                "ai-codesign",
                "ai-codesign.quantization",
            ),
            (
                "An FPGA implementation of visual SLAM for robots",
                "conf/icra",
                "robotics",
                "robotics.slam",
            ),
            ("An adaptive graph heuristic", "conf/iccad", "eda", None),
        ]
        for title, venue, axis, topic in examples:
            with self.subTest(title=title):
                w = dict(title=title, venue=venue)
                out = classify(w)
                self.assertIn(axis, out)
                self.assertTrue(out[axis])
                if topic:
                    self.assertIn(topic, subtopics(w, out))

    def test_negatives(self):
        for title, venue, tag in [
            ("ADC drug conjugates for cancer", "journals/bioinformatics", "analog"),
            ("Learning digital skills in school", "conf/chi", "digital"),
            ("Secure routing in mobile sensor networks", "conf/dac", "eda"),
            (
                "A neural network for lung disease classification",
                "conf/nips",
                "ai-codesign",
            ),
            ("Fast visual SLAM for robots", "conf/icra", "robotics"),
            ("Graph search for optimal navigation", "conf/icra", "robotics"),
            ("GPU rendering of textile surfaces", "conf/cvpr", "ai-codesign"),
            (
                "A robotic platform for organ-on-chip systems",
                "journals/jssc",
                "robotics",
            ),
        ]:
            with self.subTest(title=title):
                self.assertNotIn(tag, classify(dict(title=title, venue=venue)))

    def test_session_scope(self):
        w = dict(
            title="A 0.1-pJ implementation",
            venue="conf/isscc",
            section="High-Resolution ADCs",
            sectionUrl="https://www.isscc.org/s/2020-Press-Kit.pdf",
        )
        self.assertIn("analog.adc", subtopics(w, classify(w)))
        for edit in [
            {"section": "Continuous-Time ADCs and DACs"},
            {"sectionUrl": "https://example.com/"},
            {"venue": "conf/icra"},
        ]:
            changed = {**w, **edit}
            self.assertNotIn("analog.adc", subtopics(changed, classify(changed)))

    def test_reviewed_work_and_restricted_dtco(self):
        nav = dict(doi="https://doi.org/10.1109/JSSC.2018.2886342", title="Navion")
        self.assertEqual(set(classify(nav)), {"robotics", "digital"})
        self.assertNotIn("robotics.slam", subtopics(nav, classify(nav)))
        self.assertIn("robotics.sensor", subtopics(nav, classify(nav)))
        dtco = dict(
            title="A CFET experiment",
            doi="10.1109/example",
            venue="special/iedm-dtco",
            originalResearch=True,
            researchSource="https://ieee-iedm.org/program",
            abstractSource="https://example.org/doi",
            abstractDoi="10.1109/example",
        )
        self.assertIn("eda.dtco", subtopics(dtco, classify(dtco)))
        inconsistent = {**dtco, "abstractDoi": "10.1109/another"}
        self.assertNotIn("eda", classify(inconsistent))

    def test_every_fine_topic_has_positive_and_negative_evidence(self):
        phrases = {
            "analog": [
                "operational amplifier",
                "SAR ADC",
                "current-steering DAC",
                "phase-locked loop",
                "a high-speed SerDes",
                "RF transceiver",
                "low-dropout regulators",
                "bandgap voltage reference",
            ],
            "digital": [
                "RTL microarchitecture",
                "SoC subsystem",
                "network-on-chip",
                "RISC-V",
                "DRAM controller",
                "reset-domain crossing",
                "power gating",
                "boundary scan",
            ],
            "eda": [
                "logic synthesis",
                "formal equivalence checking",
                "macro placement",
                "clock tree synthesis",
                "static timing analysis",
                "power delivery network",
                "design rule checking",
                "design technology co-optimization",
            ],
            "ai-codesign": [
                "mixed precision",
                "structured pruning",
                "systolic array",
                "tiling",
                "operator fusion",
                "compute-in-memory",
                "hardware-aware neural architecture search",
                "KV cache",
            ],
            "robotics": [
                "sensor fusion",
                "closed-loop motion control",
                "simultaneous localization and mapping",
                "trajectory optimization",
                "object tracking",
                "system-on-chip",
                "actuator interfaces",
                "functional safety",
            ],
        }
        for axis, examples in phrases.items():
            ids = [topic for topic in SUBTOPIC_PATTERNS if topic.startswith(axis + ".")]
            self.assertEqual(len(examples), len(ids))
            for topic, title in zip(ids, examples):
                with self.subTest(topic=topic):
                    parent = {axis: "已核验"}
                    self.assertIn(topic, subtopics({"title": title}, parent))
                    self.assertNotIn(
                        topic,
                        subtopics(
                            {"title": "Comparative analysis of survey responses"},
                            parent,
                        ),
                    )
                    self.assertNotIn(topic, subtopics({"title": title}, {}))

    def test_parent_gate_and_count(self):
        self.assertEqual(
            list(
                sorted(
                    {
                        axis: sum(i.startswith(axis + ".") for i in SUBTOPIC_PATTERNS)
                        for axis in AREAS
                    }.values()
                )
            ),
            [8] * len(AREAS),
        )
        self.assertEqual(subtopics(dict(title="A processor for robot SLAM"), {}), [])
        self.assertNotIn(
            "robotics.slam",
            subtopics(dict(title="An SoC for robot SLAM"), {"digital": "test"}),
        )


if __name__ == "__main__":
    unittest.main()
