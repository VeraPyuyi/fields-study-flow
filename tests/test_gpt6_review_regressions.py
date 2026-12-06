"""Offline regression suite locking all 6 GPT 6 Pro PR #4 review findings, Wave-2 adversarial locks, and catalog invariants."""
from __future__ import annotations

from functools import partial
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from fields_study_flow import cli as cli_mod
from fields_study_flow import mcp_tools as mcp_mod
from fields_study_flow import platform_catalogs
from fields_study_flow import sources_adapters as adapters
from fields_study_flow.cli import main as cli_main
from fields_study_flow.concepts import ALIASES
from fields_study_flow.mcp_tools import buildRoadmap, ingestUrl, searchResources
from fields_study_flow.models import Resource
from fields_study_flow.platform_catalogs import (
    PLATFORM_CATALOGS,
    _entry_to_resource_dict,
    ingest_platform_url,
    search_platform_catalog,
)
from fields_study_flow.sources_adapters import Response, SearchService, _extract_doi
from fields_study_flow.url_safety import validate_public_https_url


def _jb(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _no_network_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
    raise AssertionError(f"Offline regression suite blocked unexpected network request: {url}")


def _patch_service(monkeypatch: pytest.MonkeyPatch, cache_dir: Path, transport=_no_network_transport) -> None:
    factory = partial(SearchService, cache_dir=cache_dir, transport=transport, min_interval=0)
    monkeypatch.setattr(adapters, "SearchService", factory)
    for mod in (cli_mod, mcp_mod):
        if hasattr(mod, "SearchService"):
            monkeypatch.setattr(mod, "SearchService", factory)


# --- Finding #1: Percent-Encoded & Parenthesized SICI DOIs Never Truncate ---


def test_percent_encoded_doi_preserved_without_truncation_in_ingest_and_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected_doi = "10.1016/S0140-6736(00)04569-4"
    expected_v2_path = "/v2/10.1016/S0140-6736%2800%2904569-4"
    truncated_v2_path = "/v2/10.1016/S0140-6736"
    pct_doi_url = "https://doi.org/10.1016/S0140-6736%2800%2904569-4"
    pct_slash_doi_url = "https://doi.org/10.1016%2FS0140-6736%2800%2904569-4"
    raw_doi_url = "https://doi.org/10.1016/S0140-6736(00)04569-4"
    unpaywall_api_url = "https://api.unpaywall.org/v2/10.1016%2FS0140-6736%2800%2904569-4"

    assert _extract_doi(pct_doi_url) == expected_doi
    assert _extract_doi(raw_doi_url) == expected_doi
    assert _extract_doi("10.1016/S0140-6736%2800%2904569-4") == expected_doi

    monkeypatch.setenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", "oa_check@uni.edu")
    requested_urls: list[str] = []
    unpaywall_fixture = _jb(
        {
            "doi": expected_doi,
            "title": "Randomised Controlled Clinical Trial Design",
            "year": 2000,
            "is_oa": True,
            "best_oa_location": {
                "url_for_landing_page": raw_doi_url,
                "license": "cc-by",
            },
            "z_authors": [{"given": "Alex", "family": "Researcher"}],
        }
    )

    def unpaywall_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
        requested_urls.append(url)
        parsed = urlsplit(url)
        assert (parsed.hostname or "").lower() == "api.unpaywall.org"
        return Response(200, unpaywall_fixture, url)

    for idx, target_url in enumerate((pct_doi_url, raw_doi_url, unpaywall_api_url)):
        before = len(requested_urls)
        svc = SearchService(cache_dir=tmp_path / f"ingest_{idx}", transport=unpaywall_transport, min_interval=0)
        ingested = svc.ingest(target_url)
        assert len(requested_urls) == before + 1
        req_path = urlsplit(requested_urls[-1]).path
        assert req_path == expected_v2_path
        assert req_path != truncated_v2_path
        assert ingested["metadata"]["doi"] == expected_doi

    # End-to-end MCP ingestUrl must also accept %2F-encoded DOI URLs without UnsafeUrlError or fallback degradation.
    for idx, mcp_target_url in enumerate((pct_slash_doi_url, unpaywall_api_url)):
        before = len(requested_urls)
        _patch_service(monkeypatch, tmp_path / f"mcp_ingest_{idx}", transport=unpaywall_transport)
        mcp_ingested = ingestUrl(mcp_target_url, fetchMetadata=True)
        assert len(requested_urls) == before + 1
        req_path = urlsplit(requested_urls[-1]).path
        assert req_path == expected_v2_path
        assert req_path != truncated_v2_path
        assert mcp_ingested["source"] == "unpaywall"
        assert mcp_ingested["metadata"]["retrieval_mode"] == "live"
        assert mcp_ingested["metadata"]["doi"] == expected_doi

    for idx, query in enumerate((pct_doi_url, "10.1016/S0140-6736%2800%2904569-4", expected_doi)):
        before = len(requested_urls)
        svc = SearchService(cache_dir=tmp_path / f"search_{idx}", transport=unpaywall_transport, min_interval=0)
        searched = svc.search(query, sources=["unpaywall"], offline=False)
        assert searched["mode"] == "live" and len(searched["resources"]) == 1
        assert len(requested_urls) == before + 1
        req_path = urlsplit(requested_urls[-1]).path
        assert req_path == expected_v2_path
        assert req_path != truncated_v2_path
        assert searched["resources"][0]["metadata"]["doi"] == expected_doi

    # DOI URLs carrying sensitive query/fragment parameters extract cleanly and never echo secrets in searchResources.
    secret_doi_query = "https://doi.org/10.1016/S0140-6736%2800%2904569-4?api_key=SECRET123#token=SECRET456"
    assert _extract_doi(secret_doi_query) == expected_doi
    before_secret = len(requested_urls)
    _patch_service(monkeypatch, tmp_path / "secret_doi_search", transport=unpaywall_transport)
    secret_search = searchResources(
        secret_doi_query,
        sources=["unpaywall"],
        filters={"offline": False, "unpaywall_email": "oa_check@uni.edu"},
    )
    assert len(requested_urls) == before_secret + 1
    assert urlsplit(requested_urls[-1]).path == expected_v2_path
    assert secret_search["mode"] == "live" and len(secret_search["resources"]) == 1
    assert secret_search["resources"][0]["metadata"]["doi"] == expected_doi
    dumped_secret_search = json.dumps(secret_search)
    assert "SECRET123" not in dumped_secret_search
    assert "SECRET456" not in dumped_secret_search

    # SICI DOIs with <, >, [, ], +, ;-in-parens, and )( extract non-None DOIs and parse cleanly in _parse_metadata.
    sici_cases = (
        (
            "10.1002/(SICI)1097-0258(19980815/30)17:15/16<1661::AID-SIM879>3.0.CO;2-2",
            "10.1002/(SICI)1097-0258(19980815/30)17:15/16<1661::AID-SIM879>3.0.CO;2-2",
        ),
        (
            "10.1890/0012-9658%281999%29080%5B1142:SIIEMA%5D2.0.CO%3B2",
            "10.1890/0012-9658(1999)080[1142:SIIEMA]2.0.CO;2",
        ),
        (
            "10.1002/1521-3773(20000804)39:15+",
            "10.1002/1521-3773(20000804)39:15+",
        ),
        (
            "10.1002/%28SICI%29%281998%2917:15",
            "10.1002/(SICI)(1998)17:15",
        ),
        (
            "10.1000/abc(1;2)def",
            "10.1000/abc(1;2)def",
        ),
    )
    sici_svc = SearchService(cache_dir=tmp_path / "sici_parse", transport=_no_network_transport, min_interval=0)
    for raw_sici, expected_sici in sici_cases:
        extracted_sici = _extract_doi(raw_sici)
        assert extracted_sici is not None
        assert extracted_sici == expected_sici
        parsed_sici = sici_svc._parse_metadata(
            _jb(
                {
                    "doi": extracted_sici,
                    "title": "SICI DOI Validation Study",
                    "year": 1999,
                    "is_oa": False,
                    "best_oa_location": None,
                    "z_authors": [{"given": "Ada", "family": "Lovelace"}],
                }
            ),
            "unpaywall",
        )
        assert len(parsed_sici) == 1
        assert parsed_sici[0]["metadata"]["doi"] == expected_sici
        validate_public_https_url(parsed_sici[0]["url"])

    # Malformed escapes or invalid DOI suffixes must fail/degrade without truncating to 10.1016/S0140-6736.
    for malformed in (
        "https://doi.org/10.1016/S0140-6736%zz",
        "https://doi.org/10.1016/S0140-6736%2",
        "10.1016/S0140-6736$bad",
    ):
        assert _extract_doi(malformed) is None

    no_net_svc = SearchService(cache_dir=tmp_path / "malformed", transport=_no_network_transport, min_interval=0)
    for bad_ingest_url in (
        "https://doi.org/10.1016/S0140-6736%zz",
        "https://doi.org/10.1016/S0140-6736%2",
        "https://doi.org/10.1016/S0140-6736$bad",
    ):
        with pytest.raises(ValueError):
            no_net_svc.ingest(bad_ingest_url)

    for bad_query in (
        "https://doi.org/10.1016/S0140-6736%zz",
        "https://doi.org/10.1016/S0140-6736%2",
        "10.1016/S0140-6736$bad",
    ):
        bad_search = no_net_svc.search(bad_query, sources=["unpaywall"], offline=False)
        assert bad_search["mode"] == "degraded"
        assert bad_search["resources"] == []

    # Percent-encoded DOI goal in buildRoadmap matches automatic_search resource carrying decoded metadata.doi.
    doi_resource = Resource(
        title="Unrelated Clinical Paper Title",
        url=raw_doi_url,
        source="unpaywall",
        type="paper",
        language="en",
        difficulty="advanced",
        concepts=[],
        estimated_time="4h",
        trust_score=0.86,
        license_or_access_note="Unpaywall legal open-access metadata; use authorized OA locations only.",
        metadata={"doi": expected_doi, "selection_origin": "automatic_search"},
    ).to_dict()
    plan = buildRoadmap("10.1016/S0140-6736%2800%2904569-4", {}, [doi_resource])
    assert plan["resource_match"] == "matched"
    assert any(
        res["metadata"].get("doi") == expected_doi
        for phase in plan["phases"]
        for res in phase["resources"]
    )

    # Registrant-prefix non-collision: sharing only 10.1016 must NOT match an unrelated paper.
    unrelated_same_registrant = Resource(
        title="Unrelated Cellular Biology Study",
        url="https://doi.org/10.1016/j.cell.2024.01.001",
        source="unpaywall",
        type="paper",
        language="en",
        difficulty="advanced",
        concepts=[],
        estimated_time="4h",
        trust_score=0.86,
        license_or_access_note="Unpaywall legal open-access metadata; use authorized OA locations only.",
        metadata={"doi": "10.1016/j.cell.2024.01.001", "selection_origin": "automatic_search"},
    ).to_dict()
    non_collision_plan = buildRoadmap(expected_doi, {}, [unrelated_same_registrant])
    assert non_collision_plan["resource_match"] == "no_matching_resources"
    assert all(not phase["resources"] for phase in non_collision_plan["phases"])


# --- Wave-2 Security Lock: Kaggle Username Redaction & Non-Kaggle Cache Isolation ---


def test_kaggle_username_redacted_in_errors_and_non_kaggle_cache_without_breaking_dataset_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kg_user = "priv_kaggle_acct_99"
    kg_key = "priv_kaggle_key_88"
    monkeypatch.setenv("KAGGLE_USERNAME", kg_user)
    monkeypatch.setenv("KAGGLE_KEY", kg_key)

    def auth_error_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
        raise OSError(f"Auth failed for {kg_user}")

    _patch_service(monkeypatch, tmp_path / "kg_err_search", transport=auth_error_transport)
    kg_err_search = searchResources("transformer", sources=["kaggle"], filters={"offline": False})
    assert kg_err_search["mode"] == "degraded"
    assert kg_err_search["degraded"]
    assert kg_user not in " ".join(kg_err_search["degraded"])
    assert kg_user not in json.dumps(kg_err_search)
    assert kg_key not in json.dumps(kg_err_search)

    _patch_service(monkeypatch, tmp_path / "kg_err_ingest", transport=auth_error_transport)
    kg_err_ingest = ingestUrl("https://www.kaggle.com/datasets/researcher/custom-bench", fetchMetadata=True)
    assert kg_err_ingest["metadata"]["retrieval_mode"] == "degraded"
    assert kg_err_ingest["metadata"].get("degraded")
    assert kg_user not in str(kg_err_ingest["metadata"]["degraded"])
    assert kg_user not in json.dumps(kg_err_ingest)
    assert kg_key not in json.dumps(kg_err_ingest)

    monkeypatch.setenv("YOUTUBE_API_KEY", "yt_probe_key_77")
    yt_cache_dir = tmp_path / "yt_echo_cache"
    yt_echo_body = _jb(
        {
            "items": [
                {
                    "id": {"videoId": "kCc8FmEb1nY"},
                    "snippet": {
                        "title": "Transformer Lecture",
                        "channelTitle": "Open Lab",
                        "description": f"Mirror note echoing {kg_user} in description",
                    },
                }
            ]
        }
    )

    def yt_echo_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
        assert (urlsplit(url).hostname or "").lower() == "www.googleapis.com"
        return Response(200, yt_echo_body, url)

    _patch_service(monkeypatch, yt_cache_dir, transport=yt_echo_transport)
    yt_res = searchResources("transformer", sources=["youtube"], filters={"offline": False})
    assert yt_res["mode"] == "live" and len(yt_res["resources"]) == 1
    assert kg_user not in yt_res["resources"][0]["metadata"].get("description", "")
    assert kg_user not in json.dumps(yt_res)
    assert not list(yt_cache_dir.glob("*.json")) and not list(yt_cache_dir.glob("*.tmp"))

    # Own-user Kaggle dataset URLs must continue to validate and preserve owner slug cleanly.
    own_ds_body = _jb(
        [
            {
                "id": 2026,
                "ref": f"{kg_user}/transformer-bench",
                "title": "Transformer Benchmark",
                "totalVotes": 10,
                "usabilityRating": 0.9,
            }
        ]
    )

    def own_kaggle_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
        assert (urlsplit(url).hostname or "").lower() == "www.kaggle.com"
        return Response(200, own_ds_body, url)

    _patch_service(monkeypatch, tmp_path / "kg_own_search", transport=own_kaggle_transport)
    own_search = searchResources("transformer", sources=["kaggle"], filters={"offline": False})
    assert own_search["mode"] == "live"
    assert own_search["resources"][0]["url"] == f"https://www.kaggle.com/datasets/{kg_user}/transformer-bench"

    _patch_service(monkeypatch, tmp_path / "kg_own_ingest", transport=own_kaggle_transport)
    own_ingest = ingestUrl(f"https://www.kaggle.com/datasets/{kg_user}/transformer-bench", fetchMetadata=True)
    assert own_ingest["metadata"]["retrieval_mode"] == "live"
    assert own_ingest["url"] == f"https://www.kaggle.com/datasets/{kg_user}/transformer-bench"


# --- Finding #2: Authentic iCourse163 & XuetangX Linear Algebra Catalog Identities ---


def test_icourse163_and_xuetangx_linear_algebra_catalog_identities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_service(monkeypatch, tmp_path / "mooc_cache")

    results = searchResources("linear algebra", sources=["icourse163"], filters={"offline": False})
    assert results["resources"]
    assert "TONGJI-1001569002" not in json.dumps(results)
    assert any(
        "TONGJI-481001" in r["url"] and "线性代数" in r["title"]
        for r in results["resources"]
    )

    plan = buildRoadmap("linear algebra", {}, results["resources"])
    assert plan["resource_match"] == "matched"
    assert any(
        "TONGJI-481001" in r["url"]
        for phase in plan["phases"]
        for r in phase["resources"]
    )

    for entries in PLATFORM_CATALOGS.values():
        for entry in entries:
            assert "TONGJI-1001569002" not in entry.item_id
            assert "TONGJI-1001569002" not in entry.url

    stale_ingested = ingestUrl("https://www.icourse163.org/course/TONGJI-1001569002", fetchMetadata=True)
    assert stale_ingested["metadata"]["retrieval_mode"] == "degraded"
    assert stale_ingested["trust_score"] == 0.55

    curated_ingested = ingestUrl("https://www.icourse163.org/course/TONGJI-481001", fetchMetadata=True)
    assert curated_ingested["metadata"]["retrieval_mode"] == "catalog"

    xuetangx_results = searchResources("linear algebra", sources=["xuetangx"], filters={"offline": False})
    assert xuetangx_results["resources"]
    assert any("线性代数" in r["title"] or "linear algebra" in r["concepts"] for r in xuetangx_results["resources"])
    xuetangx_plan = buildRoadmap("linear algebra", {}, xuetangx_results["resources"])
    assert xuetangx_plan["resource_match"] == "matched"
    assert any(phase["resources"] for phase in xuetangx_plan["phases"])


# --- Finding #3: CLI Offline Category Shorthands Preserved While Live Rejects Them ---


def test_cli_offline_category_shorthands_preserved_while_live_rejects_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_service(monkeypatch, tmp_path / "cli_cat_cache")
    categories = ("course", "course-cn", "video", "video-cn")

    for cat in categories:
        explicit_offline_dir = tmp_path / f"explicit_{cat}"
        assert (
            cli_main(
                [
                    "roadmap",
                    "--goal",
                    "transformer",
                    "--sources",
                    cat,
                    "--offline",
                    "--output-dir",
                    str(explicit_offline_dir),
                ]
            )
            == 0
        )
        explicit_plan = json.loads((explicit_offline_dir / "roadmap.json").read_text(encoding="utf-8"))
        assert explicit_plan["retrieval"]["mode"] == "offline"

        default_offline_dir = tmp_path / f"default_{cat}"
        assert (
            cli_main(
                [
                    "roadmap",
                    "--goal",
                    "transformer",
                    "--sources",
                    cat,
                    "--output-dir",
                    str(default_offline_dir),
                ]
            )
            == 0
        )
        default_plan = json.loads((default_offline_dir / "roadmap.json").read_text(encoding="utf-8"))
        assert default_plan["retrieval"]["mode"] == "offline"

        mcp_offline = searchResources("transformer", sources=[cat], filters={"offline": True})
        assert mcp_offline["mode"] == "offline"

    for cat in categories:
        with pytest.raises((ValueError, SystemExit)) as exc_info:
            cli_main(
                [
                    "roadmap",
                    "--goal",
                    "transformer",
                    "--sources",
                    cat,
                    "--live",
                    "--output-dir",
                    str(tmp_path / f"live_{cat}"),
                ]
            )
        if isinstance(exc_info.value, SystemExit):
            assert exc_info.value.code not in (None, 0)

        with pytest.raises(ValueError):
            searchResources("transformer", sources=[cat], filters={"offline": False})


# --- Finding #4: Platform Host & Subpath Preservation on Degraded Ingest ---


def test_deeplearning_ai_learning_platform_host_preserved_on_ingest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_service(monkeypatch, tmp_path / "dlai_cache")
    lesson_url = "https://learn.deeplearning.ai/courses/ai-python-for-beginners/lesson/1/introduction"

    lesson_res = ingestUrl(lesson_url, fetchMetadata=True)
    assert lesson_res["url"] == lesson_url
    assert "www.deeplearning.ai" not in lesson_res["url"]
    assert lesson_res["source"] == "deep-learning-ai"
    assert lesson_res["metadata"]["retrieval_mode"] == "degraded"
    assert lesson_res["trust_score"] == 0.55

    catalog_url = "https://www.deeplearning.ai/courses/machine-learning-specialization/"
    catalog_res = ingestUrl(catalog_url, fetchMetadata=True)
    assert catalog_res["url"] == catalog_url
    assert catalog_res["source"] == "deep-learning-ai"
    assert catalog_res["metadata"]["retrieval_mode"] == "catalog"

    coursera_week_url = "https://www.coursera.org/learn/unlisted-course/home/week/1"
    coursera_res = ingestUrl(coursera_week_url, fetchMetadata=True)
    assert coursera_res["url"] == coursera_week_url
    assert "/home/week/1" in coursera_res["url"]
    assert coursera_res["source"] == "coursera"
    assert coursera_res["metadata"]["retrieval_mode"] == "degraded"
    assert coursera_res["trust_score"] == 0.55

    icourse_learn_url = "https://www.icourse163.org/learn/TONGJI-481001"
    icourse_learn_res = ingestUrl(icourse_learn_url, fetchMetadata=True)
    assert icourse_learn_res["url"] == icourse_learn_url
    assert "/learn/TONGJI-481001" in icourse_learn_res["url"]
    assert icourse_learn_res["source"] == "icourse163"
    assert icourse_learn_res["metadata"]["retrieval_mode"] == "degraded"
    assert icourse_learn_res["trust_score"] == 0.55

    xuetangx_term_url = "https://www.xuetangx.com/course/THU08091000267/7753473"
    xuetangx_term_res = ingestUrl(xuetangx_term_url, fetchMetadata=True)
    assert xuetangx_term_res["url"] == xuetangx_term_url
    assert "/7753473" in xuetangx_term_res["url"]
    assert xuetangx_term_res["source"] == "xuetangx"
    assert xuetangx_term_res["type"] == "course"
    assert xuetangx_term_res["metadata"]["retrieval_mode"] == "degraded"
    assert xuetangx_term_res["trust_score"] == 0.55

    def empty_mit_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
        assert (urlsplit(url).hostname or "").lower() == "api.learn.mit.edu"
        return Response(200, _jb({"results": []}), url)

    _patch_service(monkeypatch, tmp_path / "mit_empty_cache", transport=empty_mit_transport)
    mit_course_url = "https://openlearninglibrary.mit.edu/courses/course-v1:MITx+99.999+1T2099/course/"
    mit_res = ingestUrl(mit_course_url, fetchMetadata=True)
    assert mit_res["url"] == mit_course_url
    assert mit_res["url"].endswith("/course/")
    assert mit_res["source"] == "mit-ocw"
    assert mit_res["metadata"]["retrieval_mode"] == "degraded"
    assert mit_res["trust_score"] == 0.55


# --- Finding #5: Case-Sensitive Video/Playlist/BV IDs Never Alias Curated Entries ---


def test_case_sensitive_video_and_course_ids_never_alias_curated_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    _patch_service(monkeypatch, tmp_path / "case_cache")

    # 1. YouTube 11-char video ID is base64url case-sensitive.
    lower_yt = ingestUrl("https://www.youtube.com/watch?v=kcc8fmeb1ny", fetchMetadata=True)
    assert lower_yt["url"] == "https://www.youtube.com/watch?v=kcc8fmeb1ny"
    assert lower_yt["metadata"]["id"] == "youtube:kcc8fmeb1ny"
    assert lower_yt["metadata"]["retrieval_mode"] == "degraded"
    assert lower_yt["trust_score"] == 0.55
    assert "kCc8FmEb1nY" not in json.dumps(lower_yt)

    exact_yt = ingestUrl("HTTPS://WWW.YOUTUBE.COM/watch?v=kCc8FmEb1nY", fetchMetadata=True)
    assert exact_yt["url"] == "https://www.youtube.com/watch?v=kCc8FmEb1nY"
    assert exact_yt["metadata"]["id"] == "youtube:kCc8FmEb1nY"
    assert exact_yt["metadata"]["retrieval_mode"] == "catalog"
    assert exact_yt["trust_score"] == 0.91

    # 2. YouTube playlist ID is case-sensitive.
    lower_pl_id = "plzhqobowtqdpd3mizzm2xvfitgf8he_ab"
    exact_pl_id = "PLZHQObOWTQDPD3MizzM2xVFitgF8hE_ab"
    lower_pl = ingestUrl(f"https://www.youtube.com/playlist?list={lower_pl_id}", fetchMetadata=True)
    assert lower_pl["url"] == f"https://www.youtube.com/playlist?list={lower_pl_id}"
    assert lower_pl["metadata"]["retrieval_mode"] == "degraded"
    assert lower_pl["trust_score"] == 0.55
    assert exact_pl_id not in json.dumps(lower_pl)

    exact_pl = ingestUrl(f"HTTPS://WWW.YOUTUBE.COM/playlist?list={exact_pl_id}", fetchMetadata=True)
    assert exact_pl["url"] == f"https://www.youtube.com/playlist?list={exact_pl_id}"
    assert exact_pl["metadata"]["retrieval_mode"] == "catalog"
    assert exact_pl["trust_score"] == 0.93

    # 3. Bilibili BV ID is base58 case-sensitive.
    wrong_bili = ingestUrl("https://www.bilibili.com/video/BV1PU411o7Be", fetchMetadata=True)
    assert wrong_bili["url"] == "https://www.bilibili.com/video/BV1PU411o7Be"
    assert wrong_bili["metadata"]["id"] == "bilibili:BV1PU411o7Be"
    assert wrong_bili["metadata"]["retrieval_mode"] == "degraded"
    assert wrong_bili["trust_score"] == 0.55
    assert "BV1pu411o7BE" not in json.dumps(wrong_bili)

    exact_bili = ingestUrl("HTTPS://WWW.BILIBILI.COM/video/BV1pu411o7BE", fetchMetadata=True)
    assert exact_bili["url"] == "https://www.bilibili.com/video/BV1pu411o7BE"
    assert exact_bili["metadata"]["id"] == "bilibili:BV1pu411o7BE"
    assert exact_bili["metadata"]["retrieval_mode"] == "catalog"
    assert exact_bili["trust_score"] == 0.88


# --- Finding #6: Shared Topic Aliases Bridge Retrieval & Planning Without Prereq Leak ---


def test_shared_topic_aliases_bridge_retrieval_and_planning_without_prerequisite_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for env_name in ("YOUTUBE_API_KEY", "KAGGLE_USERNAME", "KAGGLE_KEY"):
        monkeypatch.delenv(env_name, raising=False)
    _patch_service(monkeypatch, tmp_path / "alias_cache")

    catalog_sources = [
        "google-mlcc",
        "bilibili",
        "zhihu",
        "xuetangx",
        "icourse163",
        "fast-ai",
        "deep-learning-ai",
    ]
    open_sources = [*catalog_sources, "youtube", "kaggle"]
    queries = (
        "回归",
        "regression",
        "BERT",
        "自然语言处理",
        "NLP",
        "RL",
        "强化学习",
        "CV",
        "数据结构",
        "算法",
    )
    no_prereq_queries = {"回归", "自然语言处理", "数据结构"}

    for query in queries:
        results = searchResources(query, sources=catalog_sources, filters={"offline": False})
        assert results["resources"], f"Expected non-empty catalog search results for {query!r}"
        plan = buildRoadmap(query, {}, results["resources"])
        assert plan["resource_match"] == "matched", f"Expected matched roadmap for {query!r}"
        assert any(phase["resources"] for phase in plan["phases"]), f"Expected scheduled phase resources for {query!r}"
        if query in no_prereq_queries:
            assert plan["prerequisites"] == [], f"Unexpected prerequisite leak for {query!r}: {plan['prerequisites']}"

    # All 93 aliases across every canonical concept in concepts.ALIASES must retrieve & match in BOTH offline and open live/catalog modes.
    all_aliases = [alias for aliases in ALIASES.values() for alias in aliases]
    assert len(all_aliases) >= 93
    prereq_bearing_concepts = {
        "math",
        "python",
        "machine learning",
        "deep learning",
        "transformer",
        "diffusion",
        "llm",
        "yolo",
        "cnn",
    }
    for canonical, aliases in ALIASES.items():
        for alias in aliases:
            offline_res = searchResources(alias, filters={"offline": True})
            assert offline_res["resources"], f"Expected non-empty offline resources for alias {alias!r} ({canonical})"
            offline_plan = buildRoadmap(alias, {}, offline_res["resources"])
            assert offline_plan["resource_match"] == "matched", (
                f"Expected matched offline roadmap for alias {alias!r} ({canonical})"
            )
            assert any(phase["resources"] for phase in offline_plan["phases"])

            live_open_res = searchResources(alias, sources=open_sources, filters={"offline": False})
            assert live_open_res["resources"], (
                f"Expected non-empty open-source results for alias {alias!r} ({canonical})"
            )
            live_open_plan = buildRoadmap(alias, {}, live_open_res["resources"])
            assert live_open_plan["resource_match"] == "matched", (
                f"Expected matched open-source roadmap for alias {alias!r} ({canonical})"
            )
            assert any(phase["resources"] for phase in live_open_plan["phases"])

            if canonical not in prereq_bearing_concepts:
                assert offline_plan["prerequisites"] == [], (
                    f"Unexpected offline prerequisite leak for alias {alias!r}: {offline_plan['prerequisites']}"
                )
                assert live_open_plan["prerequisites"] == [], (
                    f"Unexpected open prerequisite leak for alias {alias!r}: {live_open_plan['prerequisites']}"
                )

    # Offline category shorthands must honor language/type contracts and return non-empty video/video-cn results.
    course_cn_res = searchResources("transformer", sources=["course-cn"], filters={"offline": True})["resources"]
    assert course_cn_res, "Expected non-empty offline course-cn resources for 'transformer'"
    assert all(r["language"] == "zh-CN" and r["type"] == "course" for r in course_cn_res)

    video_res = searchResources("transformer", sources=["video"], filters={"offline": True})["resources"]
    assert video_res, "Expected non-empty offline video resources for 'transformer'"
    assert all(r["type"] == "video" for r in video_res)

    video_cn_res = searchResources("transformer", sources=["video-cn"], filters={"offline": True})["resources"]
    assert video_cn_res, "Expected non-empty offline video-cn resources for 'transformer'"
    assert all(r["language"] == "zh-CN" and r["type"] == "video" for r in video_cn_res)

    # Universal catalog invariant: single shared vocabulary (no divergent _TOPIC_SYNONYMS)
    # and every entry keyword bridges directly through buildRoadmap under automatic_search.
    assert not hasattr(platform_catalogs, "_TOPIC_SYNONYMS")
    for source_id, entries in PLATFORM_CATALOGS.items():
        for entry in entries:
            base = _entry_to_resource_dict(entry)
            auto_candidate = base | {
                "metadata": {
                    **base["metadata"],
                    "selection_origin": "automatic_search",
                }
            }
            for kw in entry.keywords:
                kw_plan = buildRoadmap(kw, {}, [auto_candidate])
                assert kw_plan["resource_match"] == "matched", (
                    f"Keyword {kw!r} on {source_id}/{entry.item_id} failed buildRoadmap matching"
                )


# --- Structural Invariants: Curated Catalog Integrity & Docs Shorthand Contract ---


def test_curated_catalog_entries_roundtrip_search_and_ingest_invariants() -> None:
    for source_id, entries in PLATFORM_CATALOGS.items():
        seen_ids: set[str] = set()
        seen_urls: set[str] = set()
        for entry in entries:
            assert entry.source == source_id
            assert entry.item_id not in seen_ids
            assert entry.url not in seen_urls
            seen_ids.add(entry.item_id)
            seen_urls.add(entry.url)
            validate_public_https_url(entry.url)
            assert entry.concepts and entry.keywords

            ingested = ingest_platform_url(entry.url)
            assert ingested["metadata"]["retrieval_mode"] == "catalog"
            assert ingested["url"] == entry.url
            assert ingested["metadata"]["id"] == entry.item_id

            for kw in entry.keywords:
                found = search_platform_catalog(source_id, kw, limit=50)
                assert any(r["url"] == entry.url for r in found), (
                    f"Keyword {kw!r} failed to retrieve {entry.url} from {source_id}"
                )


def test_docs_specify_offline_category_shorthands_and_live_source_id_requirement() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    for rel in ("docs/ROADMAP.md", "docs/MCP.md"):
        content = (repo_root / rel).read_text(encoding="utf-8")
        for category in ("course", "course-cn", "video", "video-cn"):
            assert f"`{category}`" in content
        assert "filters.offline=true" in content
        assert "filters.offline=false" in content

    roadmap_doc = (repo_root / "docs/ROADMAP.md").read_text(encoding="utf-8")
    assert (
        'Default `--source-policy open` blocks `restricted: true` sources (`coursera`); '
        'pass `--source-policy all` (or MCP `filters.source_policy="all"`) to include them.'
    ) in roadmap_doc
    assert "--sources all-sources" not in roadmap_doc


def test_half_encoded_doi_sici_angle_brackets_and_live_mit_subpath_preservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fields_study_flow.sources_adapters import _canonical_doi_url

    # 1. Half-encoded mismatched delimiters must fail in both strict=False and strict=True.
    for half_encoded in (
        "10.1016/S0140-6736%2800)04569-4",
        "10.1016/S0140-6736(00%2904569-4",
        "https://doi.org/10.1016/S0140-6736%2800)04569-4",
        "doi:10.1016/S0140-6736%2800)04569-4",
    ):
        assert _extract_doi(half_encoded) is None
        assert _extract_doi(half_encoded, strict=True) is None

    # 2. Wiley SICI <...> DOIs never truncate at '<' or leak 'aid'/'co' tokens in buildRoadmap.
    sici_goal = "10.1002/(SICI)1097-0258(19980815/30)17:15/16<1661::AID-SIM879>3.0.CO;2-2"
    unrelated_sici = "10.1002/(SICI)1097-0142(19990101)85:1<100::AID-CNCR14>3.0.CO;2-5"
    other_sici_res = Resource(
        title="Unrelated Oncology Paper",
        url=_canonical_doi_url(unrelated_sici),
        source="unpaywall",
        type="paper",
        language="en",
        difficulty="advanced",
        concepts=[],
        estimated_time="4h",
        trust_score=0.86,
        license_or_access_note="OA metadata.",
        metadata={"doi": unrelated_sici, "selection_origin": "automatic_search"},
    ).to_dict()
    hearing_aid_res = Resource(
        title="Hearing Aid Signal Processing Tutorial",
        url="https://github.com/org/hearing-aid",
        source="github",
        type="repository",
        language="en",
        difficulty="intermediate",
        concepts=[],
        estimated_time="4h",
        trust_score=0.8,
        license_or_access_note="Public repo.",
        metadata={"selection_origin": "automatic_search"},
    ).to_dict()
    same_sici_res = Resource(
        title="Statistics in Medicine Clinical Trial",
        url=_canonical_doi_url(sici_goal),
        source="unpaywall",
        type="paper",
        language="en",
        difficulty="advanced",
        concepts=[],
        estimated_time="4h",
        trust_score=0.86,
        license_or_access_note="OA metadata.",
        metadata={"doi": sici_goal, "selection_origin": "automatic_search"},
    ).to_dict()
    assert buildRoadmap(sici_goal, {}, [other_sici_res, hearing_aid_res])["resource_match"] == "no_matching_resources"
    assert buildRoadmap(sici_goal, {}, [same_sici_res])["resource_match"] == "matched"

    # 3. Live MIT Open Learning Library ingest preserves non-landing subpaths like /course/.
    mit_fixture = _jb(
        {
            "results": [
                {
                    "id": 6036,
                    "readable_id": "6.036+spring_2020",
                    "title": "Introduction to Machine Learning",
                    "description": "ML foundations.",
                    "url": "https://openlearninglibrary.mit.edu/courses/course-v1:MITx+6.036+1T2019/about",
                    "offered_by": {"code": "ocw", "name": "MIT OpenCourseWare"},
                    "topics": [{"name": "Machine Learning"}],
                }
            ]
        }
    )
    svc = SearchService(
        cache_dir=tmp_path / "mit_live_subpath",
        transport=lambda u, t, h=None: Response(200, mit_fixture, u),
        min_interval=0,
    )
    sub_ingested = svc.ingest("https://openlearninglibrary.mit.edu/courses/course-v1:MITx+6.036+1T2019/course/")
    assert sub_ingested["url"] == "https://openlearninglibrary.mit.edu/courses/course-v1:MITx+6.036+1T2019/course/"
    landing_ingested = svc.ingest("https://openlearninglibrary.mit.edu/courses/course-v1:MITx+6.036+1T2019/about")
    assert landing_ingested["url"] == "https://openlearninglibrary.mit.edu/courses/course-v1:MITx+6.036+1T2019/about"

    # 4. <https://doi.org/...> wrapper around Wiley SICI <...> DOI and %2F-encoded DOI goals in buildRoadmap.
    wrapped_sici = f"<https://doi.org/{sici_goal}>"
    unrelated_co_res = Resource(
        title="Co-Design of Hardware Accelerators",
        url="https://github.com/org/co-design",
        source="github",
        type="repository",
        language="en",
        difficulty="intermediate",
        concepts=[],
        estimated_time="4h",
        trust_score=0.8,
        license_or_access_note="Public repo.",
        metadata={"selection_origin": "automatic_search"},
    ).to_dict()
    assert buildRoadmap(wrapped_sici, {}, [same_sici_res])["resource_match"] == "matched"
    assert buildRoadmap(wrapped_sici, {}, [unrelated_co_res])["resource_match"] == "no_matching_resources"

    pct_slash_doi_goal = "https://doi.org/10.1016%2FS0140-6736%2800%2904569-4"
    lancet_res = Resource(
        title="Unrelated Clinical Paper Title",
        url="https://doi.org/10.1016/S0140-6736(00)04569-4",
        source="unpaywall",
        type="paper",
        language="en",
        difficulty="advanced",
        concepts=[],
        estimated_time="4h",
        trust_score=0.86,
        license_or_access_note="OA metadata.",
        metadata={"doi": "10.1016/S0140-6736(00)04569-4", "selection_origin": "automatic_search"},
    ).to_dict()
    unrelated_10_res = Resource(
        title="10 Tricks for Reinforcement Learning",
        url="https://github.com/org/rl-10-tricks",
        source="github",
        type="repository",
        language="en",
        difficulty="intermediate",
        concepts=[],
        estimated_time="4h",
        trust_score=0.8,
        license_or_access_note="Public repo.",
        metadata={"selection_origin": "automatic_search"},
    ).to_dict()
    assert buildRoadmap(pct_slash_doi_goal, {}, [lancet_res])["resource_match"] == "matched"
    assert buildRoadmap(pct_slash_doi_goal, {}, [unrelated_10_res])["resource_match"] == "no_matching_resources"

    # 5. Short <2-segment OCW URLs never raise IndexError and www.ocw.mit.edu matches ocw.mit.edu canonical host.
    ocw_mixed_fixture = _jb(
        {
            "results": [
                {"id": 1, "readable_id": "portal", "title": "OCW Search", "description": "", "url": "https://ocw.mit.edu/search", "topics": []},
                {"id": 6036, "readable_id": "6.036", "title": "Intro to ML", "description": "", "url": "https://www.ocw.mit.edu/courses/6-036-introduction-to-machine-learning-fall-2020/", "topics": []},
            ]
        }
    )
    svc_ocw = SearchService(
        cache_dir=tmp_path / "ocw_mixed",
        transport=lambda u, t, h=None: Response(200, ocw_mixed_fixture, u),
        min_interval=0,
    )
    syllabus_ingested = svc_ocw.ingest(
        "https://ocw.mit.edu/courses/6-036-introduction-to-machine-learning-fall-2020/pages/syllabus/"
    )
    assert syllabus_ingested["url"] == "https://ocw.mit.edu/courses/6-036-introduction-to-machine-learning-fall-2020/pages/syllabus/"
    assert syllabus_ingested["metadata"]["retrieval_mode"] in {"live", "cache"}

    # 6. Markdown links [label](url), nested ([label](url)), and (see <https://doi.org/...>) around SICI & half-encoded DOIs.
    sici_pct = "10.1002/(SICI)1097-0258(19980815/30)17:15/16%3C1661::AID-SIM879%3E3.0.CO;2-2"
    for wrapped_goal in (
        f"[paper](https://doi.org/{sici_goal})",
        f"[paper](https://doi.org/{sici_pct})",
        f"[paper](doi:{sici_goal})",
        f"([see paper](https://doi.org/{sici_goal}))",
        f"(see <https://doi.org/{sici_goal}>)",
        f"(see <https://doi.org/{sici_pct}>)",
        f"(see <doi:{sici_goal}>)",
        f"(see <{sici_goal}>)",
    ):
        assert _extract_doi(wrapped_goal) == sici_goal
        assert buildRoadmap(wrapped_goal, {}, [same_sici_res])["resource_match"] == "matched"
        assert buildRoadmap(wrapped_goal, {}, [hearing_aid_res, unrelated_co_res])["resource_match"] == "no_matching_resources"

    for malformed_wrapped in (
        "[paper](https://doi.org/10.1016/S0140-6736%2800)04569-4)",
        "[paper](10.1016%2FS0140-6736%2800)04569-4)",
        "(see <https://doi.org/10.1016/S0140-6736%2800)04569-4>)",
    ):
        assert _extract_doi(malformed_wrapped) is None
        assert buildRoadmap(malformed_wrapped, {}, [unrelated_10_res])["resource_match"] == "no_matching_resources"

    # 7. www.ocw.mit.edu landing course URLs normalize to https://ocw.mit.edu/... on live ingest.
    ocw_landing = svc_ocw.ingest("https://www.ocw.mit.edu/courses/6-036-introduction-to-machine-learning-fall-2020/")
    assert ocw_landing["url"] == "https://ocw.mit.edu/courses/6-036-introduction-to-machine-learning-fall-2020/"

    # 8. Parenthesized prose citations ([see paper](url), 1998), ([see paper](url).), and literal '%' in prose.
    for prose_cite in (
        f"([see paper](https://doi.org/{sici_goal}), 1998)",
        f"([see paper](https://doi.org/{sici_goal}).)",
        f"95% CI (see <https://doi.org/{sici_goal}>)",
        "95% CI [paper](https://doi.org/10.1016/S0140-6736(00)04569-4)",
    ):
        extracted = _extract_doi(prose_cite)
        assert extracted in {sici_goal, "10.1016/S0140-6736(00)04569-4"}

    for sici_prose in (
        f"([see paper](https://doi.org/{sici_goal}), 1998)",
        f"([see paper](https://doi.org/{sici_goal}).)",
    ):
        assert buildRoadmap(sici_prose, {}, [same_sici_res])["resource_match"] == "matched"
        assert buildRoadmap(sici_prose, {}, [hearing_aid_res, unrelated_co_res])["resource_match"] == "no_matching_resources"

    bad_prose = "([see paper](https://doi.org/10.1016/S0140-6736%2800)04569-4), 2000)"
    assert _extract_doi(bad_prose) is None
    assert buildRoadmap(bad_prose, {}, [unrelated_10_res])["resource_match"] == "no_matching_resources"
