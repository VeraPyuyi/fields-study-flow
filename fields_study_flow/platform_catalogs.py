"""Curated policy-compliant platform catalogs, adapter mode registry, and canonical URL parsers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit, urlunsplit

from fields_study_flow.concepts import ALIASES, tokenize
from fields_study_flow.models import Resource
from fields_study_flow.prerequisites import GRAPH
from fields_study_flow.sources import ADAPTER_MODES
from fields_study_flow.url_safety import normalized_public_host, validate_public_https_url

_SAFE_SLUG_RE = re.compile(r"(?!\.\.?$)[A-Za-z0-9._-]{1,128}")
_MIT_COURSE_SLUG_RE = re.compile(r"(?!\.\.?$)[A-Za-z0-9._:+=-]{1,160}")
_KNOWN_CONCEPTS = frozenset(GRAPH) | frozenset(ALIASES)


def _is_safe_slug(value: str) -> bool:
    return isinstance(value, str) and bool(_SAFE_SLUG_RE.fullmatch(value))


def _is_mit_course_slug(value: str) -> bool:
    return isinstance(value, str) and bool(_MIT_COURSE_SLUG_RE.fullmatch(value))


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    item_id: str
    title: str
    url: str
    source: str
    type: str
    language: str
    difficulty: str
    concepts: tuple[str, ...]
    keywords: tuple[str, ...]
    estimated_time: str
    trust_score: float
    license_or_access_note: str
    has_curriculum: bool = True
    has_exercises: bool = False
    has_notebooks: bool = False


PLATFORM_CATALOGS: dict[str, tuple[CatalogEntry, ...]] = {
    "youtube": (
        CatalogEntry(
            item_id="youtube:kCc8FmEb1nY",
            title="Let's build GPT: from scratch, in code, spelled out (Andrej Karpathy)",
            url="https://www.youtube.com/watch?v=kCc8FmEb1nY",
            source="youtube",
            type="video",
            language="en",
            difficulty="intermediate",
            concepts=("transformer", "attention", "llm", "deep learning", "nlp", "python"),
            keywords=("transformer", "attention", "llm", "deep learning", "nlp", "python"),
            estimated_time="4h",
            trust_score=0.91,
            license_or_access_note="YouTube official video link; watch on platform, do not download videos.",
            has_notebooks=True,
        ),
        CatalogEntry(
            item_id="youtube:PLZHQObOWTQDPD3MizzM2xVFitgF8hE_ab",
            title="Essence of Linear Algebra (3Blue1Brown)",
            url="https://www.youtube.com/playlist?list=PLZHQObOWTQDPD3MizzM2xVFitgF8hE_ab",
            source="youtube",
            type="video",
            language="en",
            difficulty="beginner",
            concepts=("linear algebra", "math"),
            keywords=("linear algebra", "math"),
            estimated_time="5h",
            trust_score=0.93,
            license_or_access_note="YouTube official playlist link; watch on platform, do not download videos.",
        ),
        CatalogEntry(
            item_id="youtube:PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi",
            title="Neural Networks Series (3Blue1Brown)",
            url="https://www.youtube.com/playlist?list=PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi",
            source="youtube",
            type="video",
            language="en",
            difficulty="beginner",
            concepts=("deep learning", "transformer", "attention", "llm"),
            keywords=("deep learning", "transformer", "attention", "llm"),
            estimated_time="4h",
            trust_score=0.92,
            license_or_access_note="YouTube official playlist link; watch on platform, do not download videos.",
        ),
        CatalogEntry(
            item_id="youtube:PLoROMvodv4rMiGQp3WXShtMGgzqpfVfbU",
            title="Stanford CS229: Machine Learning Full Course Lectures",
            url="https://www.youtube.com/playlist?list=PLoROMvodv4rMiGQp3WXShtMGgzqpfVfbU",
            source="youtube",
            type="video",
            language="en",
            difficulty="intermediate",
            concepts=("machine learning", "probability", "math", "regression"),
            keywords=("machine learning", "probability", "math", "regression"),
            estimated_time="20h",
            trust_score=0.92,
            license_or_access_note="YouTube official lecture playlist; watch on platform, do not download videos.",
        ),
        CatalogEntry(
            item_id="youtube:playlist:PLSE8ODhjZXjZaHA6QcxDfJ0SIWBzQFKEG",
            title="CMU 15-445/645: Intro to Database Systems (Official Lecture Playlist)",
            url="https://www.youtube.com/playlist?list=PLSE8ODhjZXjZaHA6QcxDfJ0SIWBzQFKEG",
            source="youtube",
            type="video",
            language="en",
            difficulty="intermediate",
            concepts=("database", "transaction"),
            keywords=("database", "transaction"),
            estimated_time="25h",
            trust_score=0.92,
            license_or_access_note="YouTube official lecture playlist; watch on platform, do not download videos.",
        ),
    ),
    "kaggle": (
        CatalogEntry(
            item_id="kaggle:learn:python",
            title="Kaggle Learn: Python",
            url="https://www.kaggle.com/learn/python",
            source="kaggle",
            type="practice",
            language="en",
            difficulty="beginner",
            concepts=("python",),
            keywords=("python",),
            estimated_time="5h",
            trust_score=0.82,
            license_or_access_note="Kaggle official micro-course link; complete exercises on platform.",
            has_exercises=True,
            has_notebooks=True,
        ),
        CatalogEntry(
            item_id="kaggle:learn:intro-to-machine-learning",
            title="Kaggle Learn: Intro to Machine Learning",
            url="https://www.kaggle.com/learn/intro-to-machine-learning",
            source="kaggle",
            type="practice",
            language="en",
            difficulty="beginner",
            concepts=("machine learning", "regression", "python"),
            keywords=("machine learning", "regression", "python"),
            estimated_time="4h",
            trust_score=0.83,
            license_or_access_note="Kaggle official micro-course link; complete exercises on platform.",
            has_exercises=True,
            has_notebooks=True,
        ),
        CatalogEntry(
            item_id="kaggle:learn:intro-to-deep-learning",
            title="Kaggle Learn: Intro to Deep Learning",
            url="https://www.kaggle.com/learn/intro-to-deep-learning",
            source="kaggle",
            type="practice",
            language="en",
            difficulty="intermediate",
            concepts=("deep learning", "python"),
            keywords=("deep learning", "python"),
            estimated_time="5h",
            trust_score=0.83,
            license_or_access_note="Kaggle official micro-course link; complete exercises on platform.",
            has_exercises=True,
            has_notebooks=True,
        ),
        CatalogEntry(
            item_id="kaggle:learn:computer-vision",
            title="Kaggle Learn: Computer Vision",
            url="https://www.kaggle.com/learn/computer-vision",
            source="kaggle",
            type="practice",
            language="en",
            difficulty="intermediate",
            concepts=("cnn", "yolo", "deep learning"),
            keywords=("cnn", "yolo", "deep learning"),
            estimated_time="5h",
            trust_score=0.83,
            license_or_access_note="Kaggle official micro-course link; complete exercises on platform.",
            has_exercises=True,
            has_notebooks=True,
        ),
        CatalogEntry(
            item_id="kaggle:datasets:Cornell-University/arxiv",
            title="arXiv Scientific Research Papers Dataset (NLP & ML Metadata)",
            url="https://www.kaggle.com/datasets/Cornell-University/arxiv",
            source="kaggle",
            type="practice",
            language="en",
            difficulty="intermediate",
            concepts=("nlp", "transformer", "llm", "machine learning"),
            keywords=("nlp", "transformer", "llm", "machine learning"),
            estimated_time="6h",
            trust_score=0.8,
            license_or_access_note="Kaggle official dataset page; respect dataset license and platform terms.",
            has_notebooks=True,
        ),
    ),
    "bilibili": (
        CatalogEntry(
            item_id="bilibili:BV1if4y147hS",
            title="动手学深度学习 PyTorch 版（李沐）",
            url="https://www.bilibili.com/video/BV1if4y147hS",
            source="bilibili",
            type="video",
            language="zh-CN",
            difficulty="beginner",
            concepts=("deep learning", "machine learning", "cnn", "transformer", "python"),
            keywords=("deep learning", "machine learning", "cnn", "transformer", "python"),
            estimated_time="24h",
            trust_score=0.86,
            license_or_access_note="Bilibili official video link; watch on platform, do not download videos or scrape.",
        ),
        CatalogEntry(
            item_id="bilibili:BV1pu411o7BE",
            title="Transformer 论文逐段精读【论文精读】（李沐）",
            url="https://www.bilibili.com/video/BV1pu411o7BE",
            source="bilibili",
            type="video",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("transformer", "attention", "llm", "nlp"),
            keywords=("transformer", "attention", "llm", "nlp"),
            estimated_time="2h",
            trust_score=0.88,
            license_or_access_note="Bilibili official video link; watch on platform, do not download videos or scrape.",
        ),
        CatalogEntry(
            item_id="bilibili:BV1b541197HX",
            title="扩散模型 DDPM 论文精读（跟李沐学AI / Bilibili）",
            url="https://www.bilibili.com/video/BV1b541197HX",
            source="bilibili",
            type="video",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("diffusion", "deep learning"),
            keywords=("diffusion", "deep learning"),
            estimated_time="3h",
            trust_score=0.84,
            license_or_access_note="Bilibili official video link; watch on platform, do not download videos or scrape.",
        ),
        CatalogEntry(
            item_id="bilibili:BV1aE411o7qd",
            title="机器学习白板推导系列课程",
            url="https://www.bilibili.com/video/BV1aE411o7qd",
            source="bilibili",
            type="video",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("machine learning", "probability", "linear algebra", "math", "regression"),
            keywords=("machine learning", "probability", "linear algebra", "math", "regression"),
            estimated_time="20h",
            trust_score=0.83,
            license_or_access_note="Bilibili official video link; watch on platform, do not download videos or scrape.",
        ),
    ),
    "zhihu": (
        CatalogEntry(
            item_id="zhihu:p:338817680",
            title="Transformer 模型架构与自注意力机制详解（知乎专栏）",
            url="https://zhuanlan.zhihu.com/p/338817680",
            source="zhihu",
            type="article",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("transformer", "attention", "llm", "nlp"),
            keywords=("transformer", "attention", "llm", "nlp"),
            estimated_time="2h",
            trust_score=0.72,
            license_or_access_note="Zhihu public column link; summarize and link only, do not bulk scrape or bypass login.",
        ),
        CatalogEntry(
            item_id="zhihu:p:525106459",
            title="扩散模型（Diffusion Models）数学原理与推导梳理（知乎专栏）",
            url="https://zhuanlan.zhihu.com/p/525106459",
            source="zhihu",
            type="article",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("diffusion", "probability", "deep learning"),
            keywords=("diffusion", "probability", "deep learning"),
            estimated_time="2h",
            trust_score=0.72,
            license_or_access_note="Zhihu public column link; summarize and link only, do not bulk scrape or bypass login.",
        ),
        CatalogEntry(
            item_id="zhihu:p:512327050",
            title="影响 PPO 算法性能的 10 个关键技巧（知乎专栏）",
            url="https://zhuanlan.zhihu.com/p/512327050",
            source="zhihu",
            type="article",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("reinforcement learning", "ppo"),
            keywords=("reinforcement learning", "ppo"),
            estimated_time="2h",
            trust_score=0.71,
            license_or_access_note="Zhihu public column link; summarize and link only, do not bulk scrape or bypass login.",
        ),
    ),
    "google-mlcc": (
        CatalogEntry(
            item_id="google-mlcc:linear-regression",
            title="Google ML Crash Course: Linear Regression",
            url="https://developers.google.com/machine-learning/crash-course/linear-regression",
            source="google-mlcc",
            type="course",
            language="en",
            difficulty="beginner",
            concepts=("machine learning", "regression", "math", "python"),
            keywords=("machine learning", "regression", "math", "python"),
            estimated_time="4h",
            trust_score=0.9,
            license_or_access_note="Google Machine Learning Crash Course official page; recommend by link only.",
            has_exercises=True,
        ),
        CatalogEntry(
            item_id="google-mlcc:neural-networks",
            title="Google ML Crash Course: Neural Networks",
            url="https://developers.google.com/machine-learning/crash-course/neural-networks",
            source="google-mlcc",
            type="course",
            language="en",
            difficulty="beginner",
            concepts=("deep learning", "machine learning"),
            keywords=("deep learning", "machine learning"),
            estimated_time="5h",
            trust_score=0.9,
            license_or_access_note="Google Machine Learning Crash Course official page; recommend by link only.",
            has_exercises=True,
        ),
        CatalogEntry(
            item_id="google-mlcc:llm",
            title="Google ML Crash Course: Large Language Models & Transformers",
            url="https://developers.google.com/machine-learning/crash-course/llm",
            source="google-mlcc",
            type="course",
            language="en",
            difficulty="intermediate",
            concepts=("llm", "transformer", "attention", "deep learning", "nlp"),
            keywords=("llm", "transformer", "attention", "deep learning", "nlp"),
            estimated_time="3h",
            trust_score=0.9,
            license_or_access_note="Google Machine Learning Crash Course official page; recommend by link only.",
            has_exercises=True,
        ),
    ),
    "fast-ai": (
        CatalogEntry(
            item_id="fast-ai:part1",
            title="Practical Deep Learning for Coders (fast.ai Part 1)",
            url="https://course.fast.ai/",
            source="fast-ai",
            type="course",
            language="en",
            difficulty="beginner",
            concepts=("deep learning", "machine learning", "cnn", "transformer", "nlp", "python"),
            keywords=("deep learning", "machine learning", "cnn", "transformer", "nlp", "python"),
            estimated_time="25h",
            trust_score=0.89,
            license_or_access_note="Official fast.ai course page; recommend by link only.",
            has_notebooks=True,
            has_exercises=True,
        ),
        CatalogEntry(
            item_id="fast-ai:part2-diffusion",
            title="From Deep Learning Foundations to Stable Diffusion (fast.ai Part 2)",
            url="https://course.fast.ai/Lessons/part2.html",
            source="fast-ai",
            type="course",
            language="en",
            difficulty="advanced",
            concepts=("diffusion", "deep learning", "python"),
            keywords=("diffusion", "deep learning", "python"),
            estimated_time="25h",
            trust_score=0.9,
            license_or_access_note="Official fast.ai Part 2 course page; recommend by link only.",
            has_notebooks=True,
        ),
    ),
    "deep-learning-ai": (
        CatalogEntry(
            item_id="deep-learning-ai:courses:machine-learning-specialization",
            title="Machine Learning Specialization (DeepLearning.AI)",
            url="https://www.deeplearning.ai/courses/machine-learning-specialization/",
            source="deep-learning-ai",
            type="course",
            language="en",
            difficulty="beginner",
            concepts=("machine learning", "regression", "math", "python"),
            keywords=("machine learning", "regression", "math", "python"),
            estimated_time="30h",
            trust_score=0.88,
            license_or_access_note="DeepLearning.AI public course landing page; link only.",
        ),
        CatalogEntry(
            item_id="deep-learning-ai:courses:deep-learning-specialization",
            title="Deep Learning Specialization (DeepLearning.AI)",
            url="https://www.deeplearning.ai/courses/deep-learning-specialization/",
            source="deep-learning-ai",
            type="course",
            language="en",
            difficulty="intermediate",
            concepts=("deep learning", "cnn", "yolo", "transformer", "attention"),
            keywords=("deep learning", "cnn", "yolo", "transformer", "attention"),
            estimated_time="35h",
            trust_score=0.89,
            license_or_access_note="DeepLearning.AI public course landing page; link only.",
        ),
        CatalogEntry(
            item_id="deep-learning-ai:short-courses:how-diffusion-models-work",
            title="How Diffusion Models Work (DeepLearning.AI Short Course)",
            url="https://www.deeplearning.ai/short-courses/how-diffusion-models-work/",
            source="deep-learning-ai",
            type="course",
            language="en",
            difficulty="intermediate",
            concepts=("diffusion", "deep learning"),
            keywords=("diffusion", "deep learning"),
            estimated_time="2h",
            trust_score=0.88,
            license_or_access_note="DeepLearning.AI public short-course page; link only.",
        ),
        CatalogEntry(
            item_id="deep-learning-ai:short-courses:attention-in-transformers",
            title="Attention in Transformers: Concepts and Code in PyTorch (DeepLearning.AI)",
            url="https://www.deeplearning.ai/short-courses/attention-in-transformers-concepts-and-code-in-pytorch/",
            source="deep-learning-ai",
            type="course",
            language="en",
            difficulty="intermediate",
            concepts=("transformer", "attention", "llm", "deep learning", "nlp"),
            keywords=("transformer", "attention", "llm", "deep learning", "nlp"),
            estimated_time="2h",
            trust_score=0.88,
            license_or_access_note="DeepLearning.AI public short-course page; link only.",
        ),
    ),
    "coursera": (
        CatalogEntry(
            item_id="coursera:specializations:machine-learning-introduction",
            title="Machine Learning Specialization (Coursera / Stanford & DeepLearning.AI)",
            url="https://www.coursera.org/specializations/machine-learning-introduction",
            source="coursera",
            type="course",
            language="en",
            difficulty="beginner",
            concepts=("machine learning", "regression", "python", "math"),
            keywords=("machine learning", "regression", "python", "math"),
            estimated_time="30h",
            trust_score=0.85,
            license_or_access_note="Coursera public landing page only; do not bypass login or access paywalled content.",
        ),
        CatalogEntry(
            item_id="coursera:specializations:deep-learning",
            title="Deep Learning Specialization (Coursera)",
            url="https://www.coursera.org/specializations/deep-learning",
            source="coursera",
            type="course",
            language="en",
            difficulty="intermediate",
            concepts=("deep learning", "cnn", "transformer", "attention"),
            keywords=("deep learning", "cnn", "transformer", "attention"),
            estimated_time="35h",
            trust_score=0.85,
            license_or_access_note="Coursera public landing page only; do not bypass login or access paywalled content.",
        ),
        CatalogEntry(
            item_id="coursera:learn:generative-ai-with-llms",
            title="Generative AI with Large Language Models (Coursera)",
            url="https://www.coursera.org/learn/generative-ai-with-llms",
            source="coursera",
            type="course",
            language="en",
            difficulty="intermediate",
            concepts=("llm", "transformer", "deep learning", "nlp"),
            keywords=("llm", "transformer", "deep learning", "nlp"),
            estimated_time="16h",
            trust_score=0.85,
            license_or_access_note="Coursera public landing page only; do not bypass login or access paywalled content.",
        ),
    ),
    "xuetangx": (
        CatalogEntry(
            item_id="xuetangx:THU08091000267",
            title="操作系统（清华大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/THU08091000267",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("operating systems",),
            keywords=("operating systems",),
            estimated_time="18h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="xuetangx:THU08091000384",
            title="数据结构（上）（清华大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/THU08091000384",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("data structures", "algorithms"),
            keywords=("data structures", "algorithms"),
            estimated_time="24h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="xuetangx:swun08091008031",
            title="Python 语言程序设计（学堂在线）",
            url="https://www.xuetangx.com/course/swun08091008031",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="beginner",
            concepts=("python",),
            keywords=("python",),
            estimated_time="18h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="xuetangx:whu08090224jqxx",
            title="机器学习与模式识别（武汉大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/whu08090224jqxx",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("machine learning", "deep learning", "reinforcement learning", "regression", "cnn", "nlp", "python"),
            keywords=("machine learning", "deep learning", "reinforcement learning", "regression", "cnn", "nlp", "python"),
            estimated_time="24h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="xuetangx:DP08091003375",
            title="深度学习训练营（清华大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/DP08091003375",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("deep learning", "cnn", "nlp", "python"),
            keywords=("deep learning", "cnn", "nlp", "python"),
            estimated_time="24h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="xuetangx:bit07011006296",
            title="线性代数（北京理工大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/bit07011006296",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="beginner",
            concepts=("linear algebra", "math"),
            keywords=("linear algebra", "math"),
            estimated_time="20h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="xuetangx:THU07011000299",
            title="概率论与数理统计（清华大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/THU07011000299",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="beginner",
            concepts=("probability", "math", "regression"),
            keywords=("probability", "math", "regression"),
            estimated_time="20h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="xuetangx:BVaS34xRPZY",
            title="大模型：理论与架构（学堂在线）",
            url="https://www.xuetangx.com/course/BVaS34xRPZY",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("transformer", "attention", "llm", "deep learning"),
            keywords=("transformer", "attention", "llm", "deep learning"),
            estimated_time="16h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
        ),
    ),
    "icourse163": (
        CatalogEntry(
            item_id="icourse163:BIT-268001",
            title="Python 语言程序设计（北京理工大学 / 中国大学 MOOC）",
            url="https://www.icourse163.org/course/BIT-268001",
            source="icourse163",
            type="course",
            language="zh-CN",
            difficulty="beginner",
            concepts=("python",),
            keywords=("python",),
            estimated_time="18h",
            trust_score=0.85,
            license_or_access_note="中国大学 MOOC public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="icourse163:ZJU-1206573810",
            title="机器学习（浙江大学 / 中国大学 MOOC）",
            url="https://www.icourse163.org/course/ZJU-1206573810",
            source="icourse163",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("machine learning", "deep learning", "reinforcement learning"),
            keywords=("machine learning", "deep learning", "reinforcement learning"),
            estimated_time="24h",
            trust_score=0.84,
            license_or_access_note="中国大学 MOOC public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="icourse163:TONGJI-481001",
            title="线性代数（同济大学 / 中国大学 MOOC）",
            url="https://www.icourse163.org/course/TONGJI-481001",
            source="icourse163",
            type="course",
            language="zh-CN",
            difficulty="beginner",
            concepts=("linear algebra", "math"),
            keywords=("linear algebra", "math"),
            estimated_time="20h",
            trust_score=0.85,
            license_or_access_note="中国大学 MOOC public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="icourse163:TONGJI-481002",
            title="概率论与数理统计（同济大学 / 中国大学 MOOC）",
            url="https://www.icourse163.org/course/TONGJI-481002",
            source="icourse163",
            type="course",
            language="zh-CN",
            difficulty="beginner",
            concepts=("probability", "math", "regression"),
            keywords=("probability", "math", "regression"),
            estimated_time="20h",
            trust_score=0.85,
            license_or_access_note="中国大学 MOOC public course page; recommend by link only, do not bypass login.",
        ),
        CatalogEntry(
            item_id="icourse163:HIT-1206320802",
            title="深度学习基础（哈尔滨工业大学 / 中国大学 MOOC）",
            url="https://www.icourse163.org/course/HIT-1206320802",
            source="icourse163",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=("deep learning", "cnn", "transformer", "attention", "llm", "nlp", "python"),
            keywords=("deep learning", "cnn", "transformer", "attention", "llm", "nlp", "python"),
            estimated_time="24h",
            trust_score=0.85,
            license_or_access_note="中国大学 MOOC public course page; recommend by link only, do not bypass login.",
        ),
    ),
}

_KNOWN_TOPIC_VOCAB: set[str] = {
    concept
    for entries in PLATFORM_CATALOGS.values()
    for entry in entries
    for concept in (*entry.concepts, *entry.keywords)
}


def _extract_query_topics(query: str) -> set[str]:
    return tokenize(query) & _KNOWN_TOPIC_VOCAB


def _entry_to_resource_dict(entry: CatalogEntry, retrieval_mode: str = "catalog") -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    return Resource(
        title=entry.title,
        url=entry.url,
        source=entry.source,
        type=entry.type,
        language=entry.language,
        difficulty=entry.difficulty,
        concepts=list(entry.concepts),
        estimated_time=entry.estimated_time,
        trust_score=entry.trust_score,
        license_or_access_note=entry.license_or_access_note,
        metadata={
            "id": entry.item_id,
            "retrieved_at": now,
            "source": entry.source,
            "retrieval_mode": retrieval_mode,
            "has_curriculum": entry.has_curriculum,
            "has_exercises": entry.has_exercises,
            "has_notebooks": entry.has_notebooks,
            "access_policy": {"action": "link", "bypass_login": False},
        },
    ).to_dict()


def search_platform_catalog(source_id: str, query: str, limit: int = 10) -> list[dict[str, Any]]:
    if not isinstance(query, str) or not query.strip():
        return []
    entries = PLATFORM_CATALOGS.get(source_id, ())
    if not entries:
        return []
    topics = _extract_query_topics(query)
    if not topics:
        return []
    scored: list[tuple[int, int, CatalogEntry]] = []
    for index, entry in enumerate(entries):
        entry_topics = set(entry.concepts) | set(entry.keywords)
        overlap = len(topics & entry_topics)
        if overlap > 0:
            scored.append((overlap, -index, entry))
    scored.sort(reverse=True)
    return [_entry_to_resource_dict(entry, retrieval_mode="catalog") for _, _, entry in scored[: max(1, limit)]]


def _humanize_slug(slug: str) -> str:
    cleaned = slug.strip("/").split("/")[-1]
    if cleaned.lower().startswith("course-v1:"):
        cleaned = cleaned.split(":", 1)[1]
    cleaned = re.sub(r"\.(?:html?|pdf)$", "", cleaned, flags=re.IGNORECASE)
    words = [part for part in re.split(r"[-_+]+", cleaned) if part]
    return " ".join(words) if words else slug


def _normalize_catalog_url(url: str) -> str:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") if parts.path != "/" else "/"
    if not path:
        path = "/"
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def _lookup_catalog_entry(source_id: str, canonical_url: str, item_id: str) -> CatalogEntry | None:
    normalized = _normalize_catalog_url(canonical_url)
    for entry in PLATFORM_CATALOGS.get(source_id, ()):
        if entry.item_id == item_id or _normalize_catalog_url(entry.url) == normalized:
            return entry
    return None


def _degraded_url_resource(
    *,
    title: str,
    url: str,
    source: str,
    res_type: str,
    language: str,
    difficulty: str,
    concepts: list[str],
    item_id: str,
    now: str,
    license_note: str,
    degraded_reason: str,
    next_action: str,
    extra_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "id": item_id,
        "retrieved_at": now,
        "source": source,
        "retrieval_mode": "degraded",
        "degraded": degraded_reason,
        "next_action": next_action,
        "access_policy": {"action": "link", "bypass_login": False},
    }
    if extra_metadata:
        metadata.update(extra_metadata)
    return Resource(
        title=title,
        url=url,
        source=source,
        type=res_type,
        language=language,
        difficulty=difficulty,
        concepts=concepts,
        trust_score=0.55,
        license_or_access_note=license_note,
        metadata=metadata,
    ).to_dict()


def ingest_platform_url(url: str) -> dict[str, Any]:
    parsed = validate_public_https_url(url)
    host = normalized_public_host(url)

    now = datetime.now(timezone.utc).isoformat()
    path = parsed.path.strip("/")
    parts = [part for part in path.split("/") if part]

    # 1. Papers with Code canonical URL metadata (avoids retired 302 upstream)
    if host in {"paperswithcode.com", "www.paperswithcode.com"}:
        if len(parts) == 2 and parts[0] in {"paper", "task", "method", "dataset"} and _is_safe_slug(parts[1]):
            kind, slug = parts
            title = _humanize_slug(slug)
            concepts = sorted(_KNOWN_CONCEPTS & tokenize(title))
            canonical = f"https://paperswithcode.com/{kind}/{slug}"
            item_id = f"papers-with-code:{kind}:{slug}" if kind != "paper" else f"papers-with-code:{slug}"
            extra = {"target_paper": True} if kind == "paper" else None
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="papers-with-code",
                res_type="paper" if kind == "paper" else "practice",
                language="en",
                difficulty="advanced" if kind == "paper" else "intermediate",
                concepts=concepts,
                item_id=item_id,
                now=now,
                license_note="Papers with Code public page; link only and check code license before reuse.",
                degraded_reason="Papers with Code legacy domain redirects without live metadata; parsed URL slug locally.",
                next_action="Use an arXiv or Hugging Face Papers URL for verified metadata, or supply title and concepts manually.",
                extra_metadata=extra,
            )
        raise ValueError("unsupported Papers with Code URL path")

    # 2. MIT OpenCourseWare & Open Learning Library course URLs
    if host in {"ocw.mit.edu", "www.ocw.mit.edu", "openlearninglibrary.mit.edu"}:
        if len(parts) >= 2 and parts[0] == "courses" and _is_mit_course_slug(parts[1]) and all(_is_safe_slug(p) for p in parts[2:]):
            slug = parts[1]
            canonical_host = "openlearninglibrary.mit.edu" if host == "openlearninglibrary.mit.edu" else "ocw.mit.edu"
            sub = ("/" + "/".join(parts[2:])) if len(parts) > 2 else ""
            trailing = "/" if (parsed.path.endswith("/") or not sub) else ""
            title = f"MIT OCW: {_humanize_slug(slug)}"
            concepts = sorted(_KNOWN_CONCEPTS & tokenize(title))
            return _degraded_url_resource(
                title=title,
                url=f"https://{canonical_host}/courses/{slug}{sub}{trailing}",
                source="mit-ocw",
                res_type="course",
                language="en",
                difficulty="intermediate",
                concepts=concepts,
                item_id=f"mit-ocw:{slug}",
                now=now,
                license_note="MIT OpenCourseWare official course page; link only, do not mirror content.",
                degraded_reason="MIT Learn API returned no exact course URL match; parsed course slug locally.",
                next_action="Verify course title, syllabus, and prerequisites on the official MIT OpenCourseWare page.",
            )
        raise ValueError("unsupported MIT OpenCourseWare URL path")

    # 3. YouTube video & playlist URLs
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        query_params = parse_qs(parsed.query)
        video_id = (
            parts[0]
            if (host == "youtu.be" and len(parts) == 1)
            else ((query_params.get("v") or [None])[0] if parts == ["watch"] else None)
        )
        playlist_id = (query_params.get("list") or [None])[0]
        if video_id and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            canonical = f"https://www.youtube.com/watch?v={video_id}"
            item_id = f"youtube:{video_id}"
            matched = _lookup_catalog_entry("youtube", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            return _degraded_url_resource(
                title=f"YouTube Video ({video_id})",
                url=canonical,
                source="youtube",
                res_type="video",
                language="en",
                difficulty="intermediate",
                concepts=[],
                item_id=item_id,
                now=now,
                license_note="YouTube official video link; watch on platform, do not download videos.",
                degraded_reason="YOUTUBE_API_KEY not set or video not found via API/curated catalog; parsed video ID locally.",
                next_action="Configure YOUTUBE_API_KEY for live metadata or supply video title and concept tags manually.",
            )
        if host != "youtu.be" and parts == ["playlist"] and playlist_id and re.fullmatch(r"[A-Za-z0-9_-]{6,64}", playlist_id):
            canonical = f"https://www.youtube.com/playlist?list={playlist_id}"
            item_id = f"youtube:playlist:{playlist_id}"
            matched = _lookup_catalog_entry("youtube", canonical, f"youtube:{playlist_id}") or _lookup_catalog_entry(
                "youtube", canonical, item_id
            )
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            return _degraded_url_resource(
                title=f"YouTube Playlist ({playlist_id})",
                url=canonical,
                source="youtube",
                res_type="video",
                language="en",
                difficulty="intermediate",
                concepts=[],
                item_id=item_id,
                now=now,
                license_note="YouTube official playlist link; watch on platform, do not download videos.",
                degraded_reason="YOUTUBE_API_KEY not set or playlist not found via API/curated catalog; parsed playlist ID locally.",
                next_action="Configure YOUTUBE_API_KEY for live playlist metadata or supply title and concept tags manually.",
            )
        raise ValueError("unsupported YouTube URL; expected watch?v=<11-char-id>, youtu.be/<id>, or playlist?list=<id>")

    # 4. Kaggle datasets, code, competitions, learn URLs
    if host in {"kaggle.com", "www.kaggle.com"}:
        if len(parts) == 3 and parts[0] in {"datasets", "code"} and all(_is_safe_slug(p) for p in parts[1:]):
            kind, owner, slug = parts
            canonical = f"https://www.kaggle.com/{kind}/{owner}/{slug}"
            item_id = f"kaggle:{kind}:{owner}/{slug}"
            matched = _lookup_catalog_entry("kaggle", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            title = f"Kaggle {kind.rstrip('s').title()}: {_humanize_slug(slug)}"
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="kaggle",
                res_type="practice",
                language="en",
                difficulty="intermediate",
                concepts=sorted(_KNOWN_CONCEPTS & tokenize(title)),
                item_id=item_id,
                now=now,
                license_note="Kaggle official resource page; respect dataset license and platform terms.",
                degraded_reason="KAGGLE_USERNAME/KAGGLE_KEY not configured or resource unmatched; parsed Kaggle URL locally.",
                next_action="Configure KAGGLE_USERNAME and KAGGLE_KEY for live dataset metadata or verify details on Kaggle.",
                extra_metadata={"has_notebooks": kind == "code"},
            )
        if len(parts) == 2 and parts[0] in {"competitions", "learn"} and _is_safe_slug(parts[1]):
            kind, slug = parts
            canonical = f"https://www.kaggle.com/{kind}/{slug}"
            item_id = f"kaggle:{kind}:{slug}"
            matched = _lookup_catalog_entry("kaggle", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            title = f"Kaggle {kind.title()}: {_humanize_slug(slug)}"
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="kaggle",
                res_type="practice",
                language="en",
                difficulty="beginner" if kind == "learn" else "intermediate",
                concepts=sorted(_KNOWN_CONCEPTS & tokenize(title)),
                item_id=item_id,
                now=now,
                license_note="Kaggle official resource page; respect competition and course rules.",
                degraded_reason="Kaggle URL outside curated catalog; parsed slug locally without remote metadata.",
                next_action="Verify prerequisites and exercises on the official Kaggle page.",
                extra_metadata={"has_exercises": kind == "learn"},
            )
        raise ValueError("unsupported Kaggle URL path")

    # 5. Bilibili BV / av / b23.tv short video URLs
    if host == "b23.tv":
        if len(parts) == 1 and _is_safe_slug(parts[0]):
            short_id = parts[0]
            return _degraded_url_resource(
                title=f"Bilibili 短链视频 ({short_id})",
                url=f"https://b23.tv/{short_id}",
                source="bilibili",
                res_type="video",
                language="zh-CN",
                difficulty="intermediate",
                concepts=[],
                item_id=f"bilibili:short:{short_id}",
                now=now,
                license_note="Bilibili official video link; watch on platform, do not download videos or scrape.",
                degraded_reason="Bilibili b23.tv short link outside curated catalog; preserved short link locally without unauthenticated redirect scraping.",
                next_action="Supply video title and concept tags manually or use the canonical https://www.bilibili.com/video/BV... URL.",
            )
        raise ValueError("unsupported Bilibili short URL; expected https://b23.tv/<slug>")

    if host in {"bilibili.com", "www.bilibili.com", "m.bilibili.com"}:
        if (
            len(parts) >= 2
            and parts[0] == "video"
            and re.fullmatch(r"(?:BV[A-Za-z0-9]{10,12}|av\d{1,20})", parts[1])
            and all(_is_safe_slug(p) for p in parts[2:])
        ):
            vid = parts[1]
            canonical = f"https://www.bilibili.com/video/{vid}"
            item_id = f"bilibili:{vid}"
            matched = _lookup_catalog_entry("bilibili", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            return _degraded_url_resource(
                title=f"Bilibili 视频 ({vid})",
                url=canonical,
                source="bilibili",
                res_type="video",
                language="zh-CN",
                difficulty="intermediate",
                concepts=[],
                item_id=item_id,
                now=now,
                license_note="Bilibili official video link; watch on platform, do not download videos or scrape.",
                degraded_reason="Bilibili video outside curated catalog; parsed BV/av ID locally without unauthenticated scraping.",
                next_action="Supply video title and concept tags manually after checking the official Bilibili page.",
            )
        raise ValueError("unsupported Bilibili URL; expected /video/BV... or /video/av...")

    # 6. Zhihu column articles & Q&A URLs
    if host == "zhuanlan.zhihu.com":
        if len(parts) == 2 and parts[0] == "p" and re.fullmatch(r"\d{1,32}", parts[1]):
            post_id = parts[1]
            canonical = f"https://zhuanlan.zhihu.com/p/{post_id}"
            item_id = f"zhihu:p:{post_id}"
            matched = _lookup_catalog_entry("zhihu", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            return _degraded_url_resource(
                title=f"知乎专栏文章 ({post_id})",
                url=canonical,
                source="zhihu",
                res_type="article",
                language="zh-CN",
                difficulty="intermediate",
                concepts=[],
                item_id=item_id,
                now=now,
                license_note="Zhihu public column link; summarize and link only, do not bulk scrape or bypass login.",
                degraded_reason="Zhihu column article outside curated catalog; parsed post ID locally without scraping.",
                next_action="Supply article title and concept tags manually.",
            )
        raise ValueError("unsupported Zhihu column URL; expected https://zhuanlan.zhihu.com/p/<digits>")

    if host in {"zhihu.com", "www.zhihu.com"}:
        if (
            len(parts) in {2, 4}
            and parts[0] == "question"
            and re.fullmatch(r"\d{1,32}", parts[1])
            and (len(parts) == 2 or (parts[2] == "answer" and re.fullmatch(r"\d{1,32}", parts[3])))
        ):
            qid = parts[1]
            aid = parts[3] if len(parts) == 4 else None
            canonical = f"https://www.zhihu.com/question/{qid}" + (f"/answer/{aid}" if aid else "")
            item_id = f"zhihu:q:{qid}" + (f":a:{aid}" if aid else "")
            return _degraded_url_resource(
                title=f"知乎问答 ({qid}" + (f"/{aid})" if aid else ")"),
                url=canonical,
                source="zhihu",
                res_type="article",
                language="zh-CN",
                difficulty="intermediate",
                concepts=[],
                item_id=item_id,
                now=now,
                license_note="Zhihu public Q&A link; summarize and link only, do not bulk scrape or bypass login.",
                degraded_reason="Zhihu Q&A outside curated catalog; parsed question/answer ID locally without scraping.",
                next_action="Supply question title and concept tags manually.",
            )
        raise ValueError("unsupported Zhihu URL; expected /question/<digits>[/answer/<digits>]")

    # 7. Google Machine Learning Crash Course
    if host == "developers.google.com":
        if len(parts) >= 2 and parts[0] == "machine-learning" and all(_is_safe_slug(p) for p in parts[1:]):
            subpath = "/".join(parts)
            canonical = f"https://developers.google.com/{subpath}"
            slug = "/".join(parts[2:] or parts[1:])
            item_id = f"google-mlcc:{slug}"
            matched = _lookup_catalog_entry("google-mlcc", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            title = f"Google MLCC: {_humanize_slug(slug)}"
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="google-mlcc",
                res_type="course",
                language="en",
                difficulty="beginner",
                concepts=sorted(_KNOWN_CONCEPTS & tokenize(title)),
                item_id=item_id,
                now=now,
                license_note="Google Machine Learning Crash Course official page; recommend by link only.",
                degraded_reason="Google MLCC URL outside curated catalog; parsed module slug locally without remote metadata.",
                next_action="Verify module topics and exercises on developers.google.com.",
            )
        raise ValueError("unsupported Google Developers URL; expected /machine-learning/...")

    # 8. fast.ai
    if host in {"course.fast.ai", "fast.ai", "www.fast.ai"}:
        if host == "course.fast.ai" and not parts:
            matched = _lookup_catalog_entry("fast-ai", "https://course.fast.ai/", "fast-ai:part1")
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
        if parts and all(_is_safe_slug(p) for p in parts):
            subpath = "/".join(parts)
            canonical_host = "course.fast.ai" if host == "course.fast.ai" else "www.fast.ai"
            canonical = f"https://{canonical_host}/{subpath}"
            item_id = f"fast-ai:{subpath}"
            matched = _lookup_catalog_entry("fast-ai", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            title = f"fast.ai: {_humanize_slug(subpath)}"
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="fast-ai",
                res_type="course",
                language="en",
                difficulty="intermediate",
                concepts=sorted(_KNOWN_CONCEPTS & tokenize(title)),
                item_id=item_id,
                now=now,
                license_note="Official fast.ai course page; recommend by link only.",
                degraded_reason="fast.ai URL outside curated catalog; parsed lesson slug locally without remote metadata.",
                next_action="Verify lesson scope and notebooks on course.fast.ai.",
            )
        raise ValueError("unsupported fast.ai URL path")

    # 9. DeepLearning.AI
    if host == "learn.deeplearning.ai":
        if len(parts) >= 2 and parts[0] in {"courses", "short-courses", "projects"} and all(_is_safe_slug(p) for p in parts[1:]):
            kind = parts[0]
            slug = "/".join(parts[1:])
            trailing = "/" if parsed.path.endswith("/") else ""
            canonical = f"https://learn.deeplearning.ai/{kind}/{slug}{trailing}"
            item_id = f"deep-learning-ai:learn:{kind}:{slug}"
            matched = _lookup_catalog_entry("deep-learning-ai", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            course_label = _humanize_slug(parts[1])
            if len(parts) > 2:
                title = f"DeepLearning.AI: {course_label} ({_humanize_slug(parts[-1])})"
            else:
                title = f"DeepLearning.AI: {course_label}"
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="deep-learning-ai",
                res_type="course",
                language="en",
                difficulty="intermediate",
                concepts=sorted(_KNOWN_CONCEPTS & tokenize(title)),
                item_id=item_id,
                now=now,
                license_note="DeepLearning.AI learning platform link; recommend by link only, do not bypass login.",
                degraded_reason="DeepLearning.AI learning platform URL outside curated catalog; parsed course slug locally without bypassing login.",
                next_action="Verify course syllabus and lesson details on learn.deeplearning.ai.",
            )
        raise ValueError("unsupported DeepLearning.AI URL path")

    if host in {"deeplearning.ai", "www.deeplearning.ai"}:
        if len(parts) >= 2 and parts[0] in {"courses", "short-courses", "resources"} and all(_is_safe_slug(p) for p in parts[1:]):
            kind = parts[0]
            slug = "/".join(parts[1:])
            canonical = f"https://www.deeplearning.ai/{kind}/{slug}/"
            item_id = f"deep-learning-ai:{kind}:{slug}"
            matched = _lookup_catalog_entry("deep-learning-ai", canonical, item_id)
            if matched:
                return _entry_to_resource_dict(matched, retrieval_mode="catalog")
            title = f"DeepLearning.AI: {_humanize_slug(slug)}"
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="deep-learning-ai",
                res_type="course",
                language="en",
                difficulty="intermediate",
                concepts=sorted(_KNOWN_CONCEPTS & tokenize(title)),
                item_id=item_id,
                now=now,
                license_note="DeepLearning.AI public course landing page; link only.",
                degraded_reason="DeepLearning.AI URL outside curated catalog; parsed course slug locally without remote metadata.",
                next_action="Verify course syllabus and prerequisites on deeplearning.ai.",
            )
        raise ValueError("unsupported DeepLearning.AI URL path")

    # 10. Coursera
    if host in {"coursera.org", "www.coursera.org"}:
        if (
            len(parts) >= 2
            and parts[0] in {"learn", "specializations", "professional-certificates"}
            and all(_is_safe_slug(p) for p in parts[1:])
        ):
            kind = parts[0]
            subpath = "/".join(parts[1:])
            trailing = "/" if parsed.path.endswith("/") else ""
            if len(parts) == 2:
                slug = parts[1]
                landing_canonical = f"https://www.coursera.org/{kind}/{slug}"
                item_id = f"coursera:{kind}:{slug}"
                matched = _lookup_catalog_entry("coursera", landing_canonical, item_id)
                if matched:
                    return _entry_to_resource_dict(matched, retrieval_mode="catalog")
                canonical = f"{landing_canonical}{trailing}"
                title = f"Coursera: {_humanize_slug(slug)}"
            else:
                canonical = f"https://www.coursera.org/{kind}/{subpath}{trailing}"
                item_id = f"coursera:{kind}:{subpath}"
                title = f"Coursera: {_humanize_slug(parts[1])} ({_humanize_slug(parts[-1])})"
            return _degraded_url_resource(
                title=title,
                url=canonical,
                source="coursera",
                res_type="course",
                language="en",
                difficulty="intermediate",
                concepts=sorted(_KNOWN_CONCEPTS & tokenize(title)),
                item_id=item_id,
                now=now,
                license_note="Coursera public landing page only; do not bypass login or access paywalled content.",
                degraded_reason="Coursera URL outside curated catalog; parsed URL path locally without bypassing login.",
                next_action="Verify public course details on coursera.org.",
            )
        raise ValueError("unsupported Coursera URL path")

    # 11. XuetangX (学堂在线)
    if host in {"xuetangx.com", "www.xuetangx.com", "next.xuetangx.com"}:
        if len(parts) >= 2 and parts[0] in {"course", "learn"} and all(_is_safe_slug(p) for p in parts[1:]):
            kind = parts[0]
            subpath = "/".join(parts[1:])
            trailing = "/" if parsed.path.endswith("/") else ""
            if host in {"xuetangx.com", "www.xuetangx.com"} and kind == "course" and len(parts) == 2:
                slug = parts[1]
                course_canonical = f"https://www.xuetangx.com/course/{slug}"
                item_id = f"xuetangx:{slug}"
                matched = _lookup_catalog_entry("xuetangx", course_canonical, item_id)
                if matched:
                    return _entry_to_resource_dict(matched, retrieval_mode="catalog")
                canonical = f"{course_canonical}{trailing}"
            else:
                canonical_host = "next.xuetangx.com" if host == "next.xuetangx.com" else "www.xuetangx.com"
                canonical = f"https://{canonical_host}/{kind}/{subpath}{trailing}"
                prefix = "xuetangx:next" if host == "next.xuetangx.com" else "xuetangx"
                item_id = f"{prefix}:{kind}:{subpath}"
            return _degraded_url_resource(
                title=f"学堂在线课程 ({parts[1]})",
                url=canonical,
                source="xuetangx",
                res_type="course",
                language="zh-CN",
                difficulty="intermediate",
                concepts=[],
                item_id=item_id,
                now=now,
                license_note="学堂在线 public course page; recommend by link only, do not bypass login.",
                degraded_reason="XuetangX course outside curated catalog; parsed course path locally without remote metadata.",
                next_action="Verify course title and syllabus on xuetangx.com.",
            )
        raise ValueError("unsupported XuetangX URL; expected /course/<slug> or /learn/<slug>")

    # 12. iCourse163 (中国大学 MOOC)
    if host in {"icourse163.org", "www.icourse163.org"}:
        if len(parts) >= 2 and parts[0] in {"course", "learn"} and all(_is_safe_slug(p) for p in parts[1:]):
            kind = parts[0]
            subpath = "/".join(parts[1:])
            trailing = "/" if parsed.path.endswith("/") else ""
            if kind == "course" and len(parts) == 2:
                slug = parts[1]
                course_canonical = f"https://www.icourse163.org/course/{slug}"
                item_id = f"icourse163:{slug}"
                matched = _lookup_catalog_entry("icourse163", course_canonical, item_id)
                if matched:
                    return _entry_to_resource_dict(matched, retrieval_mode="catalog")
                canonical = f"{course_canonical}{trailing}"
            else:
                canonical = f"https://www.icourse163.org/{kind}/{subpath}{trailing}"
                item_id = f"icourse163:{kind}:{subpath}"
            return _degraded_url_resource(
                title=f"中国大学 MOOC 课程 ({parts[1]})",
                url=canonical,
                source="icourse163",
                res_type="course",
                language="zh-CN",
                difficulty="intermediate",
                concepts=[],
                item_id=item_id,
                now=now,
                license_note="中国大学 MOOC public course page; recommend by link only, do not bypass login.",
                degraded_reason="iCourse163 course outside curated catalog; parsed course slug locally without remote metadata.",
                next_action="Verify course title and syllabus on icourse163.org.",
            )
        raise ValueError("unsupported iCourse163 URL; expected /course/<slug> or /learn/<slug>")

    raise ValueError(f"unsupported public metadata URL host: {host}")
