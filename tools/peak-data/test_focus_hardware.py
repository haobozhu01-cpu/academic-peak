import unittest

from focus import classify, subtopics


class HardwareTitleTests(unittest.TestCase):
    def test_workload_with_an_explicit_hardware_implementation(self):
        cases = [
            ("An SRAM Compute-in-Memory Macro for Large Language Models", "journals/jssc", "ai-codesign", "ai-codesign.pim"),
            ("A Sparse Transformer Accelerator with Token Pruning", "conf/isscc", "ai-codesign", "ai-codesign.sparsity"),
            ("MoE Transformer Deployment on an NPU-PIM System", "conf/dac", "ai-codesign", "ai-codesign.pim"),
            ("Mixture-of-Expert Inference on a Chiplet System", "conf/dac", "ai-codesign", None),
            ("A Die-to-Die Interconnect with Replay for 3D Integration", "conf/iscas", "digital", "digital.noc"),
            ("A Wireless Through-Silicon Interconnect Module for 3-D Integration", "journals/jssc", "digital", None),
            ("A Single-Ended NRZ Transceiver for Memory Interfaces", "conf/isscc", "analog", "analog.serdes"),
            ("A Gaussian Splatting Processor for Real-Time SLAM Systems", "conf/micro", "robotics", "robotics.slam"),
        ]
        for title, venue, field, topic in cases:
            with self.subTest(title=title):
                work = {"title": title, "venue": venue}
                labels = classify(work)
                self.assertIn(field, labels)
                if topic:
                    self.assertIn(topic, subtopics(work, labels))

    def test_topic_alone_and_unrelated_meanings(self):
        cases = [
            ("Mixture-of-Expert Routing for Language Translation", "conf/acl", "ai-codesign"),
            ("A Solid-State Transformer Accelerator for Circuit Simulation", "journals/jssc", "ai-codesign"),
            ("A 1-Mbit SRAM Macro for Low-Power Data Retention", "journals/jssc", "ai-codesign"),
            ("Deploying an Enterprise Common Information Model", "conf/chi", "digital"),
            ("Wireline NRZ Transceiver Link Budgets for a Metropolitan Optical Network", "journals/tnsm", "analog"),
            ("A Benchmark of Visual SLAM Algorithms", "conf/micro", "robotics"),
            ("Reliability of Underfill Materials for 3-D Integration", "conf/isscc", "digital"),
            ("A Cooling Channel for the Active Interposer", "conf/iscas", "digital"),
        ]
        for title, venue, field in cases:
            with self.subTest(title=title):
                self.assertNotIn(field, classify({"title": title, "venue": venue}))


if __name__ == "__main__":
    unittest.main()
