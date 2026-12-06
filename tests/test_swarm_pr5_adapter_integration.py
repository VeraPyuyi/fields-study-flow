"""Cross-feature integration tests: Upstream PR #5 roadmap filtering x 18-source adapters."""
from __future__ import annotations

from functools import partial
import json
from urllib.parse import urlsplit

import pytest

from fields_study_flow import sources_adapters as adapters
from fields_study_flow.cli import _parse_sources
from fields_study_flow.concepts import concept_id
from fields_study_flow.mcp_tools import buildRoadmap, ingestUrl, validateSources
from fields_study_flow.models import LearnerProfile, Resource
from fields_study_flow.platform_catalogs import ADAPTER_MODES, PLATFORM_CATALOGS
from fields_study_flow.prerequisites import GRAPH
from fields_study_flow.roadmap import build_roadmap
from fields_study_flow.sources import SourceRegistry
from fields_study_flow.sources_adapters import Response, SearchService

ATOM_FIXTURE = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry>
  <id>http://arxiv.org/abs/1706.03762v5</id>
  <title>Attention Is All You Need</title>
  <summary>Transformer architecture based solely on attention mechanisms in deep learning.</summary>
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
                "topics": ["transformer", "llm", "python"],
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
        "topics": ["transformer", "llm", "python"],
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
                "concepts": [
                    {"display_name": "Transformer"},
                    {"display_name": "Deep learning"},
                    {"display_name": "Python"},
                ],
            }
        ]
    }
).encode("utf-8")

OPENALEX_ECOLOGY_WORK_FIXTURE = json.dumps(
    {
        "id": "https://openalex.org/W4390012345",
        "display_name": "Canopy Shade Microclimate and Pollinator Visitation Networks",
        "publication_year": 2025,
        "cited_by_count": 19,
        "doi": "https://doi.org/10.1000/ecology.2025.01",
        "open_access": {"is_oa": True, "oa_url": "https://openalex.org/W4390012345"},
        "concepts": [{"display_name": "Ecology"}, {"display_name": "Pollination"}],
    }
).encode("utf-8")

