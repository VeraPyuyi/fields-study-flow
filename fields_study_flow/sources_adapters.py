"""Multi-platform metadata & URL ingest adapters across policy-compliant capability tiers."""
from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import re
import tempfile
from threading import Lock
import time
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, unquote_plus, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET

from fields_study_flow.concepts import ALIASES, tokenize
from fields_study_flow.models import Resource
from fields_study_flow.offline_catalog import offline_resources_for_goal
from fields_study_flow.platform_catalogs import (
    ingest_platform_url,
    search_platform_catalog,
)
from fields_study_flow.prerequisites import GRAPH
from fields_study_flow.sources import ADAPTER_MODES, VALID_SOURCE_POLICIES, SourceRegistry, normalize_source_id
from fields_study_flow.url_safety import (
    UnsafeUrlError,
    is_sensitive_key,
    normalized_public_host,
    safe_exc_text,
    sanitize_url_query_secrets,
    scrub_secrets,
    strip_sensitive_query_text,
    strip_sensitive_url_params,
    validate_public_https_url,
)

USER_AGENT = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
_ARXIV_ID_RE = re.compile(r"(?:\d{4}\.\d{4,5}|[A-Za-z-]+(?:\.[A-Za-z-]+)?/\d{7})(?:v\d+)?")
_DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:+<>[\]A-Za-z0-9]+")
_SAFE_SLUG_RE = re.compile(r"(?!\.\.?$)[A-Za-z0-9._-]{1,128}")
_MIT_COURSE_SLUG_RE = re.compile(r"(?!\.\.?$)[A-Za-z0-9._:+=-]{1,160}")
_HF_ITEM_ID_RE = re.compile(r"(?!\.\.?(?:/|$))[A-Za-z0-9._-]{1,128}(?:/(?!\.\.?$)[A-Za-z0-9._-]{1,128})?")
_KAGGLE_REF_RE = re.compile(r"(?!\.\.?/)[A-Za-z0-9._-]{1,128}/(?!\.\.?$)[A-Za-z0-9._-]{1,128}")
_S2_FIELDS = "paperId,title,url,abstract,citationCount,year,isOpenAccess,openAccessPdf,authors"
_S2_BULK_FIELDS = "paperId,title,citationCount,year,isOpenAccess,openAccessPdf"
_OPENALEX_SELECT = "id,display_name,title,cited_by_count,publication_year,open_access,doi,concepts,topics"
_ARXIV_BOOL_OPS = frozenset({"AND", "OR", "NOT", "ANDNOT"})
_KNOWN_CONCEPTS: frozenset[str] = frozenset(GRAPH) | frozenset(ALIASES)
_CJK_SEARCH_EXPANSIONS: dict[str, str] = {
    "math": "mathematics",
    "linear algebra": "linear algebra",
    "probability": "probability statistics",
    "python": "python",
    "machine learning": "machine learning",
    "deep learning": "deep learning neural network",
    "transformer": "transformer",
    "attention": "attention mechanism",
    "diffusion": "diffusion models",
    "llm": "large language model llm",
    "cnn": "convolutional neural network cnn",
    "yolo": "object detection yolo",
    "reinforcement learning": "reinforcement learning",
    "ppo": "proximal policy optimization ppo",
    "database": "database",
    "transaction": "database transaction",
    "regression": "linear logistic regression",
    "nlp": "natural language processing nlp",
    "data structures": "data structures",
    "algorithms": "algorithms",
    "operating systems": "operating systems",
}
_CJK_EXTRA_MODIFIERS: tuple[tuple[str, str], ...] = (
    ("微调", "fine-tuning"),
    ("预训练", "pretraining"),
    ("自然语言处理", "natural language processing"),
    ("数据结构", "data structures"),
    ("算法", "algorithms"),
)
_HF_RESERVED_PREFIXES = frozenset(
    {
        "api",
        "models",
        "datasets",
        "spaces",
        "papers",
        "docs",
        "tasks",
        "blog",
        "settings",
        "login",
        "join",
        "organizations",
        "pricing",
        "enterprise",
        "collections",
        "posts",
        "chat",
    }
)


def _is_safe_slug(value: str) -> bool:
    return isinstance(value, str) and bool(_SAFE_SLUG_RE.fullmatch(value))


def _is_mit_course_slug(value: str) -> bool:
    return isinstance(value, str) and bool(_MIT_COURSE_SLUG_RE.fullmatch(value))


def _mit_search_hint(slug: str) -> str:
    if slug.lower().startswith("course-v1:"):
        body = slug.split(":", 1)[1]
        tokens = [part for part in body.split("+") if part]
        if len(tokens) >= 2:
            return tokens[1]
        return " ".join(tokens)
    return slug


def _parse_filter_int(value: Any, default: int, *, allow_zero: bool = False) -> tuple[int, bool]:
    """Return (parsed_int, is_valid). None is treated as omitted and valid."""
    if value is None:
        return default, True
    if isinstance(value, bool):
        return default, False
    if isinstance(value, int):
        return value, (value >= 0 if allow_zero else value > 0)
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return default, False
        parsed = int(value)
        return parsed, (parsed >= 0 if allow_zero else parsed > 0)
    if isinstance(value, str):
        stripped = value.strip()
        if re.fullmatch(r"[+-]?\d+", stripped):
            try:
                parsed = int(stripped)
            except ValueError:
                return default, False
            return parsed, (parsed >= 0 if allow_zero else parsed > 0)
    return default, False


def _reject_nonfinite_json_constant(token: str) -> Any:
    raise ValueError(f"non-finite JSON numeric constant {token!r} is not permitted")


def _loads_strict_json(raw: bytes | str) -> Any:
    return json.loads(raw, parse_constant=_reject_nonfinite_json_constant)


@dataclass
class Response:
    status: int
    body: bytes
    url: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def public_get(url: str, timeout: float, headers: dict[str, str] | None = None) -> Response:
    orig_host = normalized_public_host(url)
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, application/atom+xml",
    }
    if headers:
        req_headers.update(headers)

    current_url = url
    for hop in range(3):
        request = Request(current_url, headers=req_headers)
        try:
            with build_opener(NoRedirect).open(request, timeout=timeout) as response:
                return Response(response.status, response.read(2_000_001), response.url)
        except HTTPError as exc:
            try:
                location = exc.headers.get("Location") if exc.headers else None
            finally:
                exc.close()
            if exc.code in {301, 302, 303, 307, 308} and location and hop < 2:
                next_url = urljoin(current_url, location.strip())
                next_host = normalized_public_host(next_url)
                if next_host != orig_host:
                    return Response(exc.code, b"", next_url)
                current_url = next_url
                continue
            return Response(exc.code, b"", current_url)
    return Response(310, b"", current_url)


# Shared by every service instance in this process, independently per API host.
_SOURCE_LOCKS: dict[str, Lock] = {
    "api.github.com": Lock(),
    "export.arxiv.org": Lock(),
    "api.openalex.org": Lock(),
    "api.semanticscholar.org": Lock(),
    "api.unpaywall.org": Lock(),
    "huggingface.co": Lock(),
    "api.learn.mit.edu": Lock(),
    "www.googleapis.com": Lock(),
    "www.kaggle.com": Lock(),
}
_LOCK_GUARD = Lock()
_LAST_REQUEST: dict[str, float] = {}


def _host_lock(host: str) -> Lock:
    lock = _SOURCE_LOCKS.get(host)
    if lock is not None:
        return lock
    with _LOCK_GUARD:
        return _SOURCE_LOCKS.setdefault(host, Lock())


def _is_safe_https_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        validate_public_https_url(value)
        return True
    except UnsafeUrlError:
        return False


_DOI_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "https://api.unpaywall.org/v2/",
    "http://api.unpaywall.org/v2/",
    "doi:",
)
_MALFORMED_PCT_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def _has_balanced_delimiters(value: str) -> bool:
    pairs = {")": "(", "]": "[", ">": "<"}
    openers = frozenset(pairs.values())
    stack: list[str] = []
    for ch in value:
        if ch in openers:
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack[-1] != pairs[ch]:
                return False
            stack.pop()
    return not stack


def _expand_markdown_links(text: str, *, keep_labels: bool) -> str:
    """Replace inline Markdown links [label](target) without truncating internal SICI parentheses."""
    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i] == "[" and (i == 0 or text[i - 1].isspace() or text[i - 1] in "([<\"'"):
            close_bracket = text.find("]", i + 1)
            if close_bracket != -1 and "[" not in text[i + 1 : close_bracket]:
                if close_bracket + 1 < n and text[close_bracket + 1] == "(":
                    tok_end = close_bracket + 2
                    while tok_end < n and not text[tok_end].isspace():
                        tok_end += 1
                    raw_tail = text[close_bracket + 2 : tok_end]
                    trail_punct = ""
                    for _ in range(8):
                        prev_tail = raw_tail
                        while raw_tail and raw_tail[-1] in ".,;":
                            trail_punct = raw_tail[-1] + trail_punct
                            raw_tail = raw_tail[:-1]
                        if (
                            raw_tail.endswith(")")
                            and raw_tail.count(")") > raw_tail.count("(") + 1
                            and unquote(raw_tail).count(")") > unquote(raw_tail).count("(") + 1
                        ):
                            raw_tail = raw_tail[:-1]
                            continue
                        if raw_tail and raw_tail[-1] in "]>\"'" and raw_tail.count(")") >= 1:
                            if raw_tail[-1] == "]" and not (
                                raw_tail.count("]") > raw_tail.count("[")
                                and unquote(raw_tail).count("]") > unquote(raw_tail).count("[")
                            ):
                                pass
                            elif raw_tail[-1] == ">" and not (
                                raw_tail.count(">") > raw_tail.count("<")
                                and unquote(raw_tail).count(">") > unquote(raw_tail).count("<")
                            ):
                                pass
                            else:
                                raw_tail = raw_tail[:-1]
                                continue
                        if raw_tail == prev_tail:
                            break
                    if raw_tail.endswith(")"):
                        target = raw_tail[:-1]
                        label = text[i + 1 : close_bracket]
                        out.append(" ")
                        if keep_labels and label.strip():
                            out.append(f" {label} ")
                        if target:
                            out.append(f" {target} ")
                        if trail_punct:
                            out.append(trail_punct)
                        out.append(" ")
                        i = tok_end
                        continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _peel_prose_wrappers(raw_tok: str) -> str:
    cur = raw_tok.strip()
    for _ in range(8):
        prev = cur
        if not cur:
            break
        if not cur.lower().endswith(("%2e", "%2c", "%3b")):
            cur = cur.rstrip(".,;")
        if len(cur) >= 2 and cur[0] == cur[-1] and cur[0] in {'"', "'"}:
            cur = cur[1:-1]
            continue
        if cur.startswith("<") and cur.endswith(">") and not cur.lower().endswith("%3e"):
            cur = cur[1:-1]
            continue
        if (
            cur.startswith("(")
            and cur.endswith(")")
            and not cur.lower().endswith("%29")
            and _has_balanced_delimiters(cur[1:-1])
            and _has_balanced_delimiters(unquote(cur[1:-1]))
        ):
            cur = cur[1:-1]
            continue
        if (
            cur.startswith("[")
            and cur.endswith("]")
            and not cur.lower().endswith("%5d")
            and _has_balanced_delimiters(cur[1:-1])
            and _has_balanced_delimiters(unquote(cur[1:-1]))
        ):
            cur = cur[1:-1]
            continue
        if (
            not cur.lower().endswith("%29")
            and cur.endswith(")")
            and cur.count(")") > cur.count("(")
            and unquote(cur).count(")") > unquote(cur).count("(")
        ):
            cur = cur[:-1]
            continue
        if (
            not cur.lower().endswith("%5d")
            and cur.endswith("]")
            and cur.count("]") > cur.count("[")
            and unquote(cur).count("]") > unquote(cur).count("[")
        ):
            cur = cur[:-1]
            continue
        if (
            cur.startswith("(")
            and cur.count("(") > cur.count(")")
            and unquote(cur).count("(") > unquote(cur).count(")")
        ):
            cur = cur[1:]
            continue
        if (
            cur.startswith("[")
            and cur.count("[") > cur.count("]")
            and unquote(cur).count("[") > unquote(cur).count("]")
        ):
            cur = cur[1:]
            continue
        if cur == prev:
            break
    return cur


