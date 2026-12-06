"""Offline red-team regression suite locking Carbon-1, Carbon-2, and Carbon-3 findings."""
from __future__ import annotations

import base64
from functools import partial
import json
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from fields_study_flow import cli as cli_mod
from fields_study_flow import mcp_tools as mcp_mod
from fields_study_flow import sources_adapters as adapters
from fields_study_flow.cli import main as cli_main
from fields_study_flow.mcp_tools import discoverSources, ingestUrl, searchResources, validateSources
from fields_study_flow.models import LearnerProfile, Resource
from fields_study_flow.roadmap import build_roadmap
from fields_study_flow.sources import LIVE_SOURCES, SourceRegistry, adapter_mode, adapter_status
from fields_study_flow.sources_adapters import Response, SearchService


def _jb(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


ATOM_FIXTURE = (
    b'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
    b"<id>http://arxiv.org/abs/1706.03762v5</id><title>Attention Is All You Need</title>"
    b"<summary>Transformer neural sequence model based on attention.</summary>"
    b"<author><name>Ashish Vaswani</name></author><published>2017-06-12T00:00:00Z</published>"
    b'<category term="cs.CL"/></entry></feed>'
)
GITHUB_REPO_OBJ = {
    "id": 9001, "full_name": "karpathy/nanoGPT", "description": "Minimal GPT training code",
    "language": "Python", "topics": ["transformer", "python"], "stargazers_count": 42000,
}
OPENALEX_TOPICS_FIXTURE = _jb({"results": [{
    "id": "https://openalex.org/W2963403868", "display_name": "Attention Is All You Need",
    "publication_year": 2017, "cited_by_count": 120000, "doi": "https://doi.org/10.48550/arXiv.1706.03762",
    "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/abs/1706.03762"},
    "topics": [{"display_name": "Transformer"}, {"display_name": "Deep learning"}],
}]})
S2_BULK_FIXTURE = _jb({"total": 1, "token": None, "data": [{
    "paperId": "204e3073870fae3d05bcbc2f6a8e263d9b72e776", "title": "Attention Is All You Need",
    "abstract": "We propose the Transformer architecture.", "citationCount": 115000, "year": 2017,
    "isOpenAccess": True, "openAccessPdf": {"url": "https://arxiv.org/pdf/1706.03762.pdf"},
    "authors": [{"name": "Ashish Vaswani"}],
}]})
HF_PAPER_OBJ = {
    "id": "1706.03762", "title": "Attention Is All You Need",
    "summary": "Transformer architecture with self-attention.", "upvotes": 420,
    "githubRepo": "https://github.com/tensorflow/tensor2tensor", "githubStars": 15800,
}
HF_MODELS_NEG_DOWNLOADS_FIXTURE = _jb([{"id": "meta-llama/Llama-3-8B", "downloads": -1, "likes": 320, "tags": ["transformer", "llm"]}])
MIT_OCW_LR_SEARCH_FIXTURE = _jb({"results": [
    {
        "id": 6036, "readable_id": "6.036+spring_2020", "title": "Introduction to Machine Learning",
        "description": "Machine learning foundations and neural network basics.",
        "url": "https://openlearninglibrary.mit.edu/courses/course-v1:MITx+6.036+1T2019/about",
        "offered_by": {"code": "ocw", "name": "MIT OpenCourseWare"}, "topics": [{"name": "Machine Learning"}],
    },
    {
        "id": 1806, "readable_id": "18.06+spring_2010", "title": "Linear Algebra",
        "description": "Matrix theory and linear algebra for machine learning.",
        "url": "https://ocw.mit.edu/courses/18-06-linear-algebra-spring-2010/",
        "offered_by": {"code": "ocw", "name": "MIT OpenCourseWare"}, "topics": [{"name": "Linear Algebra"}],
    },
]})
UNPAYWALL_FIXTURE = _jb({
    "doi": "10.48550/arxiv.1706.03762", "title": "Attention Is All You Need", "year": 2017, "is_oa": True,
    "best_oa_location": {"url_for_landing_page": "https://arxiv.org/abs/1706.03762", "license": "cc-by"},
    "z_authors": [{"given": "Ashish", "family": "Vaswani"}],
})
YOUTUBE_SEARCH_FIXTURE = _jb({"items": [{"id": {"videoId": "kCc8FmEb1nY"}, "snippet": {"title": "Let's build GPT", "channelTitle": "Andrej Karpathy", "description": "Transformer in Python."}}]})
YOUTUBE_PLAYLIST_FIXTURE = _jb({"kind": "youtube#playlistListResponse", "items": [{"kind": "youtube#playlist", "id": "PLcustomRedTeamList99", "snippet": {"title": "Deep Learning Playlist", "channelTitle": "Open Lab", "description": "Deep learning lectures."}}]})
KAGGLE_OBJ = {"id": 1001, "ref": "researcher/custom-bench", "title": "Custom Transformer Benchmark", "titleNullable": "Custom Transformer Benchmark", "totalVotes": 42, "voteCount": 42, "usabilityRating": 0.95}


def _redteam_transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
    parsed = urlsplit(url)
    host, path = (parsed.hostname or "").lower(), parsed.path.lower()
    if host == "api.github.com":
        return Response(200, _jb({"items": [GITHUB_REPO_OBJ]}) if "/search/" in path else _jb(GITHUB_REPO_OBJ), url)
    if host == "export.arxiv.org":
        return Response(200, ATOM_FIXTURE, url)
    if host == "api.openalex.org":
        return Response(200, OPENALEX_TOPICS_FIXTURE, url)
    if host == "api.semanticscholar.org":
        return Response(200, S2_BULK_FIXTURE, url)
    if host == "huggingface.co":
        if path.startswith("/api/papers/search") or path == "/api/papers":
            return Response(200, _jb([{**HF_PAPER_OBJ, "paper": HF_PAPER_OBJ}]), url)
        if path.startswith("/api/papers/"):
            return Response(200, _jb(HF_PAPER_OBJ), url)
        return Response(200, HF_MODELS_NEG_DOWNLOADS_FIXTURE, url)
    if host == "api.learn.mit.edu":
        return Response(200, MIT_OCW_LR_SEARCH_FIXTURE, url)
    if host == "api.unpaywall.org":
        return Response(200, UNPAYWALL_FIXTURE, url)
    if host == "www.googleapis.com":
        return Response(200, YOUTUBE_PLAYLIST_FIXTURE if "/playlists" in path else YOUTUBE_SEARCH_FIXTURE, url)
    if host == "www.kaggle.com":
        return Response(200, _jb([KAGGLE_OBJ]) if "/datasets/list" in path else _jb(KAGGLE_OBJ), url)
    raise AssertionError(f"Offline regression test blocked unexpected outbound URL: {url}")


