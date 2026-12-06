"""Offline fixture test suite covering all 18 source retrieval & URL ingest adapters + security hardening."""
from __future__ import annotations

import base64
from functools import partial
import io
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, quote_plus, urlsplit

import pytest

from fields_study_flow import sources_adapters as adapters
from fields_study_flow.cli import _parse_sources
from fields_study_flow.mcp_tools import buildRoadmap, discoverSources, ingestUrl, validateSources
from fields_study_flow.platform_catalogs import ADAPTER_MODES
from fields_study_flow.sources import (
    ADAPTER_MODES as SOURCES_ADAPTER_MODES,
    CATALOG_LINK_SOURCES,
    CONDITIONAL_API_SOURCES,
    LIVE_SOURCES,
    SourceRegistry,
    adapter_mode,
    adapter_status,
    default_registry_path,
)
from fields_study_flow.sources_adapters import Response, SearchService, public_get
from fields_study_flow.url_safety import (
    SENSITIVE_FILTER_KEYS,
    SENSITIVE_QUERY_KEYS,
    UnsafeUrlError,
    safe_exc_text,
    sanitize_url_query_secrets,
    scrub_secrets,
    validate_public_https_url,
)

ATOM_FIXTURE = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry>
  <id>http://arxiv.org/abs/1706.03762v5</id>
  <title>Attention Is All You Need</title>
  <summary>Transformer architecture based solely on attention mechanisms.</summary>
  <author><name>Ashish Vaswani</name></author>
  <published>2017-06-12T00:00:00Z</published>
  <category term="cs.CL"/>