def _canonical_doi_url(doi: str) -> str:
    return "https://doi.org/" + "/".join(
        quote(seg, safe="-._:()+~").replace(")(", "%29%28") for seg in doi.split("/")
    )


def _validate_decoded_doi(decoded: str) -> str | None:
    if (
        not decoded
        or "\\" in decoded
        or "%00" in decoded.lower()
        or any(ch.isspace() or ord(ch) <= 0x1F or ord(ch) == 0x7F for ch in decoded)
    ):
        return None
    segments = decoded.split("/")
    if len(segments) < 2 or any(not seg or seg in {".", ".."} for seg in segments):
        return None
    if not _DOI_RE.fullmatch(decoded):
        return None
    if not _has_balanced_delimiters(decoded):
        return None
    if not _is_safe_https_url(_canonical_doi_url(decoded)):
        return None
    return decoded


def _extract_doi(raw: str, *, strict: bool = False) -> str | None:
    if not isinstance(raw, str) or not raw or "\x00" in raw or "%00" in raw.lower():
        return None
    if any((ord(ch) <= 0x1F and ch not in " \t\r\n") or ord(ch) == 0x7F for ch in raw):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None

    is_explicit = strict
    remainder = cleaned
    lowered = cleaned.lower()
    for prefix in _DOI_PREFIXES:
        if lowered.startswith(prefix):
            after = cleaned[len(prefix) :]
            if not strict and any(ch.isspace() for ch in after):
                break
            if prefix.startswith("http"):
                after = after.split("#", 1)[0].split("?", 1)[0]
            remainder = after
            is_explicit = True
            break

    if is_explicit:
        if (
            not remainder
            or "\\" in remainder
            or _MALFORMED_PCT_RE.search(remainder)
            or any(ch.isspace() or ord(ch) <= 0x1F or ord(ch) == 0x7F for ch in remainder)
        ):
            return None
        if not strict:
            remainder = _peel_prose_wrappers(remainder)
        if not _has_balanced_delimiters(remainder):
            return None
        return _validate_decoded_doi(unquote(remainder))

    normalized_text = _expand_markdown_links(cleaned, keep_labels=False)
    for raw_tok in normalized_text.split():
        if (
            not raw_tok
            or "\\" in raw_tok
            or _MALFORMED_PCT_RE.search(raw_tok)
            or any(ord(ch) <= 0x1F or ord(ch) == 0x7F for ch in raw_tok)
        ):
            continue
        tok = _peel_prose_wrappers(raw_tok)
        if not tok:
            continue
        tok_lower = tok.lower()
        for prefix in _DOI_PREFIXES:
            if tok_lower.startswith(prefix) and len(tok) > len(prefix):
                tok = tok[len(prefix) :]
                if prefix.startswith("http"):
                    tok = tok.split("#", 1)[0].split("?", 1)[0]
                tok = _peel_prose_wrappers(tok)
                break
        if not tok or _MALFORMED_PCT_RE.search(tok) or not _has_balanced_delimiters(tok):
            continue
        validated = _validate_decoded_doi(unquote(tok))
        if validated is not None:
            return validated
    return None


def _sanitize_arxiv_query(query: str) -> str:
    if not isinstance(query, str):
        return ""
    raw_tokens = [tok.strip('()"') for tok in query.split()]
    tokens = [tok for tok in raw_tokens if tok]
    while tokens and tokens[0].upper() in _ARXIV_BOOL_OPS:
        tokens.pop(0)
    while tokens and tokens[-1].upper() in _ARXIV_BOOL_OPS:
        tokens.pop()
    cleaned: list[str] = []
    for tok in tokens:
        upper = tok.upper()
        if upper in _ARXIV_BOOL_OPS:
            if not cleaned or cleaned[-1].upper() in _ARXIV_BOOL_OPS:
                continue
            cleaned.append("ANDNOT" if upper == "NOT" else upper)
        else:
            cleaned.append(tok)
    while cleaned and cleaned[-1].upper() in _ARXIV_BOOL_OPS:
        cleaned.pop()
    return " ".join(cleaned)


def _sanitize_github_query(query: str) -> str:
    if not isinstance(query, str):
        return ""
    raw_tokens = [tok.strip("()") for tok in query.split()]
    tokens = [tok for tok in raw_tokens if tok]
    gh_ops = {"AND", "OR", "NOT"}
    while tokens and tokens[0].upper() in _ARXIV_BOOL_OPS:
        tokens.pop(0)
    while tokens and tokens[-1].upper() in _ARXIV_BOOL_OPS:
        tokens.pop()
    cleaned: list[str] = []
    for tok in tokens:
        upper = tok.upper()
        if upper in _ARXIV_BOOL_OPS:
            if not cleaned or cleaned[-1].upper() in gh_ops:
                continue
            cleaned.append("NOT" if upper == "ANDNOT" else upper)
        else:
            cleaned.append(tok)
    while cleaned and cleaned[-1].upper() in gh_ops:
        cleaned.pop()
    return " ".join(cleaned)


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _english_api_query(query: str) -> str:
    """Expand CJK AI/CS concept terms into canonical English keywords for English-indexed APIs."""
    if not _has_cjk(query):
        return query
    tokens = tokenize(query)
    parts: list[str] = []
    for ascii_word in re.findall(r"[A-Za-z0-9][A-Za-z0-9._+-]*", query):
        if len(ascii_word) >= 2:
            parts.append(ascii_word.lower())
    for canonical in ALIASES:
        if canonical in tokens:
            parts.extend(_CJK_SEARCH_EXPANSIONS.get(canonical, canonical).split())
    for zh_term, en_term in _CJK_EXTRA_MODIFIERS:
        if zh_term in query:
            parts.extend(en_term.split())
    deduped = list(dict.fromkeys(parts))
    return " ".join(deduped) if deduped else query


def _normalize_key_snake(key: Any) -> str:
    decoded = unquote_plus(str(key)).strip()
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", decoded).lower()
    return re.sub(r"[-\s.]+", "_", snake).strip("_")


def _collect_active_secrets(
    filters: Mapping[str, Any] | None = None, *, include_usernames: bool = False
) -> tuple[str, ...]:
    collected: list[str] = []
    filter_kg_user = ""
    filter_kg_key = ""
    if isinstance(filters, Mapping):
        for raw_key, val in filters.items():
            if not isinstance(val, str) or not val.strip():
                continue
            snake = _normalize_key_snake(raw_key)
            if snake == "kaggle_username":
                filter_kg_user = val.strip()
                if include_usernames:
                    collected.append(filter_kg_user)
                continue
            if snake == "kaggle_key":
                filter_kg_key = val.strip()
            if is_sensitive_key(raw_key):
                collected.append(val.strip())
    for env_name in (
        "FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL",
        "YOUTUBE_API_KEY",
        "KAGGLE_KEY",
        "S2_API_KEY",
    ):
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            collected.append(env_val)

    env_kg_user = os.environ.get("KAGGLE_USERNAME", "").strip()
    if include_usernames and env_kg_user:
        collected.append(env_kg_user)

    kg_user = filter_kg_user or env_kg_user
    kg_key = filter_kg_key or os.environ.get("KAGGLE_KEY", "").strip()
    if kg_user and kg_key:
        pair = f"{kg_user}:{kg_key}"
        collected.append(pair)
        collected.append(base64.b64encode(pair.encode("utf-8")).decode("ascii"))
    return tuple(dict.fromkeys(collected))


