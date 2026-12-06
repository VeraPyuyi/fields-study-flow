from __future__ import annotations

from fields_study_flow.concepts import ALIASES, tokenize
from fields_study_flow.models import Resource


def offline_resources_for_goal(goal: str) -> list[Resource]:
    lowered = goal.lower()
    tokens = tokenize(goal)
    resources = _base_catalog()
    if (tokens & set(ALIASES)) or ("trpo" in lowered):
        resources.extend(_media_and_mooc_catalog())
    if tokens & {"deep learning", "python"}:
        resources.extend(_dl_catalog())
    if tokens & {"transformer", "llm", "attention", "nlp"}:
        resources.extend(_transformer_catalog())
    if "diffusion" in tokens:
        resources.extend(_diffusion_catalog())
    if tokens & {"yolo", "cnn"}:
        resources.extend(_yolo_catalog())
    if (tokens & {"reinforcement learning", "ppo"}) or ("trpo" in lowered):
        resources.extend(_rl_catalog())
    if tokens & {"data structures", "algorithms", "operating systems", "database", "transaction"}:
        resources.extend(_cs_foundations_catalog())
    for resource in resources:
        resource.metadata["selection_origin"] = "offline_catalog"
    return resources


def _base_catalog() -> list[Resource]:
    return [
        Resource(
            title="Mathematics for Machine Learning",
            url="https://mml-book.github.io/",
            source="course",
            type="book",
            language="en",
            difficulty="beginner",
            concepts=["math", "linear algebra", "probability", "regression", "optimization"],
            estimated_time="12h",
            trust_score=0.92,
            license_or_access_note="Official open book site.",
            metadata={"has_curriculum": True},
        ),
        Resource(
            title="机器学习白板推导",
            url="https://github.com/shuhuai007/Machine-Learning-Session",
            source="github",
            type="repository",
            language="zh-CN",
            difficulty="intermediate",
            concepts=["machine learning", "deep learning", "regression", "derivation", "math"],
            estimated_time="10h",
            trust_score=0.78,
            license_or_access_note="Public GitHub repository; check repository license before reuse.",
            metadata={"has_curriculum": True, "has_notebooks": False, "stars": 6000},
        ),
    ]


def _media_and_mooc_catalog() -> list[Resource]:
    return [
        Resource(
            title="线性代数（同济大学 / 中国大学 MOOC）",
            url="https://www.icourse163.org/course/TONGJI-481001",
            source="icourse163",
            type="course",
            language="zh-CN",
            difficulty="beginner",
            concepts=["math", "linear algebra"],
            estimated_time="20h",
            trust_score=0.85,
            license_or_access_note="中国大学 MOOC public course page; recommend by link only, do not bypass login.",
            metadata={"has_curriculum": True, "access_policy": {"action": "link", "bypass_login": False}},
        ),
        Resource(
            title="3Blue1Brown: Neural Networks Playlist",
            url="https://www.youtube.com/playlist?list=PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi",
            source="youtube",
            type="video",
            language="en",
            difficulty="beginner",
            concepts=["math", "linear algebra", "deep learning"],
            estimated_time="4h",
            trust_score=0.92,
            license_or_access_note="YouTube official playlist link; watch on platform, do not download videos.",
            metadata={"has_curriculum": True, "access_policy": {"action": "link", "bypass_login": False}},
        ),
        Resource(
            title="跟李沐学AI：动手学深度学习 PyTorch 版",
            url="https://www.bilibili.com/video/BV1if4y147hS",
            source="bilibili",
            type="video",
            language="zh-CN",
            difficulty="beginner",
            concepts=["machine learning", "deep learning", "python"],
            estimated_time="24h",
            trust_score=0.86,
            license_or_access_note="Bilibili official video link; watch on platform, do not download videos or scrape.",
            metadata={
                "id": "bilibili:BV1if4y147hS",
                "has_curriculum": True,
                "access_policy": {"action": "link", "bypass_login": False},
            },
        ),
    ]


def _dl_catalog() -> list[Resource]:
    return [
        Resource(
            title="Dive into Deep Learning (动手学深度学习)",
            url="https://d2l.ai/",
            source="course",
            type="book",
            language="en",
            difficulty="beginner",
            concepts=["deep learning", "python"],
            estimated_time="20h",
            trust_score=0.92,
            license_or_access_note="Official open interactive book site.",
            metadata={"has_curriculum": True, "has_notebooks": True, "has_exercises": True},
        ),
    ]


def _transformer_catalog() -> list[Resource]:
    return [
        Resource(
            title="The Illustrated Transformer",
            url="https://jalammar.github.io/illustrated-transformer/",
            source="course",
            type="article",
            language="en",
            difficulty="beginner",
            concepts=["transformer", "attention", "llm", "nlp", "sequence modeling"],
            estimated_time="2h",
            trust_score=0.86,
            license_or_access_note="Public article page; link and summarize only.",
            metadata={"has_curriculum": True},
        ),
        Resource(
            title="Attention Is All You Need",
            url="https://arxiv.org/abs/1706.03762",
            source="arxiv",
            type="paper",
            language="en",
            difficulty="advanced",
            concepts=["transformer", "self attention", "positional encoding"],
            estimated_time="6h",
            trust_score=0.97,
            license_or_access_note="arXiv abstract and PDF link.",
            metadata={"has_official_docs": True},
        ),
        Resource(
            title="Transformers from Scratch",
            url="https://github.com/karpathy/nanoGPT",
            source="github",
            type="repository",
            language="en",
            difficulty="intermediate",
            concepts=["transformer", "language model", "llm", "nlp", "python"],
            estimated_time="8h",
            trust_score=0.9,
            license_or_access_note="Public GitHub repository; check license before reuse.",
            metadata={"has_curriculum": True, "has_notebooks": False, "stars": 40000, "recently_updated": True},
        ),
    ]


