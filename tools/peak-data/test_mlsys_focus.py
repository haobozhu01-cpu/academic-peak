import unittest

from focus import classify, subtopics
from mlsys_focus import annotate_mlsys

PAGE = 'https://proceedings.mlsys.org/paper_files/paper/2024/hash/054de805fcceb78a201f5e9d53c85908-Abstract-Conference.html'


class MLSysAbstractEvidence(unittest.TestCase):
    def setUp(self):
        self.work = {'venue':'conf/mlsys','year':2024,'title':'Execution Plans for Neural Networks'}

    def test_method_links_to_publisher_without_copying_the_abstract(self):
        abstract = 'Our compiler fuses CUDA kernels for neural networks on GPUs.'
        annotate_mlsys(self.work, abstract, PAGE)
        areas = classify(self.work)
        self.assertIn('ai-arch-opt', areas)
        self.assertIn(PAGE, areas['ai-arch-opt'])
        self.assertIn('ai-arch-opt.kernels', subtopics(self.work, areas))
        self.assertNotIn(abstract, str(self.work))

    def test_excludes_background_and_mismatched_sources(self):
        annotate_mlsys(self.work, 'Prior work implements CUDA kernels for neural networks on GPUs. We analyze fairness.', PAGE)
        self.assertNotIn('mlsysFocus', self.work)
        for url in [PAGE.replace('/2024/', '/2023/'), PAGE.replace('proceedings.mlsys.org','example.org')]:
            annotate_mlsys(self.work, 'We implement CUDA kernels for neural networks on GPUs.', url)
            self.assertNotIn('mlsysFocus', self.work)

    def test_inference_parallelism_keeps_serving_topics_and_clears_old_training_tag(self):
        papers = [
            ('RaidServe: High-performance Resilient Serving',
             'We design fault-tolerant TP serving for language models on GPUs. Tensor parallelism enables inference on GPUs.'),
            ('TokenWeave: Efficient Compute-Communication Overlap for Distributed LLM Inference',
             'We optimize distributed inference on GPUs using tensor parallelism for language models.'),
            ('Optimizing Deployment Configurations for LLM Inference',
             'We use data parallelism and continuous batching for LLM inference on GPUs.'),
            ('Tensor Parallelism for Training-Free LLM Inference',
             'We implement continuous batching on GPUs with tensor parallelism for training-free inference.'),
        ]
        for title, abstract in papers:
            with self.subTest(title=title):
                work = dict(self.work, title=title, mlsysFocus={'url': PAGE, 'matches': {'parallel-training': 'tensor parallelism'}})
                annotate_mlsys(work, abstract, PAGE)
                topics = subtopics(work, classify(work))
                self.assertIn('ai-arch-opt.inference-serving', topics)
                self.assertNotIn('ai-arch-opt.parallel-training', topics)

    def test_training_with_explicit_parallel_implementation_still_counts(self):
        work = dict(self.work, title='GPU Execution for Language Models')
        abstract = 'We implement tensor parallelism for training language models across GPUs.'
        annotate_mlsys(work, abstract, PAGE)
        self.assertIn('ai-arch-opt.parallel-training', subtopics(work, classify(work)))
