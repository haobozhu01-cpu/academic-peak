"""Check title evidence against real bibliography records and constructed near misses."""

import re
import unittest

import ai_arch_opt
from focus import cleaned


def classify(title, **fields):
    return ai_arch_opt.classify_title({"title": title, **fields}, cleaned(title))


class AIArchitectureOptimizationTests(unittest.TestCase):
    def test_real_papers_cover_all_eight_topics(self):
        examples = {
            "attention-io": (
                "conf/nips/DaoFERR22",
                "FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness.",
            ),
            "kernels": (
                "conf/fpga/RathvaASM26",
                "FARE: A Fine-grained Pipelined Reconfigurable FlashAttention Kernel.",
            ),
            "inference-serving": (
                "conf/sosp/KwonLZ0ZY0ZS23",
                "Efficient Memory Management for Large Language Model Serving with PagedAttention.",
            ),
            "low-precision": (
                "conf/icml/XiaoLSWDH23",
                "SmoothQuant: Accurate and Efficient Post-Training Quantization for Large Language Models.",
            ),
            "sparse-mapping": (
                "conf/ics/YuFLLGC26",
                "DynSpAttn: Efficient Attention via Dual-Side Dynamic Sparsity on Sparse Tensor Cores.",
            ),
            "communication": (
                "conf/infocom/BaoPCW20",
                "Preemptive All-reduce Scheduling for Expediting Distributed DNN Training.",
            ),
            "parallel-training": (
                "conf/sosp/NarayananHPSDGG19",
                "PipeDream: generalized pipeline parallelism for DNN training.",
            ),
            "hardware-aware-search": (
                "conf/dac/LeeHH26",
                "Hardware-Aware Neural Architecture Search for Real-Time BEV-Based 3D Object Detection.",
            ),
        }
        self.assertEqual(set(ai_arch_opt.TOPICS), {"ai-arch-opt." + t for t in examples})
        for topic, (key, title) in examples.items():
            with self.subTest(topic=topic):
                self.assertTrue(classify(title, key=key))
                _, pattern = ai_arch_opt.TOPICS["ai-arch-opt." + topic]
                self.assertRegex(cleaned(title), re.compile(r"\b(?:" + pattern + r")\b", re.I))

    def test_execution_optimizations_need_no_new_chip(self):
        for title in (
            "Alpa: Automating Inter- and Intra-Operator Parallelism for Distributed Deep Learning.",
            "TVM: An Automated End-to-End Optimizing Compiler for Deep Learning.",
            "Orca: A Distributed Serving System for Transformer-Based Generative Models.",
            "ZeRO: memory optimizations toward training trillion parameter models.",
        ):
            with self.subTest(title=title):
                self.assertTrue(classify(title))

    def test_resource_and_ai_evidence_are_independent(self):
        for title in (
            "Attention Is All You Need.",
            "A Compact Neural Architecture for Accurate Image Classification.",
            "Neural Network Inference Evaluated on Modern GPUs.",
            "Pruning Neural Networks for Better Generalization.",
            "GPU Kernels for High-Performance Stencil Solvers.",
            "A Mixed-Precision SAR ADC in 28nm CMOS.",
            "A 3-Bit Flash ADC for Analog In-Memory Computing Deep Learning Accelerators.",
            "In-Memory Computing Circuit Implementation of Complex-Valued Hopfield Neural Network.",
            "Multiple Kernel Fusion Based Graph Convolutional Neural Network for Drug-Target Interactions Prediction.",
            "Memory Management for a Key-Value Cache in Distributed Databases.",
            "A Study of Memory Bandwidth in Planar Power Transformers.",
            "Estimating GPU Kernel Latency Using Machine Learning.",
            "Fuzzing Deep Learning Compilers with HirGen.",
            "A Gaussian Kernel for Deep Learning on GPUs.",
            "A Survey of Model Parallelism for Large Language Models.",
            "Hardware-Aware Neural Architecture Search: Survey and Taxonomy.",
            "Session 19 Overview: Kernel Fusion for Deep Neural Networks.",
        ):
            with self.subTest(title=title):
                self.assertIsNone(classify(title, venue="conf/isca"))
        title = "Pipeline Parallelism for DNN Training"
        self.assertIsNone(classify(title, type="editorial"))
        self.assertIsNone(classify(title, originalResearch=False))

    def test_systems_papers_need_evidence_beyond_the_venue(self):
        for title in (
            "AWQ: Activation-aware Weight Quantization for On-Device LLM Compression and Acceleration.",
            "Keyformer: KV Cache reduction through key tokens selection for Efficient Generative Inference.",
            "DistriFusion: Distributed Parallel Inference for High-Resolution Diffusion Models.",
            "JIT-Q: Just-in-time Quantization with Processing-In-Memory for Efficient ML Training.",
            "Lancet: Accelerating Mixture-of-Experts Training via Whole Graph Computation-Communication Overlapping.",
            "NEO: Saving GPU Memory Crisis with CPU Offloading for Online LLM Inference.",
        ):
            with self.subTest(title=title):
                self.assertTrue(classify(title, venue="conf/mlsys"))
                self.assertTrue(classify(title, venue="conf/asplos"))
        for title in (
            "CloudEval-YAML: A Practical Benchmark for Cloud Configuration Generation.",
            "Fine-Tuning Language Models Using Formal Methods Feedback: A Use Case in Autonomous Systems.",
            "Low-Latency Adaptive Networking for LoRa Sensors.",
        ):
            with self.subTest(title=title):
                self.assertIsNone(classify(title, venue="conf/mlsys"))

    def test_reviewed_exception_requires_both_identifier_and_title(self):
        title = "OPTQ: Accurate Quantization for Generative Pre-trained Transformers."
        reason = classify(title, key="conf/iclr/FrantarAHA23")
        self.assertIn("https://openreview.net/", reason)
        self.assertIsNone(classify(title, key="different"))
        self.assertIsNone(classify("OPTQ: A Classroom Exercise.", key="conf/iclr/FrantarAHA23"))

    def test_chiplet_pim_workload_mapping(self):
        examples = (
            ("McPAL: Scaling Unstructured Sparse Inference with Multi-Chiplet HBM-PIM Architecture for LLMs.",
             "sparse-mapping"),
            ("PIMoE: Towards Efficient MoE Transformer Deployment on NPU-PIM System through Throttle-Aware Task Offloading.",
             "inference-serving"),
        )
        for title, topic in examples:
            with self.subTest(title=title):
                self.assertTrue(classify(title))
                pattern = ai_arch_opt.TOPICS["ai-arch-opt." + topic][1]
                self.assertRegex(cleaned(title), re.compile(pattern, re.I))
        self.assertIsNone(classify("A Multi-Chiplet HBM-PIM Architecture."))
        self.assertIsNone(classify("Pruning LLMs for Sparse Inference."))


if __name__ == "__main__":
    unittest.main()