def _diffusion_catalog() -> list[Resource]:
    return [
        Resource(
            title="Diffusion Models Beat GANs on Image Synthesis",
            url="https://arxiv.org/abs/2105.05233",
            source="arxiv",
            type="paper",
            language="en",
            difficulty="advanced",
            concepts=["diffusion models", "score matching", "image synthesis"],
            estimated_time="5h",
            trust_score=0.93,
            license_or_access_note="arXiv abstract and PDF link.",
        ),
        Resource(
            title="扩散模型 DDPM 论文精读（跟李沐学AI / Bilibili）",
            url="https://www.bilibili.com/video/BV1b541197HX",
            source="bilibili",
            type="video",
            language="zh-CN",
            difficulty="intermediate",
            concepts=["diffusion", "diffusion models", "score matching"],
            estimated_time="3h",
            trust_score=0.84,
            license_or_access_note="Link-level recommendation; use official platform page.",
            metadata={"id": "bilibili:BV1b541197HX", "access_policy": {"action": "link", "bypass_login": False}},
        ),
    ]


def _yolo_catalog() -> list[Resource]:
    return [
        Resource(
            title="Ultralytics YOLO Docs",
            url="https://docs.ultralytics.com/",
            source="course",
            type="documentation",
            language="en",
            difficulty="beginner",
            concepts=["yolo", "object detection", "cnn"],
            estimated_time="4h",
            trust_score=0.88,
            license_or_access_note="Official documentation.",
            metadata={"has_official_docs": True, "has_curriculum": True},
        ),
        Resource(
            title="YOLOv5 repository",
            url="https://github.com/ultralytics/yolov5",
            source="github",
            type="repository",
            language="en",
            difficulty="intermediate",
            concepts=["yolo", "object detection", "training"],
            estimated_time="10h",
            trust_score=0.86,
            license_or_access_note="Public GitHub repository; check license before reuse.",
            metadata={"has_notebooks": True, "stars": 50000, "recently_updated": True},
        ),
    ]


def _rl_catalog() -> list[Resource]:
    return [
        Resource(
            title="Spinning Up in Deep RL",
            url="https://spinningup.openai.com/",
            source="course",
            type="course",
            language="en",
            difficulty="intermediate",
            concepts=["ppo", "trpo", "policy gradient", "reinforcement learning"],
            estimated_time="15h",
            trust_score=0.9,
            license_or_access_note="Official educational site.",
            metadata={"has_curriculum": True, "has_exercises": True},
        ),
        Resource(
            title="Proximal Policy Optimization Algorithms",
            url="https://arxiv.org/abs/1707.06347",
            source="arxiv",
            type="paper",
            language="en",
            difficulty="advanced",
            concepts=["ppo", "policy gradient", "reinforcement learning"],
            estimated_time="5h",
            trust_score=0.95,
            license_or_access_note="arXiv abstract and PDF link.",
        ),
    ]


def _cs_foundations_catalog() -> list[Resource]:
    return [
        Resource(
            title="数据结构（上）（清华大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/THU08091000384",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=["data structures", "algorithms"],
            estimated_time="24h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
            metadata={"id": "xuetangx:THU08091000384", "has_curriculum": True, "access_policy": {"action": "link", "bypass_login": False}},
        ),
        Resource(
            title="操作系统（清华大学 / 学堂在线）",
            url="https://www.xuetangx.com/course/THU08091000267",
            source="xuetangx",
            type="course",
            language="zh-CN",
            difficulty="intermediate",
            concepts=["operating systems"],
            estimated_time="18h",
            trust_score=0.84,
            license_or_access_note="学堂在线 public course page; recommend by link only, do not bypass login.",
            metadata={"id": "xuetangx:THU08091000267", "has_curriculum": True, "access_policy": {"action": "link", "bypass_login": False}},
        ),
        Resource(
            title="CMU 15-445/645: Intro to Database Systems",
            url="https://www.youtube.com/playlist?list=PLSE8ODhjZXjZaHA6QcxDfJ0SIWBzQFKEG",
            source="youtube",
            type="video",
            language="en",
            difficulty="intermediate",
            concepts=["database", "transaction"],
            estimated_time="25h",
            trust_score=0.92,
            license_or_access_note="YouTube official lecture playlist; watch on platform, do not download videos.",
            metadata={
                "id": "youtube:playlist:PLSE8ODhjZXjZaHA6QcxDfJ0SIWBzQFKEG",
                "has_curriculum": True,
                "access_policy": {"action": "link", "bypass_login": False},
            },
        ),
    ]