</entry>
</feed>"""

GITHUB_SEARCH_FIXTURE = json.dumps(
    {
        "items": [
            {
                "id": 9001,
                "full_name": "karpathy/nanoGPT",
                "description": "Simplest medium-sized GPT training repository",
                "language": "Python",
                "topics": ["transformer", "llm"],
                "stargazers_count": 42000,
            }
        ]
    }
).encode("utf-8")

GITHUB_REPO_FIXTURE = json.dumps(
    {
        "id": 9001,
        "full_name": "karpathy/nanoGPT",
        "description": "Simplest medium-sized GPT training repository",
        "language": "Python",
        "topics": ["transformer", "llm"],
        "stargazers_count": 42000,
    }
).encode("utf-8")

OPENALEX_SEARCH_FIXTURE = json.dumps(
    {
        "results": [
            {
                "id": "https://openalex.org/W2963403868",
                "display_name": "Attention Is All You Need",
                "publication_year": 2017,
                "cited_by_count": 120000,
                "doi": "https://doi.org/10.48550/arXiv.1706.03762",
                "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/abs/1706.03762"},
                "concepts": [{"display_name": "Transformer"}],
                "topics": [{"display_name": "Deep learning"}],
            }
        ]
    }
).encode("utf-8")

OPENALEX_WORK_FIXTURE = json.dumps(
    {
        "id": "https://openalex.org/W2963403868",
        "display_name": "Attention Is All You Need",
        "publication_year": 2017,
        "cited_by_count": 120000,
        "doi": "https://doi.org/10.48550/arXiv.1706.03762",
        "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/abs/1706.03762"},
        "concepts": [{"display_name": "Transformer"}],
        "topics": [{"display_name": "Self Attention"}],
    }
).encode("utf-8")

S2_SEARCH_FIXTURE = json.dumps(
    {
        "data": [
            {
                "paperId": "204e3073870fae3d05bcbc2f6a8e263d9b72e776",
                "title": "Attention Is All You Need",
                "abstract": "We propose the Transformer model for sequence modeling.",
                "citationCount": 115000,
                "year": 2017,
                "isOpenAccess": True,
                "openAccessPdf": {"url": "https://arxiv.org/pdf/1706.03762.pdf"},
                "authors": [{"name": "Ashish Vaswani"}],
            }
        ]
    }
).encode("utf-8")

S2_PAPER_FIXTURE = json.dumps(
    {
        "paperId": "204e3073870fae3d05bcbc2f6a8e263d9b72e776",
        "title": "Attention Is All You Need",
        "abstract": "We propose the Transformer model for sequence modeling.",
        "citationCount": 115000,
        "year": 2017,
        "isOpenAccess": True,
        "openAccessPdf": {"url": "https://arxiv.org/pdf/1706.03762.pdf"},
        "authors": [{"name": "Ashish Vaswani"}],
    }
).encode("utf-8")

HF_MODELS_FIXTURE = json.dumps(
    [{"id": "openai-community/gpt2", "downloads": -1, "likes": 2500, "tags": ["transformer", "pytorch"]}]
).encode("utf-8")

HF_MODEL_SINGLE_FIXTURE = json.dumps(
    {"id": "openai-community/gpt2", "downloads": 500000, "likes": 2500, "tags": ["transformer", "pytorch"]}
).encode("utf-8")

HF_DATASETS_FIXTURE = json.dumps(
    [{"id": "rajpurkar/squad", "downloads": 90000, "likes": 450, "tags": ["nlp", "transformer"]}]
).encode("utf-8")

HF_DATASET_SINGLE_FIXTURE = json.dumps(
    {"id": "rajpurkar/squad", "downloads": 90000, "likes": 450, "tags": ["nlp", "transformer"]}
).encode("utf-8")

HF_SPACES_FIXTURE = json.dumps(
    [{"id": "gradio/hello_world", "downloads": 0, "likes": 300, "tags": ["python"]}]
).encode("utf-8")

HF_SPACE_SINGLE_FIXTURE = json.dumps(
    {"id": "gradio/hello_world", "downloads": 0, "likes": 300, "tags": ["python"]}
).encode("utf-8")

PWC_SEARCH_FIXTURE = json.dumps(
    [
        {
            "paper": {
                "id": "1706.03762",
                "title": "Attention Is All You Need",
                "summary": "Transformer neural architecture with self-attention.",
                "upvotes": 420,
                "githubRepo": "https://github.com/tensorflow/tensor2tensor",
                "githubStars": 15800,
            }
        }
    ]
).encode("utf-8")

HF_PAPER_SINGLE_FIXTURE = json.dumps(
    {
        "id": "1706.03762",
        "title": "Attention Is All You Need",
        "summary": "Transformer neural architecture with self-attention.",
        "upvotes": 420,
        "githubRepo": "https://github.com/tensorflow/tensor2tensor",
        "githubStars": 15800,
    }
).encode("utf-8")

MIT_OCW_FIXTURE = json.dumps(
    {
        "results": [
            {
                "id": 2451,
                "readable_id": "18.06+spring_2010",
                "title": "Linear Algebra",
                "description": "Matrix theory and linear algebra fundamentals for machine learning.",
                "url": "https://ocw.mit.edu/courses/18-06-linear-algebra-spring-2010/",
                "topics": [{"name": "Linear Algebra"}, {"name": "Mathematics"}],
            }
        ]
    }
).encode("utf-8")

UNPAYWALL_FIXTURE = json.dumps(
    {
        "doi": "10.48550/arxiv.1706.03762",
        "title": "Attention Is All You Need",
        "year": 2017,
        "is_oa": True,
        "best_oa_location": {
            "url_for_landing_page": "https://arxiv.org/abs/1706.03762",
            "license": "cc-by",
        },
        "z_authors": [{"given": "Ashish", "family": "Vaswani"}],
    }
).encode("utf-8")

YOUTUBE_SEARCH_FIXTURE = json.dumps(
    {
        "items": [
            {
                "id": {"videoId": "kCc8FmEb1nY"},
                "snippet": {
                    "title": "Let's build GPT from scratch",
                    "channelTitle": "Andrej Karpathy",
                    "description": "Transformer and deep learning tutorial in Python.",
                },
            }
        ]
    }
).encode("utf-8")

YOUTUBE_VIDEO_FIXTURE = json.dumps(
    {
        "items": [
            {
                "id": "kCc8FmEb1nY",
                "snippet": {
                    "title": "Let's build GPT from scratch",
                    "channelTitle": "Andrej Karpathy",
                    "description": "Transformer and deep learning tutorial in Python.",
                },
            }
        ]
    }
).encode("utf-8")

YOUTUBE_PLAYLIST_FIXTURE = json.dumps(
    {
        "items": [
            {
                "id": "PLZHQObOWTQDPD3MizzM2xVFitgF8hE_ab",
                "snippet": {
                    "title": "Essence of Linear Algebra",
                    "channelTitle": "3Blue1Brown",
                    "description": "Visual linear algebra playlist for machine learning.",
                },
            }
        ]
    }
).encode("utf-8")

KAGGLE_FIXTURE = json.dumps(
    [
        {
            "ref": "cornell-university/arxiv",
            "title": "arXiv Transformer & Deep Learning Metadata Dataset",
            "totalVotes": 1820,
            "usabilityRating": 0.94,
        }
    ]
).encode("utf-8")


def _multi_host_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if host == "api.github.com":
        return Response(200, GITHUB_SEARCH_FIXTURE if "/search/" in path else GITHUB_REPO_FIXTURE, url)
    if host == "export.arxiv.org":
        return Response(200, ATOM_FIXTURE, url)
    if host == "api.openalex.org":
        return Response(200, OPENALEX_WORK_FIXTURE if "/works/w" in path else OPENALEX_SEARCH_FIXTURE, url)
    if host == "api.semanticscholar.org":
        return Response(200, S2_SEARCH_FIXTURE if "/paper/search" in path else S2_PAPER_FIXTURE, url)
    if host == "huggingface.co":
        if path.startswith("/api/papers/search"):
            return Response(200, PWC_SEARCH_FIXTURE, url)
        if path.startswith("/api/papers/"):
            return Response(200, HF_PAPER_SINGLE_FIXTURE, url)
        if path.startswith("/api/datasets/"):
            return Response(200, HF_DATASET_SINGLE_FIXTURE, url)
        if path == "/api/datasets":
            return Response(200, HF_DATASETS_FIXTURE, url)
        if path.startswith("/api/spaces/"):
            return Response(200, HF_SPACE_SINGLE_FIXTURE, url)
        if path == "/api/spaces":
            return Response(200, HF_SPACES_FIXTURE, url)
        if path.startswith("/api/models/"):
            model_id = parsed.path[len("/api/models/") :]
            body = json.dumps({"id": model_id, "downloads": -1, "likes": 120, "tags": ["transformer"]}).encode("utf-8")
            return Response(200, body, url)
        return Response(200, HF_MODELS_FIXTURE, url)
    if host == "api.learn.mit.edu":
        assert path == "/api/v1/learning_resources_search/"
        return Response(200, MIT_OCW_FIXTURE, url)
    if host == "api.unpaywall.org":
        return Response(200, UNPAYWALL_FIXTURE, url)
    if host == "www.googleapis.com":
        if "/search" in path:
            return Response(200, YOUTUBE_SEARCH_FIXTURE, url)
        if "/playlists" in path:
            return Response(200, YOUTUBE_PLAYLIST_FIXTURE, url)
        return Response(200, YOUTUBE_VIDEO_FIXTURE, url)
    if host == "www.kaggle.com":
        return Response(200, KAGGLE_FIXTURE, url)
    raise AssertionError(f"Unexpected live transport URL: {url}")


def test_all_18_sources_registered_and_exposed_in_discover():
    registry = SourceRegistry.default()
    assert len(registry.sources) == 18
    assert set(registry.sources) == set(ADAPTER_MODES)
    assert len(LIVE_SOURCES) == 7
    assert len(CONDITIONAL_API_SOURCES) == 3
    assert len(CATALOG_LINK_SOURCES) == 8
    assert LIVE_SOURCES | CONDITIONAL_API_SOURCES | CATALOG_LINK_SOURCES == set(ADAPTER_MODES)
    assert not (LIVE_SOURCES & CONDITIONAL_API_SOURCES)
    assert not (LIVE_SOURCES & CATALOG_LINK_SOURCES)
    assert not (CONDITIONAL_API_SOURCES & CATALOG_LINK_SOURCES)

    tier_counts = {}
    for mode in ADAPTER_MODES.values():
        tier_counts[mode] = tier_counts.get(mode, 0) + 1
    assert tier_counts == {
        "public-api": 7,
        "doi-api": 1,
        "opt-in-api": 2,
        "catalog-link": 8,
    }

    open_discovered = discoverSources("transformer", sourcePolicy="open")["sources"]
    all_discovered = discoverSources("transformer", sourcePolicy="all")["sources"]
    assert len(open_discovered) == 17
    assert len(all_discovered) == 18
    assert all(
        item["adapter_status"] == adapter_status(item["id"])
        and item["adapter_mode"] == ADAPTER_MODES[item["id"]]
        for item in all_discovered
    )

    expected_prefix = {
        "implemented": "Implemented",
        "conditional-api": "Conditional API",
        "catalog-link": "Catalog + link",
    }
    for source in registry.sources.values():
        status = adapter_status(source.id)
        assert f"{expected_prefix[status]} ({ADAPTER_MODES[source.id]})" in source.notes


def test_tier1_seven_public_api_adapters_search_and_cache(tmp_path):
    calls: list[str] = []

    def transport(url, timeout):
        calls.append(url)
        return _multi_host_transport(url, timeout)

    service = SearchService(cache_dir=tmp_path, transport=transport, min_interval=0)
    tier1 = ["github", "arxiv", "openalex", "semantic-scholar", "hugging-face", "papers-with-code", "mit-ocw"]
    result = service.search("transformer", sources=tier1)
    assert result["mode"] == "live"
    assert not result["degraded"]
    assert {r["source"] for r in result["resources"]} == set(tier1)
    assert validateSources({"phases": [{"resources": result["resources"]}]})["valid"]

    # Verify 2026 endpoint parameters and HF negative downloads handling
    assert any("api.learn.mit.edu/api/v1/learning_resources_search/?" in u and "resource_type=course" in u for u in calls)
    assert any("api.github.com/search/repositories?" in u and "sort=updated" not in u for u in calls)
    assert any("export.arxiv.org/api/query?" in u and "sortBy=relevance" in u and "sortOrder=descending" in u for u in calls)
    assert any("api.openalex.org/works?" in u and "select=" in u for u in calls)
    hf_item = next(r for r in result["resources"] if r["source"] == "hugging-face")
    assert hf_item["metadata"]["downloads"] == 0
    oa_item = next(r for r in result["resources"] if r["source"] == "openalex")
    assert "deep learning" in oa_item["concepts"]

    first_call_count = len(calls)
    cached = service.search("transformer", sources=tier1)
    assert cached["mode"] == "cache"
    assert len(calls) == first_call_count

    for hf_kind, expected_prefix in [
        ("datasets", "https://huggingface.co/datasets/"),
        ("spaces", "https://huggingface.co/spaces/"),
        ("papers", "https://huggingface.co/papers/"),
    ]:
        sub = service.search("transformer", sources=["hugging-face"], filters={"hf_kind": hf_kind})
        assert sub["mode"] == "live"
        assert sub["resources"][0]["source"] == "hugging-face"
        assert sub["resources"][0]["url"].startswith(expected_prefix)
        assert sub["resources"][0]["metadata"]["hf_kind"] == hf_kind


@pytest.mark.parametrize(
    "source,bad_body,expected_fragment",
    [
        ("openalex", b"[]", "object"),
        ("openalex", b'{"results": [{"id": "bad-id", "display_name": "Paper"}]}', "OpenAlex work id"),
        ("semantic-scholar", b'{"data": [{"paperId": "bad id!", "title": "Paper"}]}', "paperId"),
        ("semantic-scholar", b'{"data": [{"paperId": "abcd1234", "title": ""}]}', "title"),
        ("hugging-face", b'"not-a-list"', "array or object"),
        ("hugging-face", b'[{"id": "../escape"}]', "Hugging Face item id"),
        ("papers-with-code", b'[{"paper": {"id": "not-arxiv", "title": "X"}}]', "paper id"),
        ("mit-ocw", b'{"results": [{"id": 1, "title": "Linear Algebra", "url": "https://evil.example/course"}]}', "ocw.mit.edu"),
        ("unpaywall", b'{"doi": "10.1000/xyz", "title": "Paper", "is_oa": "yes"}', "boolean"),
        ("youtube", b'{"items": [{"id": {"videoId": "short"}, "snippet": {"title": "Video"}}]}', "videoId"),
        ("kaggle", b'{"not": "array"}', "array"),
    ],
)
def test_new_live_parsers_reject_malformed_payloads_without_caching(tmp_path, source, bad_body, expected_fragment):
    service = SearchService(cache_dir=tmp_path, transport=lambda u, t: Response(200, bad_body, u), min_interval=0)
    filters = {
        "unpaywall_email": "researcher@example.edu",
        "youtube_api_key": "YT_TEST_SECRET_KEY_123",
        "kaggle_username": "demo_user",
        "kaggle_key": "KAGGLE_SECRET_KEY_456",
    }
    query = "10.48550/arXiv.1706.03762" if source == "unpaywall" else "transformer"
    result = service.search(query, sources=[source], filters=filters)
    assert result["mode"] == "degraded"
    assert result["resources"] == []
    assert expected_fragment.lower() in str(result["degraded"]).lower()
    assert not list(tmp_path.glob("*.json"))


def test_tier2_unpaywall_doi_resolution_and_secret_redaction(tmp_path, monkeypatch):
    monkeypatch.delenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", raising=False)
    service = SearchService(cache_dir=tmp_path, transport=_multi_host_transport, min_interval=0)

    missing = service.search("transformer", sources=["unpaywall"])
    assert missing["mode"] == "degraded"
    assert "FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL" in missing["degraded"][0]

    with pytest.raises(ValueError, match="arXiv"):
        service.ingest("https://doi.org/10.48550/arXiv.1706.03762")

    secret_email = "private.scholar.99@university.edu"
    found = service.search(
        "10.48550/arXiv.1706.03762",
        sources=["unpaywall"],
        filters={"unpaywall_email": secret_email},
    )
    assert found["mode"] == "live"
    assert found["resources"][0]["source"] == "unpaywall"
    assert found["resources"][0]["url"] == "https://arxiv.org/abs/1706.03762"

    # Switching email still hits the DOI-keyed cache, proving email is absent from cache key.
    cached = service.search(
        "10.48550/arXiv.1706.03762",
        sources=["unpaywall"],
        filters={"unpaywall_email": "another.scholar@university.edu"},
    )
    assert cached["mode"] == "cache"

    for cache_file in tmp_path.glob("*.json"):
        raw = cache_file.read_text(encoding="utf-8")
        assert secret_email not in raw
        assert "university.edu" not in raw

    def failing_transport(url, timeout):
        raise OSError(f"upstream failed for {url}")

    err_service = SearchService(cache_dir=tmp_path / "err", transport=failing_transport, min_interval=0)
    degraded = err_service.search(
        "10.48550/arXiv.1706.03762",
        sources=["unpaywall"],
        filters={"unpaywall_email": secret_email},
    )
    assert secret_email not in str(degraded["degraded"])
    assert "[REDACTED]" in str(degraded["degraded"])


def test_tier3_youtube_and_kaggle_opt_in_api_and_curated_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)

    service = SearchService(cache_dir=tmp_path, transport=_multi_host_transport, min_interval=0)
    yt_fallback = service.search("transformer", sources=["youtube"])
    assert yt_fallback["mode"] == "catalog"
    assert yt_fallback["degraded"] == []
    assert yt_fallback["source_modes"] == ["catalog"]
    assert any("YOUTUBE_API_KEY" in n for n in yt_fallback["notes"])
    assert yt_fallback["resources"]
    assert all(r["source"] == "youtube" for r in yt_fallback["resources"])

    kg_fallback = service.search("machine learning", sources=["kaggle"])
    assert kg_fallback["mode"] == "catalog"
    assert kg_fallback["degraded"] == []
    assert kg_fallback["source_modes"] == ["catalog"]
    assert any("KAGGLE_USERNAME" in n for n in kg_fallback["notes"])
    assert kg_fallback["resources"]
    assert all(r["source"] == "kaggle" for r in kg_fallback["resources"])

    yt_secret = "AIzaSySecretTestKeyForYoutube987654"
    kg_user = "kaggle_secret_user"
    kg_key = "kaggle_secret_token_abcdef123456"
    expected_basic = base64.b64encode(f"{kg_user}:{kg_key}".encode("utf-8")).decode("ascii")
    observed_headers: list[dict[str, str] | None] = []

    def auth_checking_transport(url, timeout, *, headers=None):
        observed_headers.append(headers)
        return _multi_host_transport(url, timeout, headers)

    live_service = SearchService(cache_dir=tmp_path / "live", transport=auth_checking_transport, min_interval=0)
    live = live_service.search(
        "transformer",
        sources=["youtube", "kaggle"],
        filters={"youtube_api_key": yt_secret, "kaggle_username": kg_user, "kaggle_key": kg_key},
    )
    assert live["mode"] == "live"
    assert {r["source"] for r in live["resources"]} == {"youtube", "kaggle"}
    assert any(h and h.get("Authorization") == f"Basic {expected_basic}" for h in observed_headers)

    for cache_file in (tmp_path / "live").glob("*.json"):
        content = cache_file.read_text(encoding="utf-8")
        for secret in (yt_secret, kg_user, kg_key, expected_basic):
            assert secret not in content

    def leaky_error_transport(url, timeout, **kwargs):
        raise RuntimeError(f"failed url={url} headers={kwargs.get('headers')}")

    err_service = SearchService(cache_dir=tmp_path / "err2", transport=leaky_error_transport, min_interval=0)
    degraded = err_service.search(
        "transformer",
        sources=["youtube", "kaggle"],
        filters={"youtube_api_key": yt_secret, "kaggle_username": kg_user, "kaggle_key": kg_key},
    )
    joined_errors = " ".join(degraded["degraded"])
    for secret in (yt_secret, kg_user, kg_key, expected_basic):
        assert secret not in joined_errors


@pytest.mark.parametrize(
    "source,query",
    [
        ("bilibili", "深度学习 Transformer"),
        ("zhihu", "扩散模型"),
        ("google-mlcc", "machine learning"),
        ("fast-ai", "diffusion"),
        ("deep-learning-ai", "transformer"),
        ("coursera", "deep learning"),
        ("xuetangx", "Python"),
        ("icourse163", "线性代数"),
    ],
)
def test_tier4_curated_catalog_adapters_and_policy_validation(tmp_path, source, query):
    def forbid_network(*args, **kwargs):
        pytest.fail("Tier 4 catalog adapters must never perform live network scraping")

    service = SearchService(cache_dir=tmp_path, transport=forbid_network, min_interval=0)
    if source == "coursera":
        blocked = service.search(query, sources=[source])
        assert blocked["mode"] == "degraded"
        assert blocked["degraded"] == ['coursera: restricted source requires source_policy="all"']
        assert blocked["resources"] == []

    filters = {"source_policy": "all"} if source == "coursera" else {}
    result = service.search(query, sources=[source], filters=filters)
    assert result["mode"] == "catalog"
    assert result["degraded"] == []
    assert result["resources"]
    for item in result["resources"]:
        assert item["source"] == source
        assert item["url"].startswith("https://")
        assert item["metadata"]["access_policy"] == {"action": "link", "bypass_login": False}
    plan = buildRoadmap(query, {}, result["resources"])
    assert validateSources(plan)["valid"]


@pytest.mark.parametrize(
    "expected_source,url,source_hint,expected_modes",
    [
        ("github", "https://github.com/karpathy/nanoGPT", None, {"live", "cache"}),
        ("arxiv", "https://arxiv.org/abs/1706.03762", None, {"live", "cache"}),
        ("arxiv", "https://arxiv.org/html/math.DG/0211159", None, {"live", "cache"}),
        ("openalex", "https://openalex.org/W2963403868", None, {"live", "cache"}),
        ("semantic-scholar", "https://www.semanticscholar.org/paper/Attention/204e3073870fae3d05bcbc2f6a8e263d9b72e776", None, {"live", "cache"}),
        ("unpaywall", "https://doi.org/10.48550/arXiv.1706.03762", None, {"live", "cache"}),
        ("papers-with-code", "https://paperswithcode.com/paper/attention-is-all-you-need", None, {"degraded"}),
        ("papers-with-code", "https://huggingface.co/papers/1706.03762", "papers-with-code", {"live", "cache"}),
        ("youtube", "https://youtu.be/kCc8FmEb1nY", None, {"live", "cache"}),
        ("youtube", "https://www.youtube.com/playlist?list=PLZHQObOWTQDPD3MizzM2xVFitgF8hE_ab", None, {"live", "cache"}),
        ("bilibili", "https://www.bilibili.com/video/BV1pu411o7BE", None, {"catalog"}),
        ("zhihu", "https://zhuanlan.zhihu.com/p/338817680", None, {"catalog"}),
        ("zhihu", "https://www.zhihu.com/question/432156789/answer/987654321", None, {"degraded"}),
        ("hugging-face", "https://huggingface.co/gpt2", None, {"live", "cache"}),
        ("hugging-face", "https://huggingface.co/openai-community/gpt2", None, {"live", "cache"}),
        ("hugging-face", "https://huggingface.co/datasets/rajpurkar/squad", None, {"live", "cache"}),
        ("hugging-face", "https://huggingface.co/spaces/gradio/hello_world", None, {"live", "cache"}),
        ("kaggle", "https://www.kaggle.com/datasets/cornell-university/arxiv", None, {"live", "cache"}),
        ("kaggle", "https://www.kaggle.com/learn/intro-to-machine-learning", None, {"catalog"}),
        ("mit-ocw", "https://ocw.mit.edu/courses/18-06-linear-algebra-spring-2010/", None, {"live", "cache"}),
        ("google-mlcc", "https://developers.google.com/machine-learning/crash-course/llm", None, {"catalog"}),
        ("fast-ai", "https://course.fast.ai/Lessons/part2.html", None, {"catalog"}),
        ("deep-learning-ai", "https://www.deeplearning.ai/short-courses/how-diffusion-models-work/", None, {"catalog"}),
        ("coursera", "https://www.coursera.org/specializations/deep-learning", None, {"catalog"}),
        ("xuetangx", "https://www.xuetangx.com/course/THU08091000267", None, {"catalog"}),
        ("icourse163", "https://www.icourse163.org/course/BIT-268001", None, {"catalog"}),
    ],
)
def test_ingest_across_all_18_platforms(tmp_path, monkeypatch, expected_source, url, source_hint, expected_modes):
    monkeypatch.setenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", "oa-check@example.edu")
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaTestYoutubeIngestKey0001")
    monkeypatch.setenv("KAGGLE_USERNAME", "kg_ingest_user")
    monkeypatch.setenv("KAGGLE_KEY", "kg_ingest_secret_key_999")
    monkeypatch.setattr(
        adapters,
        "SearchService",
        partial(SearchService, cache_dir=tmp_path, transport=_multi_host_transport, min_interval=0),
    )

    resource = ingestUrl(url, sourceHint=source_hint, fetchMetadata=True)
    assert resource["source"] == expected_source
    assert resource["url"].startswith("https://")
    assert resource["metadata"]["id"].startswith(expected_source + ":")
    assert resource["metadata"]["retrieval_mode"] in expected_modes
    if resource["metadata"]["retrieval_mode"] == "degraded":
        assert resource["trust_score"] == 0.55
        assert resource["metadata"].get("degraded")
        assert resource["metadata"].get("next_action")
    assert validateSources({"phases": [{"resources": [resource]}]})["valid"]


@pytest.mark.parametrize(
    "hostile_url",
    [
        "http://www.bilibili.com/video/BV1pu411o7BE",
        "https://user:pass@huggingface.co/openai-community/gpt2",
        "https://@github.com/karpathy/nanoGPT",
        "https://www.coursera.org:8443/learn/ml",
        "https://www.coursera.org:99999/learn/ml",
        "https://[::1/abs/1706.03762",
        "https://[::1]/abs/1706.03762",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/video/BV1pu411o7BE",
        "https://localhost/video/BV1pu411o7BE",
        "https://sub.localhost/video/BV1pu411o7BE",
        "https://internal.local/video/BV1pu411o7BE",
        "https://huggingface.co/./.",
        "https://huggingface.co/%2e/%2e",
        "https://github.com/karpathy//nanoGPT",
        "https://github.com/karpathy%2fnanoGPT",
        "https://github.com/karpathy/nanoGPT)[evil](https://evil.example",
        "https://developers.google.com/machine-learning/../admin",
        "https://bilibili.com.evil.example/video/BV1pu411o7BE",
        "https://127.0.0.1/video/BV1pu411o7BE",
        "https://www.bilibili.com/",
        "https://www.coursera.org/",
        "https://huggingface.co/models",
        "https://huggingface.co/tasks",
    ],
)
def test_ingest_rejects_hostile_and_bare_homepage_urls(tmp_path, hostile_url):
    service = SearchService(cache_dir=tmp_path, transport=_multi_host_transport, min_interval=0)
    with pytest.raises(ValueError):
        service.ingest(hostile_url)


def test_url_safety_validation_and_bypass_resistant_scrubbing():
    assert {"unpaywall_email", "youtube_api_key", "kaggle_username", "kaggle_key", "s2_api_key"} == set(
        SENSITIVE_FILTER_KEYS
    )
    assert {"key", "api_key", "apikey", "token", "access_token", "email", "password", "secret"} == set(
        SENSITIVE_QUERY_KEYS
    )

    # Valid DOI with balanced parentheses is allowed
    valid_doi_url = "https://doi.org/10.1016/S0140-6736(00)04569-X"
    assert validate_public_https_url(valid_doi_url).hostname == "doi.org"

    for unsafe in [
        None,
        "",
        "https://example.com/" + "a" * 2050,
        "https://example.com/a b",
        "https://example.com/a\nb",
        "https://example.com/a\x00b",
        "https://example.com/a[b]c",
        "https://example.com/a<b>c",
        "https://example.com/a)(b",
        "https://example.com/a)b",
        "https://example.com/a(b",
        "https://[::1",
        "https://example.com:badport/x",
        "https://example.com:99999/x",
        "http://example.com/x",
        "https://example.com:8443/x",
        "https://user:pw@example.com/x",
        "https://localhost/x",
        "https://api.localhost/x",
        "https://box.local/x",
        "https://127.0.0.1/x",
        "https://[::1]/x",
        "https://169.254.169.254/x",
        "https://10.1.2.3/x",
        "https://huggingface.co/./.",
        "https://example.com//double",
        "https://example.com/a%2fb",
        "https://example.com/a%5cb",
        "https://example.com/%2e%2e/secret",
    ]:
        with pytest.raises(UnsafeUrlError):
            validate_public_https_url(unsafe)  # type: ignore[arg-type]

    sanitized = sanitize_url_query_secrets(
        "https://www.googleapis.com/youtube/v3/search?part=snippet&key=AIzaSecret123&q=ml"
    )
    assert "AIzaSecret123" not in sanitized
    assert "key=[REDACTED]" in sanitized
    assert "part=snippet" in sanitized

    tuple_err = URLError((1001, "socket failure"))
    assert "1001" in safe_exc_text(tuple_err) and "socket failure" in safe_exc_text(tuple_err)

    # Short KAGGLE_USERNAME must never slice KAGGLE_KEY, Base64, or [REDACTED]
    short_user = "ab"
    long_key = "ab+secret/key=999"
    b64_token = base64.b64encode(f"{short_user}:{long_key}".encode("utf-8")).decode("ascii")
    lower_pct = quote(long_key, safe="").lower()
    double_pct = quote(quote_plus(long_key), safe="")
    leaky_blob = (
        f'Authorization: "Basic {b64_token}" '
        f"x-api-key: s2_tok_xyz "
        f"url=https://example.com?api_key=other_tok&email=user%40edu.cn "
        f"raw={long_key} lower={lower_pct} dbl={double_pct}"
    )
    cleaned = scrub_secrets(leaky_blob, [short_user, long_key, "REDACTED"])
    for forbidden in (long_key, b64_token, lower_pct, double_pct, "s2_tok_xyz", "other_tok", "user%40edu.cn", "secret/key"):
        assert forbidden not in cleaned
    assert "[REDACTED]" in cleaned


def test_s2_api_key_and_429_bulk_fallback_and_cache_isolation(tmp_path, monkeypatch):
    monkeypatch.delenv("S2_API_KEY", raising=False)
    calls: list[tuple[str, dict[str, str] | None]] = []

    bulk_payload = json.dumps(
        {
            "data": [
                {"paperId": f"paper_{idx:04d}", "title": f"Transformer Paper {idx}", "citationCount": 100 - idx}
                for idx in range(5)
            ]
        }
    ).encode("utf-8")

    def s2_transport(url, timeout, headers=None):
        calls.append((url, headers))
        if "/paper/search/bulk" in url:
            return Response(200, bulk_payload, url)
        if not headers or "x-api-key" not in headers:
            return Response(429, b"", url)
        return Response(200, S2_SEARCH_FIXTURE, url)

    service = SearchService(cache_dir=tmp_path, transport=s2_transport, min_interval=0)
    fallback_res = service.search("transformer", sources=["semantic-scholar"], filters={"pages": 2, "page_size": 2})
    assert fallback_res["mode"] == "live"
    assert [r["metadata"]["id"] for r in fallback_res["resources"]] == [
        "semantic-scholar:paper_0000",
        "semantic-scholar:paper_0001",
        "semantic-scholar:paper_0002",
        "semantic-scholar:paper_0003",
    ]
    assert any("/paper/search/bulk?" in u for u, _ in calls)

    keyed_res = service.search(
        "attention",
        sources=["semantic-scholar"],
        filters={"s2_api_key": "S2_SUPER_SECRET_KEY"},
    )
    assert keyed_res["mode"] == "live"
    assert any(h and h.get("x-api-key") == "S2_SUPER_SECRET_KEY" for _, h in calls)

    # Verify cache isolation between papers-with-code and hugging-face:papers on identical upstream URL
    iso_service = SearchService(cache_dir=tmp_path / "iso", transport=_multi_host_transport, min_interval=0)
    pwc = iso_service.search("transformer", sources=["papers-with-code"])
    hfp = iso_service.search("transformer", sources=["hugging-face"], filters={"hf_kind": "papers"})
    assert pwc["resources"][0]["source"] == "papers-with-code"
    assert hfp["resources"][0]["source"] == "hugging-face"

    # Verify Kaggle per-user cache isolation
    kg_calls: list[str] = []

    def kg_transport(url, timeout, headers=None):
        kg_calls.append(headers["Authorization"] if headers else "")
        return Response(200, KAGGLE_FIXTURE, url)

    kg_svc = SearchService(cache_dir=tmp_path / "kg_iso", transport=kg_transport, min_interval=0)
    kg_svc.search("arxiv", sources=["kaggle"], filters={"kaggle_username": "alice", "kaggle_key": "k1"})
    kg_svc.search("arxiv", sources=["kaggle"], filters={"kaggle_username": "bob", "kaggle_key": "k2"})
    assert len(kg_calls) == 2


def test_arxiv_query_sanitization_kaggle_pagination_and_resilience(tmp_path, monkeypatch):
    seen_urls: list[str] = []

    def tracking_transport(url, timeout, headers=None):
        seen_urls.append(url)
        if "www.kaggle.com" in url:
            q = parse_qs(urlsplit(url).query)
            pg = int(q["page"][0])
            items = [
                {"ref": f"org/ds-{pg}-{i}", "title": f"Dataset {pg}-{i}", "totalVotes": 10, "usabilityRating": 0.8}
                for i in range(20)
            ]
            return Response(200, json.dumps(items).encode("utf-8"), url)
        return _multi_host_transport(url, timeout, headers)

    service = SearchService(cache_dir=tmp_path, transport=tracking_transport, min_interval=0)

    # Blank query does not send network requests
    empty = service.search("   ", sources=["arxiv", "github"])
    assert empty["mode"] == "degraded"
    assert seen_urls == []

    # Boolean operator sanitization for arXiv
    sanitized = service.search("NOT transformer AND", sources=["arxiv"])
    assert sanitized["mode"] == "live"
    arxiv_q = parse_qs(urlsplit(seen_urls[-1]).query)["search_query"][0]
    assert arxiv_q == "all:transformer"

    # Kaggle pagination with size > 20 does not prematurely break on page 1 when upstream returns 20 items, and honors start page
    kg_paged = service.search(
        "transformer",
        sources=["kaggle"],
        filters={"kaggle_username": "u1", "kaggle_key": "k1", "pages": 2, "page_size": 25, "page": 2},
    )
    assert kg_paged["mode"] == "live"
    assert len(kg_paged["resources"]) == 40
    kg_pages = [parse_qs(urlsplit(u).query)["page"] for u in seen_urls if "www.kaggle.com" in u]
    assert kg_pages == [["2"], ["3"]]

    # Invalid filter values degrade cleanly without crashing
    for bad_filters in [
        {"pages": float("nan")},
        {"pages": float("inf")},
        {"page_size": "ten"},
        {"pages": True},
        {"page": -1},
    ]:
        bad_res = service.search("transformer", sources=["github"], filters=bad_filters)
        assert bad_res["mode"] == "degraded"
        assert bad_res["resources"] == []

    # Partial batch corruption keeps valid items when len(items) > 1
    mixed_github = json.dumps(
        {
            "items": [
                {"id": -1, "full_name": "invalid"},
                {"id": 77, "full_name": "valid/repo", "topics": ["python"], "stargazers_count": 10},
            ]
        }
    ).encode("utf-8")
    batch_svc = SearchService(
        cache_dir=tmp_path / "batch",
        transport=lambda u, t: Response(200, mixed_github, u),
        min_interval=0,
    )
    batch_res = batch_svc.search("python", sources=["github"])
    assert batch_res["mode"] == "live"
    assert [r["title"] for r in batch_res["resources"]] == ["valid/repo"]

    # Deeply nested JSON triggering RecursionError degrades cleanly
    deep_json = (b"[" * 4000) + (b"]" * 4000)
    deep_svc = SearchService(
        cache_dir=tmp_path / "deep",
        transport=lambda u, t: Response(200, deep_json, u),
        min_interval=0,
    )
    deep_res = deep_svc.search("python", sources=["github"])
    assert deep_res["mode"] == "degraded"

    # Poisoned cache timestamps (bool, future) and invalid Resource fields trigger clean live refetch
    cache_svc = SearchService(cache_dir=tmp_path / "cache_hard", transport=_multi_host_transport, min_interval=0)
    cache_svc.search("transformer", sources=["github"])
    cache_file = next((tmp_path / "cache_hard").glob("*.json"))
    valid_snapshot = json.loads(cache_file.read_text(encoding="utf-8"))
    for bad_cache in [
        {**valid_snapshot, "timestamp": True},
        {**valid_snapshot, "timestamp": valid_snapshot["timestamp"] + 3600},
        {**valid_snapshot, "resources": [{**valid_snapshot["resources"][0], "trust_score": True}]},
        {**valid_snapshot, "resources": [{**valid_snapshot["resources"][0], "prerequisites": [123]}]},
        {**valid_snapshot, "resources": [{**valid_snapshot["resources"][0], "license_or_access_note": None}]},
        {**valid_snapshot, "resources": [{**valid_snapshot["resources"][0], "estimated_time": 5}]},
    ]:
        cache_file.write_text(json.dumps(bad_cache), encoding="utf-8")
        refetched = cache_svc.search("transformer", sources=["github"])
        assert refetched["mode"] == "live"

    # HTTPError in public_get closes underlying response stream cleanly
    closed_flag = {"closed": False}

    class DummyFP(io.BytesIO):
        def close(self):
            closed_flag["closed"] = True
            super().close()

    class FailingOpener:
        def open(self, request, timeout=None):
            raise HTTPError(request.full_url, 429, "Too Many Requests", {}, DummyFP(b"rate limit"))

    monkeypatch.setattr(adapters, "build_opener", lambda *args, **kwargs: FailingOpener())
    resp = public_get("https://api.github.com/repos/karpathy/nanoGPT", timeout=1)
    assert resp.status == 429
    assert closed_flag["closed"] is True

    # MIT Open Learning Library URL accepted by mit-ocw parser and unmatched OCW URL degrades honestly
    oll_payload = json.dumps(
        {
            "results": [
                {
                    "id": 88,
                    "title": "MIT Scholar Calculus",
                    "url": "https://openlearninglibrary.mit.edu/courses/course-v1-mitx-18-01/",
                }
            ]
        }
    ).encode("utf-8")
    oll_svc = SearchService(
        cache_dir=tmp_path / "oll",
        transport=lambda u, t: Response(200, oll_payload, u),
        min_interval=0,
    )
    assert oll_svc.search("calculus", sources=["mit-ocw"])["resources"][0]["url"].startswith(
        "https://openlearninglibrary.mit.edu/"
    )
    unmatched_ocw = oll_svc.ingest("https://ocw.mit.edu/courses/6-006-introduction-to-algorithms/")
    assert unmatched_ocw["metadata"]["retrieval_mode"] == "degraded"
    assert unmatched_ocw["trust_score"] == 0.55


def test_cli_parse_sources_supports_all_and_short_aliases():
    open_ids = {s.id for s in SourceRegistry.default().discover(source_policy="open")}
    all_ids = set(SourceRegistry.default().sources)
    assert _parse_sources("all") == open_ids
    assert "coursera" not in open_ids
    assert _parse_sources("all-sources") == open_ids
    assert _parse_sources("all-sources", source_policy="all") == all_ids
    assert _parse_sources("s2,ocw,mlcc,dlai,fastai,mooc,bili,pwc,hf") == {
        "semantic-scholar",
        "mit-ocw",
        "google-mlcc",
        "deep-learning-ai",
        "fast-ai",
        "icourse163",
        "bilibili",
        "papers-with-code",
        "hugging-face",
    }


def test_new_adapters_pagination_dedup_redirect_size_and_user_agent(tmp_path):
    seen_openalex: list[dict[str, list[str]]] = []

    def paged_transport(url, timeout):
        seen_openalex.append(parse_qs(urlsplit(url).query))
        return Response(200, OPENALEX_SEARCH_FIXTURE, url)

    service = SearchService(cache_dir=tmp_path / "paged", transport=paged_transport, min_interval=0)
    paged = service.search("transformer", sources=["openalex"], filters={"pages": 2, "page_size": 1})
    assert [q["page"] for q in seen_openalex] == [["1"], ["2"]]
    assert len(paged["resources"]) == 1
    assert paged["resources"][0]["metadata"]["id"] == "openalex:W2963403868"

    redirect_svc = SearchService(
        cache_dir=tmp_path / "redir",
        transport=lambda u, t: Response(200, OPENALEX_SEARCH_FIXTURE, "https://evil.example/redirect"),
        min_interval=0,
    )
    redir = redirect_svc.search("transformer", sources=["openalex"])
    assert redir["mode"] == "degraded"
    assert "redirect" in redir["degraded"][0].lower()

    oversize_svc = SearchService(
        cache_dir=tmp_path / "big",
        transport=lambda u, t: Response(200, b"x" * 2_000_001, u),
        min_interval=0,
    )
    big = oversize_svc.search("transformer", sources=["semantic-scholar"])
    assert big["mode"] == "degraded"
    assert "too large" in big["degraded"][0].lower()

    assert adapters.USER_AGENT == (
        "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
    )


def test_single_packaged_registry_and_18_source_full_coverage():
    repo_root = Path(__file__).resolve().parent.parent
    assert not (repo_root / "source-registry.yaml").exists()
    assert not (repo_root / "scripts" / "sync_capability_docs.py").exists()
    assert not (repo_root / "knowledge" / "ai-cs-taxonomy.yaml").exists()

    registry_path = default_registry_path()
    assert registry_path == repo_root / "fields_study_flow" / "source-registry.yaml"
    registry = SourceRegistry.default()
    assert len(registry.sources) == 18
    assert ADAPTER_MODES == SOURCES_ADAPTER_MODES
    assert set(registry.sources) == set(ADAPTER_MODES)
    assert LIVE_SOURCES == {
        "github",
        "arxiv",
        "openalex",
        "semantic-scholar",
        "hugging-face",
        "papers-with-code",
        "mit-ocw",
    }
    assert CONDITIONAL_API_SOURCES == {"unpaywall", "youtube", "kaggle"}
    assert CATALOG_LINK_SOURCES == {
        "bilibili",
        "zhihu",
        "google-mlcc",
        "fast-ai",
        "deep-learning-ai",
        "coursera",
        "xuetangx",
        "icourse163",
    }
    for source_id, expected_mode in ADAPTER_MODES.items():
        if source_id in LIVE_SOURCES:
            assert adapter_status(source_id) == "implemented"
        elif source_id in CONDITIONAL_API_SOURCES:
            assert adapter_status(source_id) == "conditional-api"
        else:
            assert adapter_status(source_id) == "catalog-link"
        assert adapter_mode(source_id) == expected_mode


def test_automatic_search_sets_selection_origin_while_ingest_stays_explicit(tmp_path, monkeypatch):
    monkeypatch.setenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", "oa-check@example.edu")
    service = SearchService(cache_dir=tmp_path, transport=_multi_host_transport, min_interval=0)

    searched = service.search(
        "10.48550/arXiv.1706.03762",
        sources=["arxiv", "unpaywall", "youtube", "bilibili"],
    )
    assert searched["resources"]
    assert all(
        item["metadata"].get("selection_origin") == "automatic_search"
        for item in searched["resources"]
    )

    unrelated_plan = buildRoadmap("生态学：比较遮阴对传粉昆虫到访的影响", {}, searched["resources"])
    assert unrelated_plan["resource_match"] == "no_matching_resources"
    assert all(not phase["resources"] for phase in unrelated_plan["phases"])
    assert len(unrelated_plan["supplemental_resources"]) == len(searched["resources"])

    for url in (
        "https://arxiv.org/abs/1706.03762",
        "https://doi.org/10.48550/arXiv.1706.03762",
        "https://www.bilibili.com/video/BV1pu411o7BE",
    ):
        ingested = service.ingest(url)
        assert ingested["metadata"].get("selection_origin") != "automatic_search"