OPENALEX_AI_WORK_FIXTURE = json.dumps(
    {
        "id": "https://openalex.org/W2963403868",
        "display_name": "Attention Is All You Need",
        "publication_year": 2017,
        "cited_by_count": 120000,
        "doi": "https://doi.org/10.48550/arXiv.1706.03762",
        "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/abs/1706.03762"},
        "concepts": [{"display_name": "Transformer"}],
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

HF_MODELS_FIXTURE = json.dumps(
    [{"id": "openai-community/gpt2", "downloads": 500000, "likes": 2500, "tags": ["transformer", "python"]}]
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

MIT_OCW_FIXTURE = json.dumps(
    {
        "results": [
            {
                "id": 2451,
                "readable_id": "6.S191+spring_2024",
                "title": "Introduction to Deep Learning and Transformer Models",
                "description": "Foundations of deep learning, attention, and transformer architectures in Python.",
                "url": "https://ocw.mit.edu/courses/6-s191-introduction-to-deep-learning/",
                "topics": [{"name": "Deep Learning"}, {"name": "Machine Learning"}],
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

YOUTUBE_FIELD_VIDEO_FIXTURE = json.dumps(
    {
        "items": [
            {
                "id": "dQw4w9WgXcQ",
                "snippet": {
                    "title": "Field Protocol Recording: Pollinator Quadrat Observation",
                    "channelTitle": "Open Field Lab",
                    "description": "Timestamped field protocol walkthrough for lab replication.",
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


def _mock_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if host == "api.github.com":
        return Response(200, GITHUB_SEARCH_FIXTURE if "/search/" in path else GITHUB_REPO_FIXTURE, url)
    if host == "export.arxiv.org":
        return Response(200, ATOM_FIXTURE, url)
    if host == "api.openalex.org":
        if path.endswith("/w4390012345"):
            return Response(200, OPENALEX_ECOLOGY_WORK_FIXTURE, url)
        if "/works/w" in path:
            return Response(200, OPENALEX_AI_WORK_FIXTURE, url)
        return Response(200, OPENALEX_SEARCH_FIXTURE, url)
    if host == "api.semanticscholar.org":
        return Response(200, S2_SEARCH_FIXTURE, url)
    if host == "huggingface.co":
        if path.startswith("/api/papers/search"):
            return Response(200, PWC_SEARCH_FIXTURE, url)
        return Response(200, HF_MODELS_FIXTURE, url)
    if host == "api.learn.mit.edu":
        return Response(200, MIT_OCW_FIXTURE, url)
    if host == "api.unpaywall.org":
        return Response(200, UNPAYWALL_FIXTURE, url)
    if host == "www.googleapis.com":
        return Response(200, YOUTUBE_SEARCH_FIXTURE if "/search" in path else YOUTUBE_FIELD_VIDEO_FIXTURE, url)
    if host == "www.kaggle.com":
        return Response(200, KAGGLE_FIXTURE, url)
    raise AssertionError(f"Unexpected network call in offline test: {url}")


ALL_18_SOURCE_CASES = [
    ("github", "transformer", {}),
    ("arxiv", "transformer", {}),
    ("openalex", "transformer", {}),
    ("semantic-scholar", "transformer", {}),
    ("unpaywall", "attention 10.48550/arXiv.1706.03762", {"unpaywall_email": "qa@example.edu"}),
    ("papers-with-code", "transformer", {}),
    ("youtube", "transformer", {}),
    ("bilibili", "transformer", {}),
    ("zhihu", "transformer", {}),
    ("hugging-face", "transformer", {}),
    ("kaggle", "transformer", {}),
    ("mit-ocw", "transformer", {}),
    ("google-mlcc", "transformer", {}),
    ("fast-ai", "transformer", {}),
    ("deep-learning-ai", "transformer", {}),
    ("coursera", "transformer", {"source_policy": "all"}),
    ("xuetangx", "transformer", {}),
    ("icourse163", "transformer", {}),
]


@pytest.mark.parametrize(
    "ecology_goal",
    [
        "生态学：比较遮阴对传粉昆虫到访的影响",
        "Study the effect of shade on the number of pollinator visits",
    ],
)
def test_ecology_multisource_search_routes_unrelated_candidates_to_supplemental(
    tmp_path, monkeypatch, ecology_goal
):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)

    service = SearchService(cache_dir=tmp_path, transport=_mock_transport, min_interval=0)
    sources = [
        "openalex",
        "arxiv",
        "github",
        "mit-ocw",
        "youtube",
        "kaggle",
        "bilibili",
        "fast-ai",
        "google-mlcc",
    ]
    retrieval = service.search(ecology_goal, sources=sources)
    assert retrieval["resources"], "Expected mock live adapters (including openalex) to return unrelated AI candidates"
    assert retrieval["mode"] == "mixed"
    assert retrieval["degraded"] == []
    assert any(r["source"] == "openalex" for r in retrieval["resources"])
    assert all(
        r["metadata"].get("selection_origin") == "automatic_search"
        for r in retrieval["resources"]
    ), "All non-offline SearchService.search candidates must stamp selection_origin='automatic_search'"

    resources = [Resource(**r) for r in retrieval["resources"]]
    plan = build_roadmap(LearnerProfile(goal=ecology_goal), resources)

    assert plan["resource_match"] == "no_matching_resources"
    assert plan["prerequisites"] == []
    assert plan["schedule"]["items"] == []
    assert plan["schedule"]["estimated_hours"] is None
    assert plan["schedule"]["total_weeks"] is None
    assert plan["schedule"]["deadline_feasible"] is None
    assert all(not phase["resources"] and not phase["checkpoints"] for phase in plan["phases"])
    assert len(plan["supplemental_resources"]) == len(retrieval["resources"])
    assert any(r["source"] == "openalex" for r in plan["supplemental_resources"])
    assert validateSources(plan) == {"valid": True, "issues": []}


def test_sources_all_returns_mixed_and_skips_non_doi_unpaywall_cleanly(tmp_path, monkeypatch):
    monkeypatch.delenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", raising=False)
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)

    service = SearchService(cache_dir=tmp_path, transport=_mock_transport, min_interval=0)
    open_sources = sorted(_parse_sources("all"))
    assert "unpaywall" in open_sources
    assert "coursera" not in open_sources

    retrieval = service.search("transformer", sources=open_sources)
    assert retrieval["mode"] == "mixed"
    assert retrieval["degraded"] == []
    assert retrieval["skipped_sources"] == ["unpaywall"]
    assert any("YOUTUBE_API_KEY" in note for note in retrieval["notes"])
    assert any("KAGGLE_USERNAME" in note for note in retrieval["notes"])

    restricted_attempt = service.search("transformer", sources=["coursera"])
    assert restricted_attempt["mode"] == "degraded"
    assert restricted_attempt["degraded"] == ['coursera: restricted source requires source_policy="all"']
    assert restricted_attempt["resources"] == []


def test_offline_mode_supports_course_cn_and_video_cn_source_filters(tmp_path):
    service = SearchService(cache_dir=tmp_path, transport=_mock_transport, min_interval=0)
    xuetang_offline = service.search("理解 Transformer", sources=["xuetangx"], offline=True)
    assert xuetang_offline["mode"] == "offline"
    assert any(r["source"] == "course" for r in xuetang_offline["resources"])

    video_cn_offline = service.search("扩散模型", sources=["video-cn"], offline=True)
    assert video_cn_offline["mode"] == "offline"
    assert video_cn_offline["resources"]
    assert all(r["source"] == "bilibili" for r in video_cn_offline["resources"])


def test_catalog_link_and_opt_in_fallback_candidates_do_not_pollute_non_ai_roadmap(
    tmp_path, monkeypatch
):
    """Even when catalog-link / opt-in-api fallback sources return AI entries, automatic_search keeps them out of non-AI plans."""
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)

    service = SearchService(cache_dir=tmp_path, transport=_mock_transport, min_interval=0)
    noisy_batch = service.search(
        "transformer",
        sources=["openalex", "youtube", "kaggle", "bilibili", "fast-ai", "google-mlcc"],
    )
    returned_sources = {r["source"] for r in noisy_batch["resources"]}
    assert returned_sources == {"openalex", "youtube", "kaggle", "bilibili", "fast-ai", "google-mlcc"}
    assert all(r["metadata"].get("selection_origin") == "automatic_search" for r in noisy_batch["resources"])

    plan = build_roadmap(
        LearnerProfile(goal="生态学：森林冠层遮阴与花蜜分泌速率实验"),
        [Resource(**r) for r in noisy_batch["resources"]],
    )
    assert plan["resource_match"] == "no_matching_resources"
    assert plan["prerequisites"] == []
    assert all(not phase["resources"] for phase in plan["phases"])
    assert {r["source"] for r in plan["supplemental_resources"]} == returned_sources


def test_all_18_sources_covered_by_single_source_cases():
    registered_ids = set(SourceRegistry.default().sources)
    assert len(registered_ids) == 18
    assert set(ADAPTER_MODES) == registered_ids
    assert {sid for sid, _, _ in ALL_18_SOURCE_CASES} == registered_ids


@pytest.mark.parametrize("source_id,topic,extra_filters", ALL_18_SOURCE_CASES)
def test_each_of_18_sources_feeds_build_roadmap_without_unknown_prereqs_or_cycles(
    tmp_path, monkeypatch, source_id, topic, extra_filters
):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", raising=False)

    service = SearchService(cache_dir=tmp_path / source_id, transport=_mock_transport, min_interval=0)
    retrieval = service.search(topic, sources=[source_id], filters=dict(extra_filters))

    assert retrieval["resources"], f"Expected non-empty search results for single source {source_id}"
    assert all(r["source"] == source_id for r in retrieval["resources"])
    assert all(r["metadata"].get("selection_origin") == "automatic_search" for r in retrieval["resources"])

    batch_concepts = {concept_id(c) for r in retrieval["resources"] for c in r.get("concepts", [])}
    for item in retrieval["resources"]:
        for dep in item.get("prerequisites", []):
            assert concept_id(dep) in set(GRAPH) | batch_concepts, (
                f"{source_id} item {item['title']!r} declares unresolvable prerequisite {dep!r}"
            )

    plan = build_roadmap(
        LearnerProfile(goal=topic, weekly_hours=6),
        [Resource(**r) for r in retrieval["resources"]],
    )
    phase_resources = [r for phase in plan["phases"] for r in phase["resources"]]
    assert plan["resource_match"] == "matched"
    assert phase_resources, f"Expected {source_id} resources to be scheduled into phases"
    assert validateSources(plan) == {"valid": True, "issues": []}


@pytest.mark.parametrize(
    "source_id,topic,extra_filters",
    [
        ("youtube", "transformer", {"youtube_api_key": "AIzaSyMockLiveYoutubeKey123"}),
        ("kaggle", "transformer", {"kaggle_username": "qa_user", "kaggle_key": "qa_secret_token"}),
        ("fast-ai", "diffusion", {}),
        ("zhihu", "ppo", {}),
        ("xuetangx", "linear algebra", {}),
        ("icourse163", "python", {}),
    ],
)
def test_opt_in_live_modes_and_isolated_catalog_entries_pass_roadmap_and_validation(
    tmp_path, source_id, topic, extra_filters
):
    service = SearchService(cache_dir=tmp_path / f"extra-{source_id}", transport=_mock_transport, min_interval=0)
    retrieval = service.search(topic, sources=[source_id], filters=dict(extra_filters))
    assert retrieval["resources"]
    assert all(r["metadata"].get("selection_origin") == "automatic_search" for r in retrieval["resources"])

    plan = build_roadmap(
        LearnerProfile(goal=topic, weekly_hours=6),
        [Resource(**r) for r in retrieval["resources"]],
    )
    assert plan["resource_match"] == "matched"
    assert validateSources(plan) == {"valid": True, "issues": []}


def test_every_platform_catalog_entry_has_graph_safe_prerequisites():
    for source_id, entries in PLATFORM_CATALOGS.items():
        assert entries, f"Catalog for {source_id} must not be empty"
        for entry in entries:
            entry_prereqs = getattr(entry, "prerequisites", ())
            for dep in entry_prereqs:
                assert concept_id(dep) in GRAPH, (
                    f"{source_id} catalog entry {entry.item_id} has prerequisite {dep!r} outside prerequisites.GRAPH; "
                    f"single-source retrieval (--sources {source_id}) would fail order_resources with unknown prerequisite(s)."
                )


@pytest.mark.parametrize(
    "expected_source,url,use_youtube_api_key",
    [
        ("openalex", "https://openalex.org/W4390012345", False),
        ("mit-ocw", "https://ocw.mit.edu/courses/7-016-introductory-biology-fall-2018/", False),
        ("bilibili", "https://www.bilibili.com/video/BV1xx411c7mD", False),
        ("youtube", "https://www.youtube.com/watch?v=dQw4w9WgXcQ", True),
        ("youtube", "https://youtu.be/dQw4w9WgXcQ", False),
    ],
)
def test_explicit_ingest_url_stays_in_phases_for_non_ai_goal(
    tmp_path, monkeypatch, expected_source, url, use_youtube_api_key
):
    if use_youtube_api_key:
        monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaSyMockYoutubeIngestKey001")
    else:
        monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.setattr(
        adapters,
        "SearchService",
        partial(SearchService, cache_dir=tmp_path, transport=_mock_transport, min_interval=0),
    )

    ingested = ingestUrl(url, fetchMetadata=True)
    assert ingested["source"] == expected_source
    assert ingested["metadata"].get("selection_origin") not in {"automatic_search", "offline_catalog"}

    plan = buildRoadmap("跨学科实验复盘", {}, [ingested])
    phase_resources = [r for phase in plan["phases"] for r in phase["resources"]]

    assert plan["resource_match"] == "matched"
    assert [r["url"] for r in phase_resources] == [ingested["url"]]
    assert plan["supplemental_resources"] == []
    assert plan["prerequisites"] == []
    assert validateSources(plan) == {"valid": True, "issues": []}


def test_combined_explicit_ingests_kept_while_unrelated_auto_candidates_deferred(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaSyMockYoutubeIngestKey002")
    patched_cls = partial(SearchService, cache_dir=tmp_path, transport=_mock_transport, min_interval=0)
    monkeypatch.setattr(adapters, "SearchService", patched_cls)

    explicit_urls = [
        "https://openalex.org/W4390012345",
        "https://ocw.mit.edu/courses/7-016-introductory-biology-fall-2018/",
        "https://www.bilibili.com/video/BV1xx411c7mD",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ]
    explicit_items = [ingestUrl(u, fetchMetadata=True) for u in explicit_urls]
    auto_items = patched_cls().search("transformer", sources=["openalex", "fast-ai"])["resources"]

    plan = build_roadmap(
        LearnerProfile(goal="跨学科实验复盘"),
        [Resource(**item) for item in (*explicit_items, *auto_items)],
    )
    scheduled_urls = {r["url"] for phase in plan["phases"] for r in phase["resources"]}
    supplemental_urls = {r["url"] for r in plan["supplemental_resources"]}

    assert plan["resource_match"] == "matched"
    assert scheduled_urls == {item["url"] for item in explicit_items}
    assert supplemental_urls == {item["url"] for item in auto_items}
    assert plan["prerequisites"] == []
    assert validateSources(plan) == {"valid": True, "issues": []}


def test_unpaywall_shared_cache_does_not_leak_automatic_search_into_explicit_ingest(
    tmp_path, monkeypatch
):
    """Search and ingest on Unpaywall share the DOI cache key; search origin must not poison cached ingest."""
    monkeypatch.setenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", "qa-cache@example.edu")
    patched_cls = partial(SearchService, cache_dir=tmp_path, transport=_mock_transport, min_interval=0)
    monkeypatch.setattr(adapters, "SearchService", patched_cls)

    search_out = patched_cls().search("attention 10.48550/arXiv.1706.03762", sources=["unpaywall"])
    assert search_out["resources"][0]["metadata"].get("selection_origin") == "automatic_search"

    ingested = ingestUrl("https://doi.org/10.48550/arXiv.1706.03762", fetchMetadata=True)
    assert ingested["metadata"]["retrieval_mode"] == "cache"
    assert ingested["metadata"].get("selection_origin") not in {"automatic_search", "offline_catalog"}
    assert ingested["metadata"].get("target_paper") is True

    plan = build_roadmap(LearnerProfile(goal="跨学科实验复盘"), [Resource(**ingested)])
    assert plan["resource_match"] == "matched"
    assert [r["url"] for phase in plan["phases"] for r in phase["resources"]] == [ingested["url"]]
    assert plan["supplemental_resources"] == []


def test_catalog_matched_url_ingest_stays_explicit_after_catalog_search(
    tmp_path, monkeypatch
):
    """Ingesting a URL that matches a curated CatalogEntry must remain explicit (not automatic_search)."""
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    patched_cls = partial(SearchService, cache_dir=tmp_path, transport=_mock_transport, min_interval=0)
    monkeypatch.setattr(adapters, "SearchService", patched_cls)

    search_out = patched_cls().search("transformer", sources=["bilibili", "youtube"])
    assert all(r["metadata"].get("selection_origin") == "automatic_search" for r in search_out["resources"])

    bili = ingestUrl("https://www.bilibili.com/video/BV1pu411o7BE", fetchMetadata=True)
    yt = ingestUrl("https://youtu.be/kCc8FmEb1nY", fetchMetadata=True)
    for item in (bili, yt):
        assert item["metadata"].get("selection_origin") not in {"automatic_search", "offline_catalog"}

    plan = build_roadmap(LearnerProfile(goal="跨学科实验复盘"), [Resource(**bili), Resource(**yt)])
    scheduled_urls = {r["url"] for phase in plan["phases"] for r in phase["resources"]}
    assert plan["resource_match"] == "matched"
    assert scheduled_urls == {bili["url"], yt["url"]}
    assert plan["supplemental_resources"] == []
    assert validateSources(plan) == {"valid": True, "issues": []}