def _infer_source_from_api_url(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if host == "api.github.com":
        return "github"
    if host == "export.arxiv.org":
        return "arxiv"
    if host == "api.openalex.org":
        return "openalex"
    if host == "api.semanticscholar.org":
        return "semantic-scholar"
    if host == "api.unpaywall.org":
        return "unpaywall"
    if host == "huggingface.co":
        if path.startswith("/api/papers/search"):
            return "papers-with-code"
        if path.startswith("/api/datasets"):
            return "hugging-face:datasets"
        if path.startswith("/api/spaces"):
            return "hugging-face:spaces"
        if path.startswith("/api/papers/"):
            return "hugging-face:papers"
        return "hugging-face:models"
    if host == "api.learn.mit.edu":
        return "mit-ocw"
    if host == "www.googleapis.com":
        if path.endswith("/playlists"):
            return "youtube:playlist"
        return "youtube"
    if host == "www.kaggle.com":
        return "kaggle"
    raise ValueError(f"unrecognized API host: {host}")


def _validate_cached_resource_dict(item: Any) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError("cached resource must be an object")
    resource = Resource(**item)
    for str_field in (
        "title",
        "url",
        "source",
        "type",
        "language",
        "difficulty",
        "estimated_time",
        "license_or_access_note",
        "why_recommended",
        "translation_note",
    ):
        if not isinstance(getattr(resource, str_field), str):
            raise ValueError(f"invalid cached resource field {str_field}")
    if not resource.title.strip() or not resource.source.strip() or not resource.type.strip():
        raise ValueError("cached resource required text fields must be non-empty")
    validate_public_https_url(resource.url)
    if (
        isinstance(resource.trust_score, bool)
        or not isinstance(resource.trust_score, (int, float))
        or not math.isfinite(resource.trust_score)
        or not (0.0 <= float(resource.trust_score) <= 1.0)
    ):
        raise ValueError("invalid cached resource trust_score")
    if (
        isinstance(resource.score, bool)
        or not isinstance(resource.score, (int, float))
        or not math.isfinite(resource.score)
    ):
        raise ValueError("invalid cached resource score")
    for list_field in ("concepts", "prerequisites", "missing_concepts"):
        seq = getattr(resource, list_field)
        if not isinstance(seq, list) or not all(isinstance(elem, str) for elem in seq):
            raise ValueError(f"invalid cached resource {list_field}")
    if not isinstance(resource.metadata, dict):
        raise ValueError("invalid cached resource metadata")
    if not isinstance(resource.score_components, dict) or not all(
        isinstance(k, str) and not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)
        for k, v in resource.score_components.items()
    ):
        raise ValueError("invalid cached resource score_components")
    return resource.to_dict()


def _parse_items_resilient(items: list[Any], parse_one: Callable[[Any], dict[str, Any]]) -> list[dict[str, Any]]:
    if not items:
        return []
    output: list[dict[str, Any]] = []
    first_error: Exception | None = None
    for item in items:
        try:
            output.append(parse_one(item))
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            if first_error is None:
                first_error = exc
    if not output and first_error is not None:
        raise first_error
    return output