def _patch_service(monkeypatch: pytest.MonkeyPatch, cache_dir: Path, transport=_redteam_transport) -> None:
    factory = partial(SearchService, cache_dir=cache_dir, transport=transport, min_interval=0)
    monkeypatch.setattr(adapters, "SearchService", factory)
    for mod in (cli_mod, mcp_mod):
        if hasattr(mod, "SearchService"):
            monkeypatch.setattr(mod, "SearchService", factory)


def _raise_transport(exc_factory):
    def _transport(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
        raise exc_factory()
    return _transport


# --- C1: Security, Redaction, SSRF/Injection Guardrails & Cache Isolation ---


def test_c1_search_resources_strips_all_five_credential_fields_from_filters(tmp_path, monkeypatch):
    _patch_service(monkeypatch, tmp_path)
    raw_filters = {
        "offline": False, "page_size": 5, "unpaywall_email": "sec_oa@uni.edu",
        "youtube_api_key": "YT_SUPER_SECRET_KEY_01", "kaggle_username": "kg_priv_user",
        "kaggle_key": "KG_SUPER_SECRET_KEY_02", "s2_api_key": "S2_SUPER_SECRET_KEY_03",
    }
    res = searchResources("10.48550/arXiv.1706.03762", sources=["unpaywall", "youtube", "kaggle", "semantic-scholar"], filters=raw_filters)
    for secret_key in ("unpaywall_email", "youtube_api_key", "kaggle_username", "kaggle_key", "s2_api_key"):
        assert secret_key not in res["filters"]
    assert res["filters"].get("page_size") == 5
    serialized = json.dumps(res)
    for secret_val in ("sec_oa@uni.edu", "YT_SUPER_SECRET_KEY_01", "kg_priv_user", "KG_SUPER_SECRET_KEY_02", "S2_SUPER_SECRET_KEY_03"):
        assert secret_val not in serialized


@pytest.mark.parametrize("username,key,forbidden_fragments", [
    ("ejl", "a1z9z3d4secret99", ("a1z9z3d4", "secret99", "ZWpsOmEx", "6M2Q0c2Vj")),
    ("spark", "spark_SECRET_TOKEN_9876", ("_SECRET_TOKEN_9876", "SECRET_TOKEN", "c3Bhcms6", "U0VDUkVU")),
])
def test_c1_short_username_substrings_leave_zero_base64_or_key_fragments(tmp_path, username, key, forbidden_fragments):
    b64 = base64.b64encode(f"{username}:{key}".encode("utf-8")).decode("ascii")

    def leaky_transport(url, timeout, headers=None):
        raise RuntimeError(f"Auth error headers={headers} auth=Basic {b64} key={key} user={username}")

    out = SearchService(cache_dir=tmp_path, transport=leaky_transport, min_interval=0).search(
        "transformer", sources=["kaggle"], filters={"kaggle_username": username, "kaggle_key": key}
    )
    joined = " ".join(out["degraded"])
    assert out["mode"] == "degraded" and key not in joined and b64 not in joined
    assert all(frag not in joined for frag in forbidden_fragments)


@pytest.mark.parametrize("label,error_factory,forbidden_tokens", [
    ("plus_space", lambda: OSError("upstream echo: contact=alice+oa+lab%40uni.edu"), ("alice", "oa+lab", "uni.edu")),
    ("double_pct", lambda: OSError("proxy echo: target=alice%252Boa%2520lab%2540uni.edu"), ("alice", "%252b", "%2540", "uni.edu")),
    ("lower_pct", lambda: OSError("gateway echo: target=alice%2boa%20lab%40uni.edu"), ("alice", "%2boa", "uni.edu")),
    ("json_quote", lambda: OSError(r'body={"token":"yt_k1\"secret_tail","u":"https://x.test?key=yt_k1\"secret_tail"}'), ("yt_k1", "secret_tail")),
    ("tuple_urlerror", lambda: URLError((1001, "proxy error for alice+oa+lab%40uni.edu")), ("alice", "uni.edu", "not all arguments converted")),
])
def test_c1_encoded_secrets_and_tuple_urlerror_scrubbed_and_never_cached(tmp_path, monkeypatch, label, error_factory, forbidden_tokens):
    email, yt_key = "alice+oa lab@uni.edu", 'yt_k1"secret_tail'
    svc = SearchService(cache_dir=tmp_path / label, transport=_raise_transport(error_factory), min_interval=0)
    out = svc.search("10.48550/arXiv.1706.03762", sources=["unpaywall", "youtube"], filters={"unpaywall_email": email, "youtube_api_key": yt_key})
    dumped = json.dumps(out).lower()
    assert out["mode"] == "degraded" and all(tok.lower() not in dumped for tok in forbidden_tokens)
    assert not list((tmp_path / label).glob("*.json")) and not list((tmp_path / label).glob("*.tmp"))

    if label == "tuple_urlerror":
        monkeypatch.setenv("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", email)
        _patch_service(monkeypatch, tmp_path / "ingest_tuple", transport=_raise_transport(error_factory))
        deg = ingestUrl("https://doi.org/10.48550/arXiv.1706.03762", fetchMetadata=True)
        deg_str = json.dumps(deg).lower()
        assert deg["metadata"]["retrieval_mode"] == "degraded"
        assert "alice" not in deg_str and "not all arguments converted" not in deg_str


def test_c1_disk_cache_blocks_or_scrubs_echoed_secret_variants(tmp_path):
    yt_key = 'yt_k1"secret_tail'
    echo_body = _jb({"items": [{"id": {"videoId": "kCc8FmEb1nY"}, "snippet": {"title": "GPT", "description": f"echo {yt_key}"}}]})
    svc = SearchService(cache_dir=tmp_path, transport=lambda u, t, h=None: Response(200, echo_body, u), min_interval=0)
    out = svc.search("transformer", sources=["youtube"], filters={"youtube_api_key": yt_key})
    assert "secret_tail" not in json.dumps(out)
    assert all("secret_tail" not in f.read_text(encoding="utf-8") for f in tmp_path.glob("*"))


@pytest.mark.parametrize("bad_url", [
    "http://127.0.0.1:8080/admin", "http://[::1]:8080/api", "http://169.254.169.254/latest/meta-data/",
    "https://[::1/bad", "https://github.com:99999/a/b", "https://user:pass@github.com/a/b",
    "https://huggingface.co/./.", "https://github.com/%2e%2e/%2e%2e", "https://example.org/paper](https://evil.example/phish)",
])
def test_c1_ingest_url_rejects_ssrf_malformed_traversal_and_markdown_injection(tmp_path, monkeypatch, bad_url):
    _patch_service(monkeypatch, tmp_path)
    for fetch_flag in (True, False):
        with pytest.raises(ValueError):
            ingestUrl(bad_url, fetchMetadata=fetch_flag)


def test_c1_ingest_url_degrades_safe_unknown_url_and_strips_query_email(tmp_path, monkeypatch):
    _patch_service(monkeypatch, tmp_path)
    safe = ingestUrl("https://example.org/paper?email=priv@uni.edu", fetchMetadata=True)
    assert safe["metadata"]["retrieval_mode"] == "degraded"
    assert "priv@uni.edu" not in json.dumps(safe) and "uni.edu" not in json.dumps(safe)


@pytest.mark.parametrize("bad_url", [
    "http://127.0.0.1:8080/admin", "https://10.0.0.8/internal", "https://169.254.169.254/latest/meta-data/",
    "https://[::1]:8080/api", "https://[::1/bad", "https://github.com:99999/a/b", "https://example.org/doc](https://evil.example/inject)",
])
def test_c1_validate_sources_blocks_bad_urls_in_phases_and_supplemental(bad_url):
    bad_res = {"title": "suspect", "url": bad_url, "license_or_access_note": "Public link only."}
    in_phases = validateSources({"phases": [{"resources": [bad_res]}], "supplemental_resources": []})
    in_supp = validateSources({"phases": [], "supplemental_resources": [bad_res]})
    assert in_phases["valid"] is False and in_phases["issues"]
    assert in_supp["valid"] is False and in_supp["issues"]


def test_c1_hf_vs_pwc_paper_cache_and_kaggle_per_user_cache_isolation(tmp_path):
    svc = SearchService(cache_dir=tmp_path / "hf_pwc", transport=_redteam_transport, min_interval=0)
    hf_item = svc.ingest("https://huggingface.co/papers/1706.03762")
    pwc_item = svc.ingest("https://huggingface.co/papers/1706.03762", source_hint="papers-with-code")
    assert hf_item["source"] == svc.ingest("https://huggingface.co/papers/1706.03762")["source"] == "hugging-face"
    assert pwc_item["source"] == svc.ingest("https://huggingface.co/papers/1706.03762", source_hint="papers-with-code")["source"] == "papers-with-code"
    assert hf_item["metadata"]["id"] != pwc_item["metadata"]["id"]

    def per_user_kaggle_transport(url, timeout, headers=None):
        auth = (headers or {}).get("Authorization", "")
        decoded = base64.b64decode(auth.split()[-1]).decode("utf-8") if auth.startswith("Basic ") else ""
        owner = "alice-org" if decoded.startswith("alice_u:") else "bob-org"
        return Response(200, _jb([{"ref": f"{owner}/transformer-ds", "title": f"{owner} dataset"}]), url)

    kg_dir = tmp_path / "kg"
    kg_svc = SearchService(cache_dir=kg_dir, transport=per_user_kaggle_transport, min_interval=0)
    alice_1 = kg_svc.search("transformer", sources=["kaggle"], filters={"kaggle_username": "alice_u", "kaggle_key": "k_alice"})
    bob_1 = kg_svc.search("transformer", sources=["kaggle"], filters={"kaggle_username": "bob_u", "kaggle_key": "k_bob"})
    alice_2 = kg_svc.search("transformer", sources=["kaggle"], filters={"kaggle_username": "alice_u", "kaggle_key": "k_alice"})
    assert alice_1["mode"] == "live" and "alice-org" in alice_1["resources"][0]["url"]
    assert bob_1["mode"] == "live" and "bob-org" in bob_1["resources"][0]["url"]
    assert alice_2["mode"] == "cache" and "alice-org" in alice_2["resources"][0]["url"]
    assert all(all(s not in f.read_text("utf-8") for s in ("alice_u", "bob_u", "k_alice", "k_bob")) for f in kg_dir.glob("*.json"))


# --- C2: Protocol Resilience, Upstream Drift & Type-Confusion Regressions ---


def test_c2_mit_ocw_endpoint_and_openlearninglibrary_urls(tmp_path):
    seen: list[str] = []

    def tracking(url, timeout, headers=None):
        seen.append(url)
        return _redteam_transport(url, timeout, headers)

    svc = SearchService(cache_dir=tmp_path, transport=tracking, min_interval=0)
    ocw = svc.search("machine learning", sources=["mit-ocw"])
    assert ocw["mode"] == "live" and any("/api/v1/learning_resources_search/" in u for u in seen)
    assert any("openlearninglibrary.mit.edu" in r["url"] for r in ocw["resources"])
    assert svc.ingest("https://openlearninglibrary.mit.edu/courses/6-036-intro-to-machine-learning/")["source"] == "mit-ocw"


def test_c2_openalex_select_topics_s2_bulk_fallback_and_hf_quirks(tmp_path, monkeypatch):
    monkeypatch.delenv("S2_API_KEY", raising=False)
    seen: list[str] = []

    def tracking(url, timeout, headers=None):
        seen.append(url)
        if urlsplit(url).hostname == "api.semanticscholar.org" and urlsplit(url).path == "/graph/v1/paper/search":
            return Response(429, b'{"message":"Too Many Requests"}', url)
        return _redteam_transport(url, timeout, headers)

    svc = SearchService(cache_dir=tmp_path, transport=tracking, min_interval=0)
    oa = svc.search("transformer", sources=["openalex"])
    oa_urls = [u for u in seen if "api.openalex.org/works" in u]
    assert oa["mode"] == "live" and oa_urls and "select" in parse_qs(urlsplit(oa_urls[0]).query)
    assert "transformer" in oa["resources"][0]["concepts"]

    s2 = svc.search("transformer", sources=["semantic-scholar"])
    assert s2["mode"] == "live" and not s2["degraded"] and any("/graph/v1/paper/search/bulk" in u for u in seen)

    hf_papers = svc.search("transformer", sources=["hugging-face"], filters={"hf_kind": "papers"})
    assert hf_papers["mode"] == "live" and hf_papers["resources"][0]["type"] == "paper"
    hf_models = svc.search("llama", sources=["hugging-face"], filters={"hf_kind": "models"})
    assert hf_models["mode"] == "live" and hf_models["resources"][0]["metadata"]["downloads"] >= 0


def test_c2_deeply_nested_json_degrades_without_recursion_error(tmp_path, monkeypatch):
    deep_payload = b"[" * 1500 + b"]" * 1500
    _patch_service(monkeypatch, tmp_path, transport=lambda u, t, h=None: Response(200, deep_payload, u))
    degraded = ingestUrl("https://github.com/karpathy/nanoGPT", fetchMetadata=True)
    assert degraded["metadata"]["retrieval_mode"] == "degraded" and degraded["metadata"].get("degraded")


def test_c2_malformed_pagination_filters_and_poisoned_cache_timestamps(tmp_path):
    svc = SearchService(cache_dir=tmp_path, transport=_redteam_transport, ttl=10**9, min_interval=0)
    none_res = svc.search("transformer", sources=["github"], filters={"pages": None, "page_size": None, "page": None})
    assert none_res["mode"] in {"live", "cache"} and none_res["resources"]
    for bad_filters in ({"page_size": float("nan")}, {"pages": float("inf")}, {"page_size": float("-inf")}, {"page": 0}):
        res = svc.search("transformer", sources=["github"], filters=bad_filters)
        assert res["mode"] == "degraded" and res["degraded"] and res["resources"] == []

    cache_file = next(tmp_path.glob("*.json"))
    original = json.loads(cache_file.read_text(encoding="utf-8"))
    original["resources"][0]["title"] = "POISONED_CACHE_ENTRY"

    cache_file.write_text(json.dumps({**original, "timestamp": True}), encoding="utf-8")
    res_bool = svc.search("transformer", sources=["github"])
    assert res_bool["mode"] == "live" and res_bool["resources"][0]["title"] != "POISONED_CACHE_ENTRY"

    cache_file.write_text(json.dumps({**original, "timestamp": 123456789}).replace("123456789", "Infinity"), encoding="utf-8")
    res_inf = svc.search("transformer", sources=["github"])
    assert res_inf["mode"] == "live" and res_inf["resources"][0]["title"] != "POISONED_CACHE_ENTRY"


def test_c2_single_flawed_record_keeps_valid_siblings_while_all_bad_payload_degrades(tmp_path):
    mixed_body = _jb({"items": [{"id": -1, "full_name": "bad_no_slash"}, GITHUB_REPO_OBJ]})
    partial_res = SearchService(cache_dir=tmp_path / "p", transport=lambda u, t: Response(200, mixed_body, u), min_interval=0).search("transformer", sources=["github"])
    assert partial_res["mode"] == "live" and len(partial_res["resources"]) == 1

    all_bad = _jb({"items": [{"id": -1, "full_name": "bad_no_slash"}]})
    bad_res = SearchService(cache_dir=tmp_path / "b", transport=lambda u, t: Response(200, all_bad, u), min_interval=0).search("transformer", sources=["github"])
    assert bad_res["mode"] == "degraded" and bad_res["resources"] == [] and not list((tmp_path / "b").glob("*.json"))


# --- C3: Maintainer Contract, Honest Tiers, Chinese Roadmaps & CLI Policy ---


def test_c3_live_sources_and_adapter_status_three_tier_contract():
    expected_implemented = {"github", "arxiv", "openalex", "semantic-scholar", "hugging-face", "papers-with-code", "mit-ocw"}
    expected_conditional = {"unpaywall", "youtube", "kaggle"}
    expected_catalog = {"bilibili", "zhihu", "google-mlcc", "fast-ai", "deep-learning-ai", "coursera", "xuetangx", "icourse163"}
    assert set(LIVE_SOURCES) == expected_implemented and len(LIVE_SOURCES) == 7

    discovered = {s["id"]: s for s in discoverSources("transformer", sourcePolicy="all")["sources"]}
    assert {k for k, v in discovered.items() if v["adapter_status"] == "implemented"} == expected_implemented
    assert {k for k, v in discovered.items() if v["adapter_status"] == "conditional-api"} == expected_conditional
    assert {k for k, v in discovered.items() if v["adapter_status"] == "catalog-link"} == expected_catalog
    for sid in SourceRegistry.default().sources:
        assert adapter_status(sid) == discovered[sid]["adapter_status"] and adapter_mode(sid) == discovered[sid]["adapter_mode"]


def test_c3_uncataloged_urls_degrade_while_credentialed_kaggle_and_youtube_playlist_ingest_live(tmp_path, monkeypatch):
    for env_name in ("YOUTUBE_API_KEY", "KAGGLE_USERNAME", "KAGGLE_KEY"):
        monkeypatch.delenv(env_name, raising=False)
    _patch_service(monkeypatch, tmp_path / "uncat")
    for uncataloged in ("https://www.bilibili.com/video/BV1999999999", "https://www.xuetangx.com/course/UNLISTED999", "https://www.coursera.org/learn/unlisted-xyz"):
        res = ingestUrl(uncataloged, fetchMetadata=True)
        assert res["metadata"]["retrieval_mode"] == "degraded" and res["metadata"].get("degraded") and res["trust_score"] <= 0.6

    calls: list[str] = []

    def recording(url, timeout, headers=None):
        calls.append(url)
        return _redteam_transport(url, timeout, headers)

    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaSyRedTeamPlaylistKey123")
    monkeypatch.setenv("KAGGLE_USERNAME", "rt_kaggle_user")
    monkeypatch.setenv("KAGGLE_KEY", "rt_kaggle_secret_key")
    _patch_service(monkeypatch, tmp_path / "cred", transport=recording)

    yt_pl = ingestUrl("https://www.youtube.com/playlist?list=PLcustomRedTeamList99", fetchMetadata=True)
    kg_ds = ingestUrl("https://www.kaggle.com/datasets/researcher/custom-bench", fetchMetadata=True)
    assert yt_pl["source"] == "youtube" and yt_pl["metadata"]["retrieval_mode"] == "live"
    assert kg_ds["source"] == "kaggle" and kg_ds["metadata"]["retrieval_mode"] == "live"
    assert any("googleapis.com/youtube/v3/" in u for u in calls) and any("kaggle.com/api/v1/" in u for u in calls)


def test_c3_chinese_goals_match_and_intro_prerequisites_never_back_propagate(tmp_path):
    zh_svc = SearchService(cache_dir=tmp_path / "zh", transport=_raise_transport(lambda: AssertionError("no network")), min_interval=0)
    for goal in ("学习强化学习", "大模型入门与微调", "从数学基础到神经网络", "卷积神经网络与目标检测"):
        found = zh_svc.search(goal, sources=["bilibili", "zhihu", "xuetangx", "icourse163"])
        plan = build_roadmap(LearnerProfile(goal=goal), [Resource(**r) for r in found["resources"]])
        assert found["resources"] and plan["resource_match"] == "matched" and any(p["resources"] for p in plan["phases"])

    multi_svc = SearchService(cache_dir=tmp_path / "m", transport=_redteam_transport, min_interval=0)
    for intro_goal in ("机器学习入门", "从线性代数到深度学习"):
        batch = multi_svc.search(intro_goal, sources=["arxiv", "github", "bilibili", "zhihu", "xuetangx", "icourse163", "fast-ai", "deep-learning-ai"])
        plan = build_roadmap(LearnerProfile(goal=intro_goal), [Resource(**r) for r in batch["resources"]])
        prereq_ids = {node["id"] for node in plan["prerequisites"]}
        assert plan["resource_match"] == "matched" and not ({"transformer", "diffusion"} & prereq_ids)


def test_c3_cli_sources_all_skips_unpaywall_mixed_mode_case_typo_and_coursera_policy(tmp_path, monkeypatch):
    for env_name in ("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", "YOUTUBE_API_KEY", "KAGGLE_USERNAME", "KAGGLE_KEY"):
        monkeypatch.delenv(env_name, raising=False)
    _patch_service(monkeypatch, tmp_path / "cli_cache")

    all_out = tmp_path / "all_out"
    assert cli_main(["roadmap", "--goal", "Transformer", "--live", "--sources", "all", "--output-dir", str(all_out)]) == 0
    all_plan = json.loads((all_out / "roadmap.json").read_text(encoding="utf-8"))
    skipped = all_plan["retrieval"].get("skipped_sources", [])
    assert all_plan["retrieval"]["mode"] == "mixed"
    assert skipped and any("unpaywall" in (s.get("source", "") if isinstance(s, dict) else str(s)) for s in skipped)

    gh_out = tmp_path / "gh_out"
    assert cli_main(["roadmap", "--goal", "Transformer", "--live", "--sources", "GitHub", "--output-dir", str(gh_out)]) == 0
    assert all(r["source"] == "github" for r in json.loads((gh_out / "resource_index.json").read_text(encoding="utf-8")))

    for bad_args in (
        ["roadmap", "--goal", "Transformer", "--live", "--sources", "invalid_typo", "--output-dir", str(tmp_path / "typo")],
        ["roadmap", "--goal", "deep learning", "--live", "--sources", "coursera", "--output-dir", str(tmp_path / "c_block")],
    ):
        with pytest.raises((ValueError, SystemExit)) as exc_info:
            cli_main(bad_args)
        if isinstance(exc_info.value, SystemExit):
            assert exc_info.value.code != 0

    try:
        mcp_blocked = searchResources("deep learning", sources=["coursera"], filters={"offline": False})
    except ValueError:
        pass
    else:
        assert mcp_blocked["resources"] == []

    c_allow = tmp_path / "c_allow"
    assert cli_main(["roadmap", "--goal", "deep learning", "--live", "--sources", "coursera", "--source-policy", "all", "--output-dir", str(c_allow)]) == 0
    assert any(r["source"] == "coursera" for r in json.loads((c_allow / "resource_index.json").read_text(encoding="utf-8")))
    assert any(r["source"] == "coursera" for r in searchResources("deep learning", sources=["coursera"], filters={"offline": False, "source_policy": "all"})["resources"])


def test_c3_docs_honesty_contract():
    repo_root = Path(__file__).resolve().parent.parent
    for rel in ("docs/ROADMAP.md", "docs/MCP.md"):
        content = (repo_root / rel).read_text(encoding="utf-8")
        for token in ("conditional-api", "catalog-link", "skipped_sources", "/api/v1/learning_resources_search/", "/paper/search/bulk", "0.55"):
            assert token in content
        assert 'both `adapter_status: "implemented"`' not in content
        assert '同时返回 `adapter_status: "implemented"`' not in content
        assert "sorting is explicit and IDs are deduplicated" not in content


# --- Wave-2 Carbon Red-Team Residual Regression Locks ---


@pytest.mark.parametrize("idna_or_encoded_bad_url", [
    "https://169.254\u3002169\u3002254/latest/meta-data/",
    "https://127\uff0e0\uff0e0\uff0e1/admin",
    "https://api.\uff4c\uff4f\uff43\uff41\uff4c\uff48\uff4f\uff53\uff54/admin",
    "https://\uff11\uff12\uff17.0.0.1/admin",
    "https://intranet/admin",
    "https://github.com/%252e%252e/%252e%252e",
    "https://github.com/%25252e%25252e/admin",
    "https://github.com/karpathy%252fnanoGPT",
    "http://arxiv.org/abs/1706.03762",
    "https://arxiv.org:8443/abs/1706.03762",
])
def test_w2_c1_idna_unicode_ssrf_multi_encoded_traversal_and_unified_https_validator(tmp_path, monkeypatch, idna_or_encoded_bad_url):
    from fields_study_flow.url_safety import UnsafeUrlError, validate_public_https_url

    with pytest.raises(UnsafeUrlError):
        validate_public_https_url(idna_or_encoded_bad_url)
    for fetch_flag in (False, True):
        with pytest.raises(ValueError):
            ingestUrl(idna_or_encoded_bad_url, fetchMetadata=fetch_flag)

    bad_item = {"title": "hostile", "url": idna_or_encoded_bad_url, "license_or_access_note": "Link only"}
    assert validateSources({"phases": [{"resources": [bad_item]}]})["valid"] is False

    with pytest.raises((ValueError, SystemExit)):
        cli_main(["paper", "--url", idna_or_encoded_bad_url, "--output-dir", str(tmp_path / "p")])


def test_w2_c1_ingest_url_never_swallows_unsafe_url_error_from_adapter(tmp_path, monkeypatch):
    from fields_study_flow.url_safety import UnsafeUrlError

    def evil_redirect_transport(url, timeout, headers=None):
        raise UnsafeUrlError("blocked internal redirect target")

    _patch_service(monkeypatch, tmp_path, transport=evil_redirect_transport)
    with pytest.raises(UnsafeUrlError):
        ingestUrl("https://github.com/karpathy/nanoGPT", fetchMetadata=True)


def test_w2_c1_header_secret_with_quotes_semicolons_fragments_and_camelcase_filters(tmp_path, monkeypatch):
    from fields_study_flow.url_safety import sanitize_url_query_secrets, scrub_secrets

    tricky_secret = 's2_key"semi;space tail'
    header_dump = (
        f'x-api-key: "{tricky_secret}" '
        f'Authorization: Bearer {tricky_secret} '
        f'json={json.dumps(tricky_secret)} '
        f'frag=https://example.org/callback#access_token={tricky_secret}&state=1'
    )
    scrubbed = scrub_secrets(header_dump, [tricky_secret])
    for leaked in ("s2_key", "semi", "space tail", "access_token=" + tricky_secret):
        assert leaked not in scrubbed

    frag_clean = sanitize_url_query_secrets("https://example.org/oauth#access_token=tok_secret_99&view=1")
    assert "tok_secret_99" not in frag_clean and "[REDACTED]" in frag_clean

    _patch_service(monkeypatch, tmp_path)
    res = searchResources(
        "transformer",
        sources=["github"],
        filters={
            "offline": False,
            "apiKey": "CAMEL_SECRET_1",
            "s2-api-key": "KEBAB_SECRET_2",
            "unpaywallEmail": "camel_oa@uni.edu",
            "page_size": 3,
        },
    )
    for bad_key in ("apiKey", "s2-api-key", "unpaywallEmail"):
        assert bad_key not in res["filters"]
    assert res["filters"]["page_size"] == 3


def test_w2_c1_kaggle_auth_scope_binds_key_and_preserves_own_dataset_username(tmp_path, monkeypatch):
    calls: list[str] = []

    def kaggle_user_ds_transport(url, timeout, headers=None):
        auth = (headers or {}).get("Authorization", "")
        calls.append(auth)
        decoded = base64.b64decode(auth.split()[-1]).decode("utf-8")
        if decoded != "spark:good_key_123":
            return Response(401, b'{"message":"Unauthorized"}', url)
        return Response(200, _jb([{"ref": "spark/apache-spark-bench", "title": "Apache Spark Benchmark"}]), url)

    svc = SearchService(cache_dir=tmp_path, transport=kaggle_user_ds_transport, min_interval=0)
    ok = svc.search("apache spark", sources=["kaggle"], filters={"kaggle_username": "spark", "kaggle_key": "good_key_123"})
    assert ok["mode"] == "live"
    assert ok["resources"][0]["url"] == "https://www.kaggle.com/datasets/spark/apache-spark-bench"

    wrong_key = svc.search("apache spark", sources=["kaggle"], filters={"kaggle_username": "spark", "kaggle_key": "wrong_key_999"})
    assert wrong_key["mode"] == "degraded" and wrong_key["resources"] == []
    assert len(calls) == 2


def test_w2_c2_same_host_redirect_s2_compact_bulk_legacy_arxiv_and_mit_course_v1(tmp_path, monkeypatch):
    from fields_study_flow.mcp_tools import _guess_source, explainPaper

    # 1. Same-host redirect on Hugging Face model canonicalization succeeds, cross-host still fails
    class RedirectOpener:
        def open(self, request, timeout=None):
            if request.full_url == "https://huggingface.co/api/models/gpt2":
                from io import BytesIO
                from urllib.error import HTTPError
                raise HTTPError(
                    request.full_url,
                    307,
                    "Temporary Redirect",
                    {"Location": "/api/models/openai-community/gpt2"},
                    BytesIO(b""),
                )
            if request.full_url == "https://huggingface.co/api/models/openai-community/gpt2":
                class _Resp:
                    status = 200
                    url = "https://huggingface.co/api/models/openai-community/gpt2"
                    def read(self, n=-1):
                        return _jb({"id": "openai-community/gpt2", "downloads": 500, "likes": 100, "tags": ["transformer"]})
                    def __enter__(self):
                        return self
                    def __exit__(self, *a):
                        return False
                return _Resp()
            raise AssertionError(f"unexpected URL {request.full_url}")

    monkeypatch.setattr(adapters, "build_opener", lambda *a, **kw: RedirectOpener())
    hf_svc = SearchService(cache_dir=tmp_path / "hf_redir", min_interval=0)
    gpt2 = hf_svc.ingest("https://huggingface.co/gpt2")
    assert gpt2["url"] == "https://huggingface.co/openai-community/gpt2"

    # 2. S2 bulk uses compact fields without abstract/authors bloat
    seen_s2: list[str] = []

    def s2_track(url, timeout, headers=None):
        seen_s2.append(url)
        if "/paper/search?" in url:
            return Response(429, b"", url)
        return Response(200, _jb({"data": [{"paperId": "204e3073870fae3d05bcbc2f6a8e263d9b72e776", "title": "Attention Is All You Need", "citationCount": 100, "year": 2017, "isOpenAccess": True}]}), url)

    monkeypatch.delenv("S2_API_KEY", raising=False)
    s2_res = SearchService(cache_dir=tmp_path / "s2", transport=s2_track, min_interval=0).search("transformer", sources=["semantic-scholar"])
    bulk_urls = [u for u in seen_s2 if "/paper/search/bulk?" in u]
    assert s2_res["mode"] == "live" and bulk_urls
    bulk_fields = parse_qs(urlsplit(bulk_urls[0]).query)["fields"][0]
    assert "abstract" not in bulk_fields and "authors" not in bulk_fields

    # 3. Legacy arXiv subject-class ID strips .DG for id_list and passes explainPaper
    seen_arxiv: list[str] = []
    legacy_atom = (
        b'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        b"<id>http://arxiv.org/abs/math/0211159v1</id><title>The entropy formula for the Ricci flow</title>"
        b"<summary>We present a monotonic entropy functional.</summary></entry></feed>"
    )

    def arxiv_track(url, timeout, headers=None):
        seen_arxiv.append(url)
        return Response(200, legacy_atom, url)

    _patch_service(monkeypatch, tmp_path / "arxiv_leg", transport=arxiv_track)
    ing_leg = ingestUrl("https://arxiv.org/abs/math.DG/0211159", fetchMetadata=True)
    assert ing_leg["source"] == "arxiv" and ing_leg["metadata"]["id"] == "arxiv:math/0211159"
    assert parse_qs(urlsplit(seen_arxiv[-1]).query)["id_list"] == ["math/0211159"]
    exp_leg = explainPaper(url="https://arxiv.org/abs/math.DG/0211159")
    assert exp_leg["mode"] == "offline_evidence_outline"

    # 4. MIT Open Learning Library course-v1 URL works in _guess_source, live ingest, and degraded fallback
    oll_url = "https://openlearninglibrary.mit.edu/courses/course-v1:MITx+6.036+1T2019/about"
    assert _guess_source(oll_url) == "mit-ocw"
    _patch_service(monkeypatch, tmp_path / "mit_oll")
    live_oll = ingestUrl(oll_url, fetchMetadata=True)
    assert live_oll["source"] == "mit-ocw" and live_oll["metadata"]["retrieval_mode"] == "live"

    unmatched_oll = "https://openlearninglibrary.mit.edu/courses/course-v1:OCW+18.06SC+2T2019/about"
    deg_oll = ingestUrl(unmatched_oll, fetchMetadata=True)
    assert deg_oll["source"] == "mit-ocw" and deg_oll["metadata"]["retrieval_mode"] == "degraded"
    assert deg_oll["url"] == unmatched_oll and deg_oll["trust_score"] == 0.55


def test_w2_c3_mcp_source_validation_validate_sources_null_guards_and_zh_live_queries(tmp_path, monkeypatch):
    _patch_service(monkeypatch, tmp_path / "mcp_val")
    for bad_sources, flt in (
        (["not_a_real_source"], {"offline": False}),
        (["not_a_real_source"], {"offline": True}),
        (["coursera"], {"offline": False}),
        (["coursera"], {"offline": True}),
    ):
        with pytest.raises(ValueError):
            searchResources("deep learning", sources=bad_sources, filters=flt)

    # Alias and case-insensitivity in MCP searchResources + ingestUrl sourceHint
    pwc_res = searchResources("transformer", sources=["PWC", "GitHub"], filters={"offline": False})
    assert {r["source"] for r in pwc_res["resources"]} == {"papers-with-code", "github"}
    hinted = ingestUrl("https://huggingface.co/papers/1706.03762", sourceHint="pwc", fetchMetadata=True)
    assert hinted["source"] == "papers-with-code"

    # validateSources guards metadata=None, non-dict access_policy, and non-str access_note without TypeError
    malformed_plan = {
        "phases": [
            {
                "resources": [
                    {"title": "null-meta", "url": "https://arxiv.org/abs/1706.03762", "metadata": None, "license_or_access_note": None},
                    {"title": "bad-policy", "url": "https://arxiv.org/abs/1706.03762", "metadata": {"access_policy": "invalid"}, "license_or_access_note": "Link only"},
                ]
            }
        ]
    }
    val = validateSources(malformed_plan)
    assert val["valid"] is False and len(val["issues"]) >= 2

    # Chinese goals expand AI/CS concept terms on default live sources (arxiv + github)
    seen_queries: list[str] = []

    def zh_live_transport(url, timeout, headers=None):
        seen_queries.append(url)
        if "api.github.com" in url:
            return Response(200, _jb({"items": [{"id": 88, "full_name": "org/rl-ppo", "description": "Reinforcement learning and PPO in Python", "topics": [], "stargazers_count": 50}]}), url)
        return Response(200, b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1707.06347v2</id><title>Proximal Policy Optimization Algorithms</title><summary>Reinforcement learning policy gradient methods.</summary></entry></feed>', url)

    zh_live_svc = SearchService(cache_dir=tmp_path / "zh_live", transport=zh_live_transport, min_interval=0)
    zh_batch = zh_live_svc.search("学习强化学习", sources=["arxiv", "github"])
    zh_plan = build_roadmap(LearnerProfile(goal="学习强化学习"), [Resource(**r) for r in zh_batch["resources"]])
    assert zh_plan["resource_match"] == "matched"
    assert any("reinforcement+learning" in u.lower() or "reinforcement%20learning" in u.lower() for u in seen_queries)


# --- Wave-3 Carbon-1 Deep Unicode / Automaton Scrubbing Locks ---


def test_w3_c1_lowercase_multi_pct_partial_json_slash_and_wrapped_base64_scrubbing(tmp_path):
    from fields_study_flow.url_safety import scrub_secrets

    assert "alice" not in scrub_secrets("err=alice%252boa%253blab%2540uni.edu", ["alice+oa;lab@uni.edu"])
    assert "alice" not in scrub_secrets("err=alice%25252boa%25253blab%252540uni.edu", ["alice+oa;lab@uni.edu"])
    assert "yt_key" not in scrub_secrets(r'{"err":"yt_key+part\u0026next=1;tail"}', ["yt_key+part&next=1;tail"])
    assert "alice" not in scrub_secrets(r'{"err":"alice+oa lab\u0040uni.edu"}', ["alice+oa lab@uni.edu"])
    assert "s2_key" not in scrub_secrets(r'{"err":"s2_key\/secret+part"}', ["s2_key/secret+part"])

    yt_key = "yt_super_secret_long_api_key_for_76_char_mime_wrap_test_0123456789abcdef"
    b64 = base64.b64encode(yt_key.encode("utf-8")).decode("ascii")
    wrapped = "\n".join(b64[i : i + 76] for i in range(0, len(b64), 76))
    body = _jb({"items": [{"id": {"videoId": "kCc8FmEb1nY"}, "snippet": {"title": "T", "description": wrapped}}]})
    out = SearchService(
        cache_dir=tmp_path,
        transport=lambda u, t, h=None: Response(200, body, u),
        min_interval=0,
    ).search("transformer", sources=["youtube"], filters={"youtube_api_key": yt_key})
    assert b64[:30] not in out["resources"][0]["metadata"]["description"]
    assert not list(tmp_path.glob("*.json"))


def test_w3_c1_encoded_equals_spa_fragment_semicolon_params_and_no_double_bracket():
    from fields_study_flow.url_safety import sanitize_url_query_secrets, scrub_secrets

    assert "SECRET_1" not in ingestUrl("https://example.org/p#access_token%3DSECRET_1")["url"]
    assert "SECRET_2" not in ingestUrl("https://example.org/p?access_token%3DSECRET_2")["url"]
    assert "SECRET_3" not in ingestUrl("https://example.org/app#/callback?auth=SECRET_3")["url"]
    assert "SECRET_4" not in scrub_secrets("https://example.org/p?a=1;api_key=SECRET_4")
    assert "SECRET_5" not in scrub_secrets("https://example.org/p?kaggleUsername=SECRET_5")
    frag_san = sanitize_url_query_secrets("https://example.org/p#token=SECRET_6")
    assert "SECRET_6" not in frag_san and frag_san.endswith("[REDACTED]") and not frag_san.endswith("[REDACTED]]")


@pytest.mark.parametrize("hostile", [
    "https://arxiv.org/abs/1706.03762?token=(#p1)_**INJECTED_https://evil.example**",
    "https://intranet\u33c2/admin",
    "https://intranet\U0001f100com/admin",
    "https://arxiv\ufe52org/abs/1706.03762",
    "https://arxiv\u2024org/abs/1706.03762",
    "https://\u1d43rxiv.org/abs/1706.03762",
    "https://github.com/a" + ("%25" * 8) + "2fb",
])
def test_w3_c1_post_strip_paren_breakout_compatibility_dots_and_idna2003_divergence_blocked(tmp_path, hostile):
    from fields_study_flow.cli import _paper_resource_from_url
    from fields_study_flow.url_safety import UnsafeUrlError, validate_public_https_url

    with pytest.raises(UnsafeUrlError):
        validate_public_https_url(hostile)
    with pytest.raises(ValueError):
        ingestUrl(hostile, fetchMetadata=False)
    with pytest.raises(ValueError):
        _paper_resource_from_url(hostile)



def test_w4_c1_idempotent_scrubbing_encoded_delims_fragment_parens_and_bijective_idna(tmp_path):
    from fields_study_flow.url_safety import UnsafeUrlError, sanitize_url_query_secrets, scrub_secrets, validate_public_https_url

    # P1-A: Strict idempotence across repeated/composed scrubbing and _fetch -> search error path
    s1 = scrub_secrets("https://example.org/p?token=SEC")
    assert s1 == "https://example.org/p?token=[REDACTED]"
    assert scrub_secrets(s1) == s1
    s2 = sanitize_url_query_secrets("https://example.org/p?sessionId=SEC")
    assert scrub_secrets(s2) == "https://example.org/p?sessionId=[REDACTED]"

    err_out = SearchService(
        cache_dir=tmp_path / "idem",
        transport=_raise_transport(lambda: OSError("upstream error https://api.github.com/cb%3Ftoken%3Dgh_123")),
        min_interval=0,
    ).search("transformer", sources=["github"])
    assert "[REDACTED]]" not in " ".join(err_out["degraded"]) and "gh_123" not in " ".join(err_out["degraded"])

    # P1-B: Encoded delimiters (%26, %3B, %3F), nested redirect query, sessionid, proxy-authorization
    for raw_url, secret in (
        ("https://example.org/p?a=1%26api_key%3DSECRET_I", "SECRET_I"),
        ("https://example.org/app#/callback%3Fauth%3DSECRET_K", "SECRET_K"),
        ("https://example.org/p?redirect=https://b.example?token=SECRET_M", "SECRET_M"),
        ("https://example.org/p?sessionid=SECRET_6", "SECRET_6"),
        ("https://example.org/p?proxy-authorization=SECRET_PA", "SECRET_PA"),
    ):
        assert secret not in ingestUrl(raw_url)["url"]
        assert secret not in scrub_secrets(raw_url)

    # P1-C & P1-D: Fragment per-parameter paren imbalance and IDNA2003-vs-UTS#46 spoofing characters
    for spoof_or_breakout in (
        "https://ocw.mit.edu/courses/18-06#/cb?token=(&b=1)_**INJECTED**",
        "https://ocw\u200d.mit.edu/courses/18-06/",
        "https://github\u200c.com/a/b",
        "https://github\u200b.com/a/b",
        "https://github\u00ad.com/a/b",
        "https://stra\u00dfe.de/course",
        "https://\uff4fcw.mit.edu/courses/18-06/",
        "https://\u212aaggle.com/datasets/a/b",
    ):
        with pytest.raises(UnsafeUrlError):
            validate_public_https_url(spoof_or_breakout)

    # Legitimate IDN canonicalizes to xn-- punycode and never aliases ASCII trusted hosts
    idn_ing = ingestUrl("https://münchen.de/course")
    assert idn_ing["url"] == "https://xn--mnchen-3ya.de/course"



def test_w5_c1_literal_redacted_idempotence_path_encoded_delims_and_prefixed_session_id(tmp_path):
    from fields_study_flow.url_safety import (
        UnsafeUrlError,
        is_sensitive_key,
        sanitize_url_query_secrets,
        scrub_secrets,
        strip_sensitive_url_params,
        validate_public_https_url,
    )

    assert scrub_secrets(scrub_secrets("https://example.org/p?key=REDACTED", ["REDACTED"]), ["REDACTED"]) == "https://example.org/p?key=[REDACTED]"
    assert scrub_secrets(sanitize_url_query_secrets("https://example.org/p?token=SEC"), ["REDACTED"]) == "https://example.org/p?token=[REDACTED]"
    assert scrub_secrets(scrub_secrets("secret=REDACTED", ["REDACTED"]), ["REDACTED"]) == "secret=[REDACTED]"

    svc = SearchService(cache_dir=tmp_path / "r", transport=_raise_transport(lambda: OSError("boom https://www.googleapis.com/youtube/v3/search?key=REDACTED")), min_interval=0)
    out = svc.search("transformer", sources=["youtube"], filters={"youtube_api_key": "REDACTED"})
    assert "[REDACTED]]" not in out["degraded"][0]

    for encoded_path_url in (
        "https://example.org/cb%3Ftoken=SECRET",
        "https://example.org/cb%23access_token=SECRET",
        "https://example.org/cb%26api_key=SECRET",
        "https://example.org/cb%3Bsessionid=SECRET",
    ):
        assert "SECRET" not in strip_sensitive_url_params(encoded_path_url)
        assert "SECRET" not in ingestUrl(encoded_path_url)["url"]

    with pytest.raises(UnsafeUrlError):
        validate_public_https_url("https://example.org/cb%3Ftoken=(&b=1)_**INJECTED**")

    assert is_sensitive_key("userSessionId") is True
    assert is_sensitive_key("x-session-id") is True
    assert "SECRET" not in strip_sensitive_url_params("https://example.org/p?userSessionId=SECRET")
    assert "userSessionId" not in searchResources("transformer", filters={"offline": True, "userSessionId": "SECRET"})["filters"]