class SearchService:
    def __init__(self, cache_dir=None, transport=public_get, timeout=5, ttl=3600, min_interval=3):
        self.cache_dir = Path(cache_dir or os.environ.get("FIELDS_STUDY_FLOW_CACHE", Path.home() / ".cache" / "fields-study-flow"))
        self.transport, self.timeout, self.ttl, self.min_interval = transport, timeout, ttl, min_interval

    def _call_transport(self, url: str, extra_headers: dict[str, str] | None = None) -> Response:
        if not extra_headers:
            return self.transport(url, self.timeout)
        try:
            sig = inspect.signature(self.transport)
        except (TypeError, ValueError):
            return self.transport(url, self.timeout)

        params = list(sig.parameters.values())
        headers_param = sig.parameters.get("headers")
        if headers_param is not None and headers_param.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return self.transport(url, self.timeout, headers=extra_headers)
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params):
            return self.transport(url, self.timeout, headers=extra_headers)
        positional = [
            p
            for p in params
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(positional) >= 3 or any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
            return self.transport(url, self.timeout, extra_headers)
        return self.transport(url, self.timeout)

    def _fetch(
        self,
        url: str,
        source: str | None = None,
        *,
        cache_url: str | None = None,
        extra_headers: dict[str, str] | None = None,
        redact_values: tuple[str, ...] = (),
        error_redact_values: tuple[str, ...] | None = None,
        auth_scope: str = "public",
    ) -> tuple[list[dict[str, Any]], str]:
        resolved_source = source or _infer_source_from_api_url(url)
        raw_cache_url = cache_url or url
        effective_cache_url = sanitize_url_query_secrets(raw_cache_url)
        cache_material = f"{resolved_source}:{auth_scope}:{effective_cache_url}"
        key = hashlib.sha256(cache_material.encode("utf-8")).hexdigest()
        path = self.cache_dir / (key + ".json")
        try:
            data = _loads_strict_json(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("invalid cache envelope")
            ts = data.get("timestamp")
            if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
                raise ValueError("invalid cache timestamp")
            now_ts = time.time()
            if ts > now_ts + 60:
                raise ValueError("future cache timestamp rejected")
            cached = data.get("resources")
            if not isinstance(cached, list):
                raise ValueError("invalid cached resources")
            validated_cached = [_validate_cached_resource_dict(item) for item in cached]
            if now_ts - ts < self.ttl:
                return validated_cached, "cache"
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass

        try:
            host = normalized_public_host(url)
            with _host_lock(host):
                delay = self.min_interval - (time.monotonic() - _LAST_REQUEST.get(host, float("-inf")))
                if delay > 0:
                    time.sleep(delay)
                _LAST_REQUEST[host] = time.monotonic()
                response = self._call_transport(url, extra_headers=extra_headers)
            try:
                resp_host = normalized_public_host(response.url)
            except UnsafeUrlError as url_exc:
                raise ValueError(f"redirect rejected: {safe_exc_text(url_exc)}") from url_exc
            if resp_host != host:
                raise ValueError("redirect rejected")
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}; no automatic retry")
            if len(response.body) > 2_000_000:
                raise ValueError("metadata response too large")
            resources = self._normalize(response.body, resolved_source)
        except Exception as exc:
            if isinstance(exc, UnsafeUrlError):
                raise
            err_secrets = tuple(
                dict.fromkeys(
                    (*(error_redact_values or ()), *redact_values, *_collect_active_secrets(include_usernames=True))
                )
            )
            raw_msg = safe_exc_text(exc)
            clean_msg = scrub_secrets(raw_msg, err_secrets)
            if err_secrets or clean_msg != raw_msg or not isinstance(exc, (OSError, ValueError)):
                raise ValueError(clean_msg) from None
            raise

        resource_secrets = (
            redact_values
            if resolved_source == "kaggle"
            else tuple(dict.fromkeys((*redact_values, *_collect_active_secrets(include_usernames=True))))
        )
        pre_cleaned_resources = [
            {**res, "url": strip_sensitive_url_params(res["url"])} if isinstance(res.get("url"), str) else res
            for res in resources
        ]

        def _scrub_obj(obj):
            if isinstance(obj, str):
                return scrub_secrets(obj, resource_secrets)
            if isinstance(obj, list):
                return [_scrub_obj(v) for v in obj]
            if isinstance(obj, dict):
                return {k: _scrub_obj(v) for k, v in obj.items()}
            return obj

        scrubbed_resources = _scrub_obj(pre_cleaned_resources)
        probe_json = json.dumps(resources, ensure_ascii=False, allow_nan=False)
        had_echoed_secret = (
            (pre_cleaned_resources != resources)
            or (scrubbed_resources != pre_cleaned_resources)
            or (scrub_secrets(probe_json, resource_secrets) != probe_json)
        )
        for res in scrubbed_resources:
            if isinstance(res.get("url"), str):
                validate_public_https_url(res["url"])
        resources = scrubbed_resources

        temporary = None
        if not had_echoed_secret:
            try:
                serialized = json.dumps(
                    {"timestamp": time.time(), "resources": resources},
                    ensure_ascii=False,
                    allow_nan=False,
                )
                if scrub_secrets(serialized, resource_secrets) != serialized:
                    raise ValueError("refusing to write credential material to disk cache")
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.cache_dir, suffix=".tmp", delete=False
                ) as handle:
                    temporary = Path(handle.name)
                    handle.write(serialized)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            except (OSError, ValueError, TypeError):
                pass
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return resources, "live"

    def _normalize(self, body: bytes, source: str) -> list[dict[str, Any]]:
        base_source = source.split(":", 1)[0]
        try:
            return self._parse_metadata(body, source)
        except (ValueError, TypeError, KeyError, AttributeError, ET.ParseError, RecursionError, OverflowError) as exc:
            kind = "XML" if base_source == "arxiv" else "JSON"
            raise ValueError(f"{base_source} {kind} metadata: {safe_exc_text(exc)}") from exc

    def _parse_metadata(self, body: bytes, source: str) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat()

        if source == "github":
            payload = _loads_strict_json(body)
            if not isinstance(payload, dict):
                raise ValueError("response must be an object")
            items = payload["items"] if "items" in payload else [payload]
            if not isinstance(items, list):
                raise ValueError("items must be an array")

            def _parse_github_item(item: Any) -> dict[str, Any]:
                if not isinstance(item, dict):
                    raise ValueError("repository must be an object")
                name = item.get("full_name")
                if not isinstance(name, str) or len(name.split("/")) != 2:
                    raise ValueError("invalid repository full_name")
                owner, repo = name.split("/")
                if not (_is_safe_slug(owner) and _is_safe_slug(repo)):
                    raise ValueError("invalid repository full_name")
                if type(item.get("id")) is not int or item["id"] <= 0:
                    raise ValueError("repository id must be a positive integer")
                topics = item.get("topics", [])
                if not isinstance(topics, list) or not all(isinstance(topic, str) for topic in topics):
                    raise ValueError("topics must be an array of strings")
                stars = item.get("stargazers_count", 0)
                if stars is None:
                    stars = 0
                if type(stars) is not int or stars < 0:
                    raise ValueError("stargazers_count must be a nonnegative integer")
                for field in ("description", "language"):
                    if item.get(field) is not None and not isinstance(item[field], str):
                        raise ValueError(f"{field} must be text or null")
                description_text = item.get("description") or ""
                inferred = sorted(_KNOWN_CONCEPTS & tokenize(name + " " + description_text + " " + " ".join(topics)))
                merged_concepts = list(dict.fromkeys([*topics, *inferred]))
                repo_url = "https://github.com/" + name
                validate_public_https_url(repo_url)
                return Resource(
                    title=name,
                    url=repo_url,
                    source="github",
                    type="repository",
                    language="zh-CN" if _has_cjk(description_text) else "en",
                    concepts=merged_concepts,
                    trust_score=0.7,
                    metadata={
                        "id": f"github:{item['id']}",
                        "retrieved_at": now,
                        "source": "github",
                        "description": item.get("description"),
                        "code_language": item.get("language"),
                        "stars": stars,
                        "access_policy": {"action": "metadata", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(items, _parse_github_item)

        if source == "arxiv":
            ns = {"a": "http://www.w3.org/2005/Atom"}
            root = ET.fromstring(body)
            if root.tag != "{http://www.w3.org/2005/Atom}feed":
                raise ValueError("expected an Atom feed")
            entries = root.findall("a:entry", ns)

            def _parse_arxiv_entry(entry: ET.Element) -> dict[str, Any]:
                if not entry.findtext("a:title", "", ns).strip():
                    raise ValueError("entry title is required")
                raw_id = entry.findtext("a:id", "", ns).strip()
                identifier = raw_id.split("/abs/", 1)[-1] if "/abs/" in raw_id else raw_id.rsplit("/", 1)[-1]
                if not _ARXIV_ID_RE.fullmatch(identifier):
                    raise ValueError("invalid arXiv id")
                identifier = re.sub(r"v\d+$", "", identifier)
                title = " ".join(entry.findtext("a:title", "", ns).split())
                summary = " ".join(entry.findtext("a:summary", "", ns).split())
                published = entry.findtext("a:published", "", ns)
                metadata: dict[str, Any] = {
                    "id": "arxiv:" + identifier,
                    "retrieved_at": now,
                    "source": "arxiv",
                    "summary": summary,
                    "authors": [" ".join(a.findtext("a:name", "", ns).split()) for a in entry.findall("a:author", ns)],
                    "year": int(published[:4]) if re.match(r"^\d{4}-", published) else None,
                    "categories": sorted({c.get("term") for c in entry.findall("a:category", ns) if c.get("term")}),
                    "access_policy": {"action": "metadata", "bypass_login": False},
                }
                if not summary:
                    metadata.update(
                        degraded="Abstract unavailable; title-only concept matching",
                        next_action="Supply an abstract and concept tags, or use an arXiv metadata URL.",
                    )
                concepts = sorted(_KNOWN_CONCEPTS & tokenize(title + " " + summary))
                abs_url = "https://arxiv.org/abs/" + identifier
                validate_public_https_url(abs_url)
                return Resource(
                    title=title,
                    url=abs_url,
                    source="arxiv",
                    type="paper",
                    language="en",
                    difficulty="advanced",
                    concepts=concepts,
                    trust_score=0.85,
                    license_or_access_note="arXiv open preprint metadata and abstract/PDF link.",
                    metadata=metadata,
                ).to_dict()

            return _parse_items_resilient(entries, _parse_arxiv_entry)

        if source == "openalex":
            payload = _loads_strict_json(body)
            if not isinstance(payload, dict):
                raise ValueError("response must be an object")
            items = payload["results"] if "results" in payload else [payload]
            if not isinstance(items, list):
                raise ValueError("results must be an array")

            def _parse_openalex_item(item: Any) -> dict[str, Any]:
                if not isinstance(item, dict):
                    raise ValueError("work item must be an object")
                raw_id = item.get("id")
                if not isinstance(raw_id, str):
                    raise ValueError("work id is required")
                id_match = re.fullmatch(r"(?:https://openalex\.org/)?(W\d+)", raw_id.strip())
                if not id_match:
                    raise ValueError("invalid OpenAlex work id")
                work_id = id_match.group(1)
                title = item.get("display_name") or item.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("display_name is required")
                citations = item.get("cited_by_count", 0)
                if citations is None:
                    citations = 0
                if type(citations) is not int or citations < 0:
                    raise ValueError("cited_by_count must be a nonnegative integer")
                year = item.get("publication_year")
                if year is not None and type(year) is not int:
                    raise ValueError("publication_year must be an integer or null")
                oa = item.get("open_access") or {}
                if not isinstance(oa, dict):
                    raise ValueError("open_access must be an object")
                is_oa = bool(oa.get("is_oa", False))
                oa_url = oa.get("oa_url") if _is_safe_https_url(oa.get("oa_url")) else None
                raw_doi = item.get("doi")
                doi = _extract_doi(raw_doi, strict=True) if isinstance(raw_doi, str) else None
                canonical_url = oa_url or (_canonical_doi_url(doi) if doi else f"https://openalex.org/{work_id}")
                validate_public_https_url(canonical_url)

                raw_concepts = item.get("concepts") or []
                if not isinstance(raw_concepts, list):
                    raise ValueError("concepts must be an array")
                raw_topics = item.get("topics") or []
                if not isinstance(raw_topics, list):
                    raise ValueError("topics must be an array")

                extracted_names: list[str] = []
                for entry_obj in (*raw_concepts, *raw_topics):
                    if isinstance(entry_obj, dict) and isinstance(entry_obj.get("display_name"), str):
                        cleaned_name = entry_obj["display_name"].strip().lower()
                        if cleaned_name:
                            extracted_names.append(cleaned_name)
                    elif isinstance(entry_obj, str) and entry_obj.strip():
                        extracted_names.append(entry_obj.strip().lower())
                unique_names = list(dict.fromkeys(extracted_names))
                concepts = sorted(
                    (_KNOWN_CONCEPTS & tokenize(title + " " + " ".join(unique_names))) | set(unique_names[:4])
                )
                return Resource(
                    title=" ".join(title.split()),
                    url=canonical_url,
                    source="openalex",
                    type="paper",
                    language="en",
                    difficulty="advanced",
                    concepts=concepts,
                    trust_score=0.82,
                    license_or_access_note="OpenAlex scholarly metadata; follow legal open-access links only.",
                    metadata={
                        "id": f"openalex:{work_id}",
                        "retrieved_at": now,
                        "source": "openalex",
                        "citations": citations,
                        "year": year,
                        "doi": doi,
                        "is_oa": is_oa,
                        "access_policy": {"action": "metadata", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(items, _parse_openalex_item)

        if source == "semantic-scholar":
            payload = _loads_strict_json(body)
            if not isinstance(payload, dict):
                raise ValueError("response must be an object")
            items = payload["data"] if "data" in payload else [payload]
            if not isinstance(items, list):
                raise ValueError("data must be an array")

            def _parse_s2_item(item: Any) -> dict[str, Any]:
                if not isinstance(item, dict):
                    raise ValueError("paper item must be an object")
                paper_id = item.get("paperId")
                if not isinstance(paper_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", paper_id):
                    raise ValueError("invalid Semantic Scholar paperId")
                title = item.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("paper title is required")
                citations = item.get("citationCount", 0)
                if citations is None:
                    citations = 0
                if type(citations) is not int or citations < 0:
                    raise ValueError("citationCount must be a nonnegative integer")
                year = item.get("year")
                if year is not None and type(year) is not int:
                    raise ValueError("year must be an integer or null")
                abstract = item.get("abstract")
                if abstract is not None and not isinstance(abstract, str):
                    raise ValueError("abstract must be text or null")
                authors_raw = item.get("authors") or []
                if not isinstance(authors_raw, list):
                    raise ValueError("authors must be an array")
                authors = [
                    " ".join(a["name"].split())
                    for a in authors_raw
                    if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip()
                ]
                oa_pdf_obj = item.get("openAccessPdf")
                if oa_pdf_obj is not None and not isinstance(oa_pdf_obj, dict):
                    raise ValueError("openAccessPdf must be an object or null")
                oa_pdf = (
                    oa_pdf_obj.get("url")
                    if isinstance(oa_pdf_obj, dict) and _is_safe_https_url(oa_pdf_obj.get("url"))
                    else None
                )
                summary = " ".join((abstract or "").split())
                concepts = sorted(_KNOWN_CONCEPTS & tokenize(title + " " + summary))
                paper_url = f"https://www.semanticscholar.org/paper/{paper_id}"
                validate_public_https_url(paper_url)
                return Resource(
                    title=" ".join(title.split()),
                    url=paper_url,
                    source="semantic-scholar",
                    type="paper",
                    language="en",
                    difficulty="advanced",
                    concepts=concepts,
                    trust_score=0.82,
                    license_or_access_note="Semantic Scholar public paper metadata; follow legal open-access links only.",
                    metadata={
                        "id": f"semantic-scholar:{paper_id}",
                        "retrieved_at": now,
                        "source": "semantic-scholar",
                        "summary": summary,
                        "authors": authors,
                        "citations": citations,
                        "year": year,
                        "is_oa": bool(item.get("isOpenAccess", False)),
                        "oa_pdf_url": oa_pdf,
                        "access_policy": {"action": "metadata", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(items, _parse_s2_item)

        if source == "hugging-face" or source.startswith("hugging-face:"):
            hf_kind = source.split(":", 1)[1] if ":" in source else "models"
            payload = _loads_strict_json(body)
            if hf_kind == "papers":
                items = [payload] if isinstance(payload, dict) else payload
                if not isinstance(items, list):
                    raise ValueError("paper response must be an array or object")

                def _parse_hf_paper(entry: Any) -> dict[str, Any]:
                    if not isinstance(entry, dict):
                        raise ValueError("paper entry must be an object")
                    paper = entry.get("paper") if isinstance(entry.get("paper"), dict) else entry
                    paper_id = paper.get("id")
                    if not isinstance(paper_id, str) or not _ARXIV_ID_RE.fullmatch(paper_id):
                        raise ValueError("invalid Hugging Face paper id")
                    paper_id = re.sub(r"v\d+$", "", paper_id)
                    title = paper.get("title") or entry.get("title")
                    if not isinstance(title, str) or not title.strip():
                        raise ValueError("paper title is required")
                    summary = paper.get("summary") or entry.get("summary") or ""
                    if not isinstance(summary, str):
                        raise ValueError("summary must be text")
                    upvotes = paper.get("upvotes", entry.get("upvotes", 0))
                    if upvotes is None:
                        upvotes = 0
                    if type(upvotes) is not int or upvotes < 0:
                        raise ValueError("upvotes must be a nonnegative integer")
                    concepts = sorted(_KNOWN_CONCEPTS & tokenize(title + " " + summary))
                    paper_url = f"https://huggingface.co/papers/{paper_id}"
                    validate_public_https_url(paper_url)
                    return Resource(
                        title=" ".join(title.split()),
                        url=paper_url,
                        source="hugging-face",
                        type="paper",
                        language="en",
                        difficulty="advanced",
                        concepts=concepts,
                        trust_score=0.82,
                        license_or_access_note="Hugging Face Papers public metadata; link and summarize only.",
                        metadata={
                            "id": f"hugging-face:papers:{paper_id}",
                            "retrieved_at": now,
                            "source": "hugging-face",
                            "hf_kind": "papers",
                            "summary": " ".join(summary.split()),
                            "upvotes": upvotes,
                            "access_policy": {"action": "metadata", "bypass_login": False},
                        },
                    ).to_dict()

                return _parse_items_resilient(items, _parse_hf_paper)

            items = [payload] if isinstance(payload, dict) else payload
            if not isinstance(items, list):
                raise ValueError("response must be an array or object")
            prefix = "" if hf_kind == "models" else f"{hf_kind}/"

            def _parse_hf_hub_item(item: Any) -> dict[str, Any]:
                if not isinstance(item, dict):
                    raise ValueError("hub item must be an object")
                item_id = item.get("id") or item.get("modelId")
                if not isinstance(item_id, str) or not _HF_ITEM_ID_RE.fullmatch(item_id):
                    raise ValueError("invalid Hugging Face item id")
                if "/" not in item_id and hf_kind == "models" and item_id.lower() in _HF_RESERVED_PREFIXES:
                    raise ValueError("reserved Hugging Face hub prefix")
                downloads = item.get("downloads", 0)
                if downloads is None:
                    downloads = 0
                if type(downloads) is not int:
                    raise ValueError("downloads must be an integer")
                if downloads < 0:
                    downloads = 0
                likes = item.get("likes", 0)
                if likes is None:
                    likes = 0
                if type(likes) is not int:
                    raise ValueError("likes must be an integer")
                if likes < 0:
                    likes = 0
                tags = item.get("tags") or []
                if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                    raise ValueError("tags must be an array of strings")
                concepts = sorted(_KNOWN_CONCEPTS & tokenize(item_id + " " + " ".join(tags)))
                hub_url = f"https://huggingface.co/{prefix}{item_id}"
                validate_public_https_url(hub_url)
                return Resource(
                    title=item_id,
                    url=hub_url,
                    source="hugging-face",
                    type="practice",
                    language="en",
                    difficulty="intermediate",
                    concepts=concepts,
                    trust_score=0.72,
                    license_or_access_note="Hugging Face Hub public metadata; check model/dataset card license before reuse.",
                    metadata={
                        "id": f"hugging-face:{hf_kind}:{item_id}",
                        "retrieved_at": now,
                        "source": "hugging-face",
                        "hf_kind": hf_kind,
                        "downloads": downloads,
                        "likes": likes,
                        "tags": tags[:10],
                        "access_policy": {"action": "metadata", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(items, _parse_hf_hub_item)

        if source == "papers-with-code":
            payload = _loads_strict_json(body)
            items = [payload] if isinstance(payload, dict) else payload
            if not isinstance(items, list):
                raise ValueError("response must be an array or object")

            def _parse_pwc_entry(entry: Any) -> dict[str, Any]:
                if not isinstance(entry, dict):
                    raise ValueError("paper entry must be an object")
                paper = entry.get("paper") if isinstance(entry.get("paper"), dict) else entry
                paper_id = paper.get("id")
                if not isinstance(paper_id, str) or not _ARXIV_ID_RE.fullmatch(paper_id):
                    raise ValueError("invalid paper id")
                paper_id = re.sub(r"v\d+$", "", paper_id)
                title = paper.get("title") or entry.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("paper title is required")
                summary = paper.get("summary") or entry.get("summary") or ""
                if not isinstance(summary, str):
                    raise ValueError("summary must be text")
                upvotes = paper.get("upvotes", 0)
                if upvotes is None:
                    upvotes = 0
                if type(upvotes) is not int or upvotes < 0:
                    raise ValueError("upvotes must be a nonnegative integer")
                raw_repo = paper.get("githubRepo") or entry.get("githubRepo")
                github_repo = (
                    raw_repo
                    if _is_safe_https_url(raw_repo) and normalized_public_host(raw_repo) == "github.com"
                    else None
                )
                github_stars = paper.get("githubStars", entry.get("githubStars", 0))
                if github_stars is None:
                    github_stars = 0
                if type(github_stars) is not int or github_stars < 0:
                    raise ValueError("githubStars must be a nonnegative integer")
                concepts = sorted(_KNOWN_CONCEPTS & tokenize(title + " " + summary))
                paper_url = f"https://huggingface.co/papers/{paper_id}"
                validate_public_https_url(paper_url)
                return Resource(
                    title=" ".join(title.split()),
                    url=paper_url,
                    source="papers-with-code",
                    type="paper",
                    language="en",
                    difficulty="advanced",
                    concepts=concepts,
                    trust_score=0.84,
                    license_or_access_note="Papers with Code index via Hugging Face Papers public metadata; check repository license before code reuse.",
                    metadata={
                        "id": f"papers-with-code:{paper_id}",
                        "retrieved_at": now,
                        "source": "papers-with-code",
                        "summary": " ".join(summary.split()),
                        "github_repo": github_repo,
                        "github_stars": github_stars,
                        "upvotes": upvotes,
                        "upstream": "huggingface-papers",
                        "access_policy": {"action": "metadata", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(items, _parse_pwc_entry)

        if source == "mit-ocw":
            payload = _loads_strict_json(body)
            if not isinstance(payload, dict):
                raise ValueError("response must be an object")
            items = payload.get("results")
            if not isinstance(items, list):
                raise ValueError("results must be an array")

            def _parse_mit_ocw_item(item: Any) -> dict[str, Any]:
                if not isinstance(item, dict):
                    raise ValueError("course item must be an object")
                course_id = item.get("id")
                if type(course_id) is not int or course_id <= 0:
                    raise ValueError("course id must be a positive integer")
                title = item.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("course title is required")
                course_url = item.get("url")
                allowed_mit_hosts = {"ocw.mit.edu", "www.ocw.mit.edu", "openlearninglibrary.mit.edu"}
                if not _is_safe_https_url(course_url) or normalized_public_host(course_url) not in allowed_mit_hosts:
                    raise ValueError("course url must be an https://ocw.mit.edu/ or https://openlearninglibrary.mit.edu/ URL")
                if normalized_public_host(course_url) == "www.ocw.mit.edu":
                    mit_split = urlsplit(course_url)
                    course_url = urlunsplit(("https", "ocw.mit.edu", mit_split.path, mit_split.query, mit_split.fragment))
                readable_id = item.get("readable_id") or ""
                if not isinstance(readable_id, str):
                    raise ValueError("readable_id must be text")
                description = item.get("description") or ""
                if not isinstance(description, str):
                    raise ValueError("description must be text or null")
                topics_raw = item.get("topics") or []
                if not isinstance(topics_raw, list):
                    raise ValueError("topics must be an array")
                topic_names = [
                    (t.get("name") if isinstance(t, dict) else t).strip()
                    for t in topics_raw
                    if (isinstance(t, dict) and isinstance(t.get("name"), str)) or isinstance(t, str)
                ]
                concepts = sorted(_KNOWN_CONCEPTS & tokenize(title + " " + description + " " + " ".join(topic_names)))
                return Resource(
                    title=" ".join(title.split()),
                    url=course_url,
                    source="mit-ocw",
                    type="course",
                    language="en",
                    difficulty="intermediate",
                    concepts=concepts,
                    trust_score=0.92,
                    license_or_access_note="MIT OpenCourseWare official course page; link only, do not mirror content.",
                    metadata={
                        "id": f"mit-ocw:{course_id}",
                        "retrieved_at": now,
                        "source": "mit-ocw",
                        "readable_id": readable_id,
                        "description": description[:400],
                        "has_curriculum": True,
                        "access_policy": {"action": "link", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(items, _parse_mit_ocw_item)

        if source == "unpaywall":
            payload = _loads_strict_json(body)
            if not isinstance(payload, dict):
                raise ValueError("response must be an object")
            raw_doi = payload.get("doi")
            doi = _extract_doi(raw_doi, strict=True) if isinstance(raw_doi, str) else None
            if not doi:
                raise ValueError("valid doi is required")
            title = payload.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("paper title is required")
            is_oa = payload.get("is_oa")
            if not isinstance(is_oa, bool):
                raise ValueError("is_oa must be a boolean")
            year = payload.get("year")
            if year is not None and type(year) is not int:
                raise ValueError("year must be an integer or null")
            best_oa = payload.get("best_oa_location")
            if best_oa is not None and not isinstance(best_oa, dict):
                raise ValueError("best_oa_location must be an object or null")
            oa_url = None
            oa_license = None
            if isinstance(best_oa, dict):
                for candidate_key in ("url_for_landing_page", "url", "url_for_pdf"):
                    candidate = best_oa.get(candidate_key)
                    if _is_safe_https_url(candidate):
                        oa_url = candidate
                        break
                if isinstance(best_oa.get("license"), str):
                    oa_license = best_oa["license"]
            authors_raw = payload.get("z_authors") or []
            if not isinstance(authors_raw, list):
                raise ValueError("z_authors must be an array")
            authors = [
                " ".join(f"{a.get('given', '')} {a.get('family', '')}".split())
                for a in authors_raw
                if isinstance(a, dict) and (a.get("given") or a.get("family"))
            ]
            concepts = sorted(_KNOWN_CONCEPTS & tokenize(title))
            canonical_url = oa_url or _canonical_doi_url(doi)
            validate_public_https_url(canonical_url)
            return [
                Resource(
                    title=" ".join(title.split()),
                    url=canonical_url,
                    source="unpaywall",
                    type="paper",
                    language="en",
                    difficulty="advanced",
                    concepts=concepts,
                    trust_score=0.86,
                    license_or_access_note="Unpaywall legal open-access metadata; use authorized OA locations only.",
                    metadata={
                        "id": f"unpaywall:{doi.lower()}",
                        "retrieved_at": now,
                        "source": "unpaywall",
                        "doi": doi,
                        "year": year,
                        "authors": authors,
                        "is_oa": is_oa,
                        "oa_url": oa_url,
                        "oa_license": oa_license,
                        "access_policy": {"action": "metadata", "bypass_login": False},
                    },
                ).to_dict()
            ]

        if source in {"youtube", "youtube:playlist"}:
            is_playlist = source == "youtube:playlist"
            payload = _loads_strict_json(body)
            if not isinstance(payload, dict):
                raise ValueError("response must be an object")
            items = payload.get("items")
            if not isinstance(items, list):
                raise ValueError("items must be an array")

            def _parse_youtube_item(item: Any) -> dict[str, Any]:
                if not isinstance(item, dict):
                    raise ValueError("video item must be an object")
                raw_id = item.get("id")
                snippet = item.get("snippet")
                if not isinstance(snippet, dict):
                    raise ValueError("snippet must be an object")
                title = snippet.get("title")
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("video title is required")
                channel = snippet.get("channelTitle") or ""
                if not isinstance(channel, str):
                    raise ValueError("channelTitle must be text")
                description = snippet.get("description") or ""
                if not isinstance(description, str):
                    raise ValueError("description must be text")
                concepts = sorted(_KNOWN_CONCEPTS & tokenize(title + " " + description))

                if is_playlist or (isinstance(raw_id, dict) and "playlistId" in raw_id):
                    playlist_id = raw_id.get("playlistId") if isinstance(raw_id, dict) else raw_id
                    if not isinstance(playlist_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", playlist_id):
                        raise ValueError("invalid YouTube playlistId")
                    playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}"
                    validate_public_https_url(playlist_url)
                    return Resource(
                        title=" ".join(title.split()),
                        url=playlist_url,
                        source="youtube",
                        type="video",
                        language="zh-CN" if _has_cjk(title) else "en",
                        difficulty="intermediate",
                        concepts=concepts,
                        trust_score=0.74,
                        license_or_access_note="YouTube official playlist link; watch on platform, do not download videos.",
                        metadata={
                            "id": f"youtube:playlist:{playlist_id}",
                            "retrieved_at": now,
                            "source": "youtube",
                            "channel": channel,
                            "description": description[:300],
                            "access_policy": {"action": "link", "bypass_login": False},
                        },
                    ).to_dict()

                video_id = raw_id.get("videoId") if isinstance(raw_id, dict) else raw_id
                if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    raise ValueError("invalid YouTube videoId")
                video_url = f"https://www.youtube.com/watch?v={video_id}"
                validate_public_https_url(video_url)
                return Resource(
                    title=" ".join(title.split()),
                    url=video_url,
                    source="youtube",
                    type="video",
                    language="zh-CN" if _has_cjk(title) else "en",
                    difficulty="intermediate",
                    concepts=concepts,
                    trust_score=0.74,
                    license_or_access_note="YouTube official video link; watch on platform, do not download videos.",
                    metadata={
                        "id": f"youtube:{video_id}",
                        "retrieved_at": now,
                        "source": "youtube",
                        "channel": channel,
                        "description": description[:300],
                        "access_policy": {"action": "link", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(items, _parse_youtube_item)

        if source == "kaggle":
            payload = _loads_strict_json(body)
            if not isinstance(payload, list):
                raise ValueError("datasets response must be an array")

            def _parse_kaggle_item(item: Any) -> dict[str, Any]:
                if not isinstance(item, dict):
                    raise ValueError("dataset item must be an object")
                ref = item.get("ref")
                if not isinstance(ref, str) or not _KAGGLE_REF_RE.fullmatch(ref):
                    raise ValueError("invalid Kaggle dataset ref")
                title = item.get("title") or item.get("titleNullable") or ref
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("dataset title is required")
                votes = item.get("totalVotes", item.get("voteCount", 0))
                if votes is None:
                    votes = 0
                if type(votes) is not int or votes < 0:
                    raise ValueError("totalVotes must be a nonnegative integer")
                usability = item.get("usabilityRating", 0.0)
                if usability is None:
                    usability = 0.0
                if isinstance(usability, bool) or not isinstance(usability, (int, float)) or not math.isfinite(usability):
                    raise ValueError("usabilityRating must be numeric")
                concepts = sorted(_KNOWN_CONCEPTS & tokenize(title + " " + ref))
                dataset_url = f"https://www.kaggle.com/datasets/{ref}"
                validate_public_https_url(dataset_url)
                return Resource(
                    title=" ".join(title.split()),
                    url=dataset_url,
                    source="kaggle",
                    type="practice",
                    language="en",
                    difficulty="intermediate",
                    concepts=concepts,
                    trust_score=0.73,
                    license_or_access_note="Kaggle official dataset/practice link; respect dataset license and competition rules.",
                    metadata={
                        "id": f"kaggle:{ref}",
                        "ref": ref,
                        "retrieved_at": now,
                        "source": "kaggle",
                        "votes": votes,
                        "usability_rating": float(usability),
                        "access_policy": {"action": "link", "bypass_login": False},
                    },
                ).to_dict()

            return _parse_items_resilient(payload, _parse_kaggle_item)

        raise ValueError(f"unsupported metadata parser source: {source}")

    def search(self, query, sources=None, filters=None, offline=False):
        if filters is not None and not isinstance(filters, Mapping):
            raise ValueError("filters must be a mapping")
        filters = dict(filters or {})
        active_secrets = _collect_active_secrets(filters, include_usernames=False)
        error_secrets = _collect_active_secrets(filters, include_usernames=True)

        source_policy = str(filters.get("source_policy") or filters.get("sourcePolicy") or "open").strip()
        if source_policy not in VALID_SOURCE_POLICIES:
            raise ValueError(
                f"Unsupported source policy: {source_policy}. Expected one of: {', '.join(sorted(VALID_SOURCE_POLICIES))}."
            )

        selected = [
            normalize_source_id(src) if isinstance(src, str) else src
            for src in dict.fromkeys(sources or ["arxiv", "github"])
        ]
        selected = list(dict.fromkeys(selected))
        reasons: list[str] = []
        modes: list[str] = []
        skipped_sources: list[str] = []
        notes: list[str] = []
        resources: list[dict[str, Any]] = []
        registry = SourceRegistry.default()

        if offline:
            raw_goal = query if isinstance(query, str) else ""
            resources = [r.to_dict() for r in offline_resources_for_goal(raw_goal)]
            if sources:
                allowed: set[str] = set()
                for src in selected:
                    registered = registry.sources.get(src)
                    if registered and registered.restricted and source_policy == "open":
                        reasons.append(f'{src}: restricted source requires source_policy="all"')
                        continue
                    allowed.add(src)
                    if registered:
                        if registered.category in {"course", "course-cn"}:
                            allowed.update({"course", "course-cn"})
                        elif registered.category in {"video", "video-cn"}:
                            allowed.add(registered.category)
                    if src in {"course", "course-cn", "video", "video-cn"}:
                        for reg_src in registry.sources.values():
                            if reg_src.restricted and source_policy == "open":
                                continue
                            if reg_src.category == src:
                                allowed.add(reg_src.id)
                resources = [
                    r
                    for r in resources
                    if r["source"] in allowed
                    or (
                        "course-cn" in selected
                        and r["source"] == "course"
                        and str(r.get("language", "")).startswith("zh")
                    )
                ]
            modes.append("offline")
            reasons.append("Explicit offline catalog; curated suggestions, not live query matches")
        else:
            if not isinstance(query, str) or not query.strip():
                return {
                    "resources": [],
                    "mode": "degraded",
                    "degraded": ["query must be a non-empty string"],
                    "source_modes": [],
                    "skipped_sources": [],
                    "notes": [],
                }

            raw_pages, pages_ok = _parse_filter_int(filters.get("pages"), 1)
            raw_size, size_ok = _parse_filter_int(filters.get("page_size"), 10)
            raw_start_page, start_ok = _parse_filter_int(filters.get("page"), 1)
            if not pages_ok:
                reasons.append(
                    f"filters.pages: invalid positive integer {scrub_secrets(repr(filters.get('pages')), error_secrets)}"
                )
            if not size_ok:
                reasons.append(
                    f"filters.page_size: invalid positive integer {scrub_secrets(repr(filters.get('page_size')), error_secrets)}"
                )
            if not start_ok:
                reasons.append(
                    f"filters.page: invalid positive integer {scrub_secrets(repr(filters.get('page')), error_secrets)}"
                )
            if not (pages_ok and size_ok and start_ok):
                return {
                    "resources": [],
                    "mode": "degraded",
                    "degraded": reasons,
                    "source_modes": [],
                    "skipped_sources": [],
                    "notes": [],
                }

            pages = max(1, min(10, raw_pages))
            size = max(1, min(100, raw_size))
            start_page = max(0, raw_start_page - 1)
            raw_trimmed_query = query.strip()
            extracted_doi = _extract_doi(raw_trimmed_query)
            cleaned_query = (
                strip_sensitive_query_text(raw_trimmed_query)
                if "://" in raw_trimmed_query
                else raw_trimmed_query
            )
            english_query = _english_api_query(cleaned_query)

            for source in selected:
                registered = registry.sources.get(source)
                if registered and registered.restricted and source_policy == "open":
                    reasons.append(f'{source}: restricted source requires source_policy="all"')
                    continue

                mode_kind = ADAPTER_MODES.get(source)
                if mode_kind is None:
                    reasons.append(f"{source}: adapter unavailable")
                    continue

                if mode_kind == "catalog-link":
                    found = search_platform_catalog(source, cleaned_query, limit=pages * size)
                    resources.extend(found)
                    modes.append("catalog")
                    continue

                if source == "unpaywall":
                    doi = extracted_doi
                    if not doi and len(selected) > 1:
                        skipped_sources.append("unpaywall")
                        notes.append("unpaywall: skipped non-DOI query during multi-source search")
                        continue
                    email = str(filters.get("unpaywall_email") or os.environ.get("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL") or "").strip()
                    if not doi or not email:
                        reasons.append("unpaywall: requires a DOI query (10.xxxx/...) and FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL")
                        continue
                    cache_url = "https://api.unpaywall.org/v2/" + "/".join(quote(seg, safe="") for seg in doi.split("/"))
                    live_url = cache_url + "?" + urlencode({"email": email})
                    unpaywall_secrets = (email, *error_secrets)
                    try:
                        found, fetch_mode = self._fetch(
                            live_url,
                            "unpaywall",
                            cache_url=cache_url,
                            redact_values=unpaywall_secrets,
                        )
                        resources.extend(found)
                        modes.append(fetch_mode)
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                        reasons.append(
                            f"unpaywall: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), unpaywall_secrets)}"
                        )
                    continue

                if source == "youtube":
                    api_key = str(filters.get("youtube_api_key") or os.environ.get("YOUTUBE_API_KEY") or "").strip()
                    if not api_key:
                        found = search_platform_catalog("youtube", cleaned_query, limit=pages * size)
                        resources.extend(found)
                        modes.append("catalog")
                        notes.append("youtube: YOUTUBE_API_KEY not set; using curated catalog")
                        continue
                    base_params = {"part": "snippet", "type": "video", "maxResults": min(50, pages * size), "q": cleaned_query}
                    cache_url = "https://www.googleapis.com/youtube/v3/search?" + urlencode(base_params)
                    live_url = "https://www.googleapis.com/youtube/v3/search?" + urlencode({**base_params, "key": api_key})
                    yt_secrets = (api_key, *error_secrets)
                    try:
                        found, fetch_mode = self._fetch(
                            live_url,
                            "youtube",
                            cache_url=cache_url,
                            redact_values=yt_secrets,
                        )
                        resources.extend(found[: pages * size])
                        modes.append(fetch_mode)
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                        reasons.append(
                            f"youtube: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), yt_secrets)}"
                        )
                    continue

                if source == "kaggle":
                    username = str(filters.get("kaggle_username") or os.environ.get("KAGGLE_USERNAME") or "").strip()
                    key = str(filters.get("kaggle_key") or os.environ.get("KAGGLE_KEY") or "").strip()
                    if not username or not key:
                        found = search_platform_catalog("kaggle", cleaned_query, limit=pages * size)
                        resources.extend(found)
                        modes.append("catalog")
                        notes.append("kaggle: KAGGLE_USERNAME and KAGGLE_KEY not set; using curated catalog")
                        continue
                    pair = f"{username}:{key}"
                    token = base64.b64encode(pair.encode("utf-8")).decode("ascii")
                    headers = {"Authorization": f"Basic {token}"}
                    kaggle_scope = hashlib.sha256(pair.encode("utf-8")).hexdigest()[:16]
                    kaggle_secrets = (pair, key, token, *active_secrets)
                    kaggle_error_secrets = (pair, key, token, username, *error_secrets)
                    kaggle_collected: list[dict[str, Any]] = []
                    target_total = pages * size
                    for page in range(pages):
                        url = "https://www.kaggle.com/api/v1/datasets/list?" + urlencode(
                            {"search": english_query, "page": start_page + page + 1, "pageSize": size}
                        )
                        try:
                            found, fetch_mode = self._fetch(
                                url,
                                "kaggle",
                                cache_url=url,
                                extra_headers=headers,
                                redact_values=kaggle_secrets,
                                error_redact_values=kaggle_error_secrets,
                                auth_scope=kaggle_scope,
                            )
                            kaggle_collected.extend(found)
                            modes.append(fetch_mode)
                            if len(kaggle_collected) >= target_total or len(found) < min(size, 20):
                                break
                        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                            reasons.append(
                                f"kaggle: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), kaggle_error_secrets)}"
                            )
                            break
                    resources.extend(kaggle_collected[:target_total])
                    continue

                if source == "hugging-face":
                    hf_kind = str(filters.get("hf_kind", "models"))
                    if hf_kind not in {"models", "datasets", "spaces", "papers"}:
                        reasons.append(
                            f"hugging-face: unsupported hf_kind {scrub_secrets(repr(hf_kind), error_secrets)}; expected models, datasets, spaces, or papers"
                        )
                        continue
                    slice_start = start_page * size
                    slice_end = slice_start + pages * size
                    if hf_kind == "papers":
                        url = "https://huggingface.co/api/papers/search?" + urlencode({"q": english_query})
                    else:
                        url = f"https://huggingface.co/api/{hf_kind}?" + urlencode(
                            {"search": english_query, "limit": min(100, slice_end)}
                        )
                    try:
                        found, fetch_mode = self._fetch(
                            url, f"hugging-face:{hf_kind}", redact_values=error_secrets
                        )
                        resources.extend(found[slice_start:slice_end])
                        modes.append(fetch_mode)
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                        reasons.append(
                            f"hugging-face: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), error_secrets)}"
                        )
                    continue

                if source == "papers-with-code":
                    slice_start = start_page * size
                    slice_end = slice_start + pages * size
                    url = "https://huggingface.co/api/papers/search?" + urlencode({"q": english_query})
                    try:
                        found, fetch_mode = self._fetch(url, "papers-with-code", redact_values=error_secrets)
                        resources.extend(found[slice_start:slice_end])
                        modes.append(fetch_mode)
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                        reasons.append(
                            f"papers-with-code: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), error_secrets)}"
                        )
                    continue

                if source == "semantic-scholar":
                    s2_key = str(filters.get("s2_api_key") or os.environ.get("S2_API_KEY") or "").strip()
                    s2_headers = {"x-api-key": s2_key} if s2_key else None
                    s2_secrets = (s2_key, *error_secrets) if s2_key else error_secrets
                    bulk_cache: tuple[list[dict[str, Any]], str] | None = None
                    for page in range(pages):
                        offset = (start_page + page) * size
                        if bulk_cache is not None:
                            bulk_items, bulk_mode = bulk_cache
                            page_slice = bulk_items[offset : offset + size]
                            resources.extend(page_slice)
                            modes.append(bulk_mode)
                            if len(page_slice) < size:
                                break
                            continue
                        url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urlencode(
                            {"query": english_query, "limit": size, "offset": offset, "fields": _S2_FIELDS}
                        )
                        try:
                            found, fetch_mode = self._fetch(
                                url,
                                "semantic-scholar",
                                extra_headers=s2_headers,
                                redact_values=s2_secrets,
                            )
                            resources.extend(found)
                            modes.append(fetch_mode)
                            if len(found) < size:
                                break
                        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                            if not s2_key and "HTTP 429" in safe_exc_text(exc):
                                bulk_url = "https://api.semanticscholar.org/graph/v1/paper/search/bulk?" + urlencode(
                                    {"query": english_query, "sort": "citationCount:desc", "fields": _S2_BULK_FIELDS}
                                )
                                try:
                                    bulk_items, bulk_mode = self._fetch(
                                        bulk_url, "semantic-scholar", redact_values=s2_secrets
                                    )
                                    bulk_cache = (bulk_items, bulk_mode)
                                    page_slice = bulk_items[offset : offset + size]
                                    resources.extend(page_slice)
                                    modes.append(bulk_mode)
                                    if len(page_slice) < size:
                                        break
                                    continue
                                except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as bulk_exc:
                                    reasons.append(
                                        f"semantic-scholar: {type(bulk_exc).__name__}: {scrub_secrets(safe_exc_text(bulk_exc), s2_secrets)}"
                                    )
                                    break
                            reasons.append(
                                f"semantic-scholar: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), s2_secrets)}"
                            )
                            break
                    continue

                if source == "arxiv":
                    arxiv_query = _sanitize_arxiv_query(english_query)
                    if not arxiv_query:
                        reasons.append("arxiv: query contains no searchable terms after boolean operator sanitization")
                        continue
                    for page in range(pages):
                        offset = (start_page + page) * size
                        url = "https://export.arxiv.org/api/query?" + urlencode(
                            {
                                "search_query": "all:" + arxiv_query,
                                "max_results": size,
                                "start": offset,
                                "sortBy": "relevance",
                                "sortOrder": "descending",
                            }
                        )
                        try:
                            found, fetch_mode = self._fetch(url, "arxiv", redact_values=error_secrets)
                            resources.extend(found)
                            modes.append(fetch_mode)
                            if len(found) < size:
                                break
                        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                            reasons.append(
                                f"arxiv: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), error_secrets)}"
                            )
                            break
                    continue

                if source == "github":
                    gh_query = _sanitize_github_query(english_query)
                    if not gh_query:
                        reasons.append("github: query contains no searchable terms after boolean operator sanitization")
                        continue
                    for page in range(pages):
                        page_num = start_page + page + 1
                        url = "https://api.github.com/search/repositories?" + urlencode(
                            {"q": gh_query, "per_page": size, "page": page_num}
                        )
                        try:
                            found, fetch_mode = self._fetch(url, "github", redact_values=error_secrets)
                            resources.extend(found)
                            modes.append(fetch_mode)
                            if len(found) < size:
                                break
                        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                            reasons.append(
                                f"github: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), error_secrets)}"
                            )
                            break
                    continue

                # Paginated credential-free public APIs: openalex, mit-ocw
                for page in range(pages):
                    page_num = start_page + page + 1
                    offset = (start_page + page) * size
                    if source == "openalex":
                        url = "https://api.openalex.org/works?" + urlencode(
                            {"search": english_query, "per-page": size, "page": page_num, "select": _OPENALEX_SELECT}
                        )
                    elif source == "mit-ocw":
                        url = "https://api.learn.mit.edu/api/v1/learning_resources_search/?" + urlencode(
                            {
                                "offered_by": "ocw",
                                "resource_type": "course",
                                "q": english_query,
                                "limit": size,
                                "offset": offset,
                            }
                        )
                    else:  # pragma: no cover - guarded by ADAPTER_MODES
                        reasons.append(f"{source}: adapter unavailable")
                        break
                    try:
                        found, fetch_mode = self._fetch(url, source, redact_values=error_secrets)
                        resources.extend(found)
                        modes.append(fetch_mode)
                        if len(found) < size:
                            break
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
                        reasons.append(
                            f"{source}: {type(exc).__name__}: {scrub_secrets(safe_exc_text(exc), error_secrets)}"
                        )
                        break

        unique: dict[str, dict[str, Any]] = {}
        for resource in resources:
            unique.setdefault(resource["metadata"].get("id", resource["url"]), resource)
        resources = list(unique.values())
        if not offline:
            resources = [
                {**resource, "metadata": {**resource.get("metadata", {}), "selection_origin": "automatic_search"}}
                for resource in resources
            ]
        for field in ("type", "language", "difficulty"):
            if filters.get(field):
                resources = [r for r in resources if r[field] == filters[field]]
        mode = (
            "offline"
            if offline
            else "degraded"
            if (reasons or not modes)
            else modes[0]
            if len(set(modes)) == 1
            else "mixed"
        )
        return {
            "resources": resources,
            "mode": mode,
            "degraded": reasons,
            "source_modes": modes,
            "skipped_sources": skipped_sources,
            "notes": notes,
        }

    def ingest(self, url: str, source_hint: str | None = None) -> dict[str, Any]:
        parsed = validate_public_https_url(url)
        host = normalized_public_host(url)
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        canonical_hint = normalize_source_id(source_hint) if isinstance(source_hint, str) and source_hint.strip() else None
        active_secrets = _collect_active_secrets(include_usernames=False)
        error_secrets = _collect_active_secrets(include_usernames=True)

        api: str | None = None
        source: str | None = None
        cache_url: str | None = None
        extra_headers: dict[str, str] | None = None
        redact_values: tuple[str, ...] = error_secrets
        error_redact_values: tuple[str, ...] | None = None
        auth_scope = "public"
        is_target_paper = False

        if host in {"github.com", "www.github.com"}:
            if len(parts) == 2:
                owner, raw_repo = parts[0], parts[1].removesuffix(".git")
                if _is_safe_slug(owner) and _is_safe_slug(raw_repo):
                    api = "https://api.github.com/repos/" + quote(owner, safe="") + "/" + quote(raw_repo, safe="")
                    source = "github"
                else:
                    raise ValueError("unsupported GitHub repository URL")
            else:
                raise ValueError("unsupported GitHub repository URL")

        elif host in {"arxiv.org", "www.arxiv.org"}:
            if len(parts) >= 2 and parts[0] in {"abs", "pdf", "html"}:
                arxiv_id = "/".join(parts[1:])
                if parts[0] == "pdf":
                    arxiv_id = arxiv_id.removesuffix(".pdf")
                elif parts[0] == "html":
                    arxiv_id = arxiv_id.removesuffix(".html")
                if not _ARXIV_ID_RE.fullmatch(arxiv_id):
                    raise ValueError("invalid arXiv identifier in URL")
                canonical_arxiv_id = re.sub(
                    r"^([A-Za-z-]+)\.[A-Za-z-]+/(\d{7}(?:v\d+)?)$",
                    r"\1/\2",
                    arxiv_id,
                )
                if "/" in canonical_arxiv_id:
                    archive_part, num_part = canonical_arxiv_id.split("/", 1)
                    canonical_arxiv_id = f"{archive_part.lower()}/{num_part}"
                api = "https://export.arxiv.org/api/query?" + urlencode({"id_list": canonical_arxiv_id})
                source = "arxiv"
                is_target_paper = True
            else:
                raise ValueError("unsupported arXiv metadata URL")

        elif host in {"openalex.org", "www.openalex.org"}:
            work_id = parts[0] if len(parts) == 1 else (parts[1] if len(parts) == 2 and parts[0] == "works" else "")
            if re.fullmatch(r"W\d+", work_id):
                api = f"https://api.openalex.org/works/{work_id}?" + urlencode({"select": _OPENALEX_SELECT})
                source = "openalex"
                is_target_paper = True
            else:
                raise ValueError("unsupported OpenAlex URL; expected https://openalex.org/W<digits>")

        elif host in {"semanticscholar.org", "www.semanticscholar.org"}:
            if len(parts) in {2, 3} and parts[0] == "paper" and re.fullmatch(r"[A-Za-z0-9_-]{4,64}", parts[-1]):
                paper_id = parts[-1]
                s2_key = os.environ.get("S2_API_KEY", "").strip()
                if s2_key:
                    extra_headers = {"x-api-key": s2_key}
                    redact_values = (s2_key, *error_secrets)
                api = (
                    "https://api.semanticscholar.org/graph/v1/paper/"
                    + quote(paper_id, safe="")
                    + "?"
                    + urlencode({"fields": _S2_FIELDS})
                )
                source = "semantic-scholar"
                is_target_paper = True
            else:
                raise ValueError("unsupported Semantic Scholar paper URL")

        elif host in {"huggingface.co", "www.huggingface.co"}:
            if len(parts) in {2, 3} and parts[0] == "datasets" and all(_is_safe_slug(p) for p in parts[1:]):
                api = "https://huggingface.co/api/datasets/" + "/".join(quote(p, safe="") for p in parts[1:])
                source = "hugging-face:datasets"
            elif len(parts) == 3 and parts[0] == "spaces" and all(_is_safe_slug(p) for p in parts[1:]):
                api = "https://huggingface.co/api/spaces/" + "/".join(quote(p, safe="") for p in parts[1:])
                source = "hugging-face:spaces"
            elif len(parts) >= 2 and parts[0] == "papers" and _ARXIV_ID_RE.fullmatch("/".join(parts[1:])):
                paper_id = re.sub(r"v\d+$", "", "/".join(parts[1:]))
                api = "https://huggingface.co/api/papers/" + "/".join(quote(seg, safe="") for seg in paper_id.split("/"))
                source = "papers-with-code" if canonical_hint == "papers-with-code" else "hugging-face:papers"
                is_target_paper = True
            elif len(parts) in {1, 2} and parts[0].lower() not in _HF_RESERVED_PREFIXES and all(_is_safe_slug(p) for p in parts):
                api = "https://huggingface.co/api/models/" + "/".join(quote(p, safe="") for p in parts)
                source = "hugging-face:models"
            else:
                raise ValueError("unsupported Hugging Face Hub URL")

        elif host in {"doi.org", "dx.doi.org", "api.unpaywall.org"}:
            raw_segments = [seg for seg in parsed.path.strip("/").split("/") if seg]
            if host == "api.unpaywall.org":
                if not (len(raw_segments) >= 2 and raw_segments[0] == "v2"):
                    raise ValueError("unsupported Unpaywall URL; expected /v2/<doi>")
                raw_path = "/".join(raw_segments[1:])
            else:
                raw_path = "/".join(raw_segments)
            doi = _extract_doi(raw_path, strict=True)
            if not doi:
                raise ValueError("unsupported or invalid DOI URL")
            email = os.environ.get("FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL", "").strip()
            if not email:
                raise ValueError(
                    "Unpaywall DOI lookup requires FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL; supply metadata manually or use an arXiv metadata URL"
                )
            cache_url = "https://api.unpaywall.org/v2/" + "/".join(quote(seg, safe="") for seg in doi.split("/"))
            api = cache_url + "?" + urlencode({"email": email})
            source = "unpaywall"
            redact_values = (email, *error_secrets)
            is_target_paper = True

        elif host in {"ocw.mit.edu", "www.ocw.mit.edu", "openlearninglibrary.mit.edu"}:
            if len(parts) >= 2 and parts[0] == "courses" and _is_mit_course_slug(parts[1]) and all(_is_safe_slug(p) for p in parts[2:]):
                slug = parts[1]
                search_hint = _mit_search_hint(slug)
                mit_params: dict[str, Any] = {
                    "resource_type": "course",
                    "q": search_hint,
                    "limit": 10,
                    "offset": 0,
                }
                if host != "openlearninglibrary.mit.edu":
                    mit_params["offered_by"] = "ocw"
                search_api = "https://api.learn.mit.edu/api/v1/learning_resources_search/?" + urlencode(mit_params)
                try:
                    found, mode = self._fetch(search_api, "mit-ocw", redact_values=error_secrets)
                    req_canonical_host = (
                        "openlearninglibrary.mit.edu"
                        if host == "openlearninglibrary.mit.edu"
                        else "ocw.mit.edu"
                    )
                    is_landing_path = (not parts[2:]) or (
                        req_canonical_host == "openlearninglibrary.mit.edu" and parts[2:] == ["about"]
                    )
                    for candidate in found:
                        cand_split = urlsplit(candidate["url"])
                        cand_host = (cand_split.hostname or "").lower()
                        cand_canonical_host = (
                            "ocw.mit.edu"
                            if cand_host in {"ocw.mit.edu", "www.ocw.mit.edu"}
                            else cand_host
                        )
                        cand_parts = [p for p in cand_split.path.strip("/").split("/") if p]
                        if (
                            cand_canonical_host != req_canonical_host
                            or len(cand_parts) < 2
                            or cand_parts[0] != "courses"
                        ):
                            continue
                        slug_matches = (
                            cand_parts[1] == slug
                            if slug.lower().startswith("course-v1:")
                            else cand_parts[1].lower() == slug.lower()
                        )
                        if slug_matches:
                            out_url = candidate["url"]
                            if not is_landing_path:
                                trailing = "/" if parsed.path.endswith("/") else ""
                                out_url = f"https://{req_canonical_host}/courses/{slug}/{'/'.join(parts[2:])}{trailing}"
                            return {
                                **candidate,
                                "url": out_url,
                                "metadata": {**candidate["metadata"], "retrieval_mode": mode},
                            }
                except UnsafeUrlError:
                    raise
                except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                    pass
                return ingest_platform_url(url)
            raise ValueError("unsupported MIT OpenCourseWare URL path")

        elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
            query_params = parse_qs(parsed.query)
            video_id = (
                parts[0]
                if (host == "youtu.be" and len(parts) == 1)
                else ((query_params.get("v") or [None])[0] if parts == ["watch"] else None)
            )
            playlist_id = (query_params.get("list") or [None])[0]
            api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
            if video_id and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) and api_key:
                base_params = {"part": "snippet", "id": video_id}
                cache_url = "https://www.googleapis.com/youtube/v3/videos?" + urlencode(base_params)
                api = "https://www.googleapis.com/youtube/v3/videos?" + urlencode({**base_params, "key": api_key})
                source = "youtube"
                redact_values = (api_key, *error_secrets)
            elif host != "youtu.be" and parts == ["playlist"] and playlist_id and re.fullmatch(r"[A-Za-z0-9_-]{6,64}", playlist_id) and api_key:
                base_params = {"part": "snippet", "id": playlist_id}
                cache_url = "https://www.googleapis.com/youtube/v3/playlists?" + urlencode(base_params)
                api = "https://www.googleapis.com/youtube/v3/playlists?" + urlencode({**base_params, "key": api_key})
                source = "youtube:playlist"
                redact_values = (api_key, *error_secrets)
            else:
                return ingest_platform_url(url)

        elif host in {"kaggle.com", "www.kaggle.com"}:
            if len(parts) == 3 and parts[0] == "datasets" and all(_is_safe_slug(p) for p in parts[1:]):
                owner, slug = parts[1], parts[2]
                target_ref = f"{owner}/{slug}"
                username = os.environ.get("KAGGLE_USERNAME", "").strip()
                key = os.environ.get("KAGGLE_KEY", "").strip()
                if username and key:
                    pair = f"{username}:{key}"
                    token = base64.b64encode(pair.encode("utf-8")).decode("ascii")
                    extra_headers = {"Authorization": f"Basic {token}"}
                    auth_scope = hashlib.sha256(pair.encode("utf-8")).hexdigest()[:16]
                    redact_values = (pair, key, token, *active_secrets)
                    kaggle_error_secrets = (pair, key, token, username, *error_secrets)
                    kaggle_api = "https://www.kaggle.com/api/v1/datasets/list?" + urlencode({"search": target_ref})
                    found, mode = self._fetch(
                        kaggle_api,
                        "kaggle",
                        cache_url=kaggle_api,
                        extra_headers=extra_headers,
                        redact_values=redact_values,
                        error_redact_values=kaggle_error_secrets,
                        auth_scope=auth_scope,
                    )
                    for candidate in found:
                        cand_ref = candidate["metadata"].get("ref") or candidate["metadata"]["id"].removeprefix("kaggle:")
                        if str(cand_ref).lower() == target_ref.lower():
                            return {
                                **candidate,
                                "metadata": {**candidate["metadata"], "retrieval_mode": mode},
                            }
                return ingest_platform_url(url)
            return ingest_platform_url(url)

        else:
            return ingest_platform_url(url)

        resources, mode = self._fetch(
            api,
            source,
            cache_url=cache_url,
            extra_headers=extra_headers,
            redact_values=redact_values,
            error_redact_values=error_redact_values,
            auth_scope=auth_scope,
        )
        if not resources:
            raise ValueError("no public metadata returned")
        selected_res = {**resources[0], "metadata": {**resources[0]["metadata"], "retrieval_mode": mode}}
        if is_target_paper:
            selected_res["metadata"]["target_paper"] = True
        return selected_res
