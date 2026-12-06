from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from fields_study_flow.language import normalize_resource_language_preference
from fields_study_flow.models import Source

VALID_SOURCE_POLICIES = {"open", "all"}

SOURCE_ALIASES: dict[str, str] = {
    "pwc": "papers-with-code",
    "paperswithcode": "papers-with-code",
    "hf": "hugging-face",
    "huggingface": "hugging-face",
    "bili": "bilibili",
    "s2": "semantic-scholar",
    "semanticscholar": "semantic-scholar",
    "ocw": "mit-ocw",
    "mitocw": "mit-ocw",
    "mlcc": "google-mlcc",
    "dlai": "deep-learning-ai",
    "deeplearningai": "deep-learning-ai",
    "fastai": "fast-ai",
    "mooc": "icourse163",
}

OFFLINE_CATEGORY_SHORTHANDS: frozenset[str] = frozenset({"course", "course-cn", "video", "video-cn"})

LIVE_SOURCES: frozenset[str] = frozenset(
    {
        "github",
        "arxiv",
        "openalex",
        "semantic-scholar",
        "hugging-face",
        "papers-with-code",
        "mit-ocw",
    }
)

CONDITIONAL_API_SOURCES: frozenset[str] = frozenset(
    {
        "unpaywall",
        "youtube",
        "kaggle",
    }
)

CATALOG_LINK_SOURCES: frozenset[str] = frozenset(
    {
        "bilibili",
        "zhihu",
        "google-mlcc",
        "fast-ai",
        "deep-learning-ai",
        "coursera",
        "xuetangx",
        "icourse163",
    }
)

ADAPTER_MODES: dict[str, str] = {
    # Tier 1: Credential-free public metadata APIs (7)
    "github": "public-api",
    "arxiv": "public-api",
    "openalex": "public-api",
    "semantic-scholar": "public-api",
    "hugging-face": "public-api",
    "papers-with-code": "public-api",
    "mit-ocw": "public-api",
    # Tier 2: DOI open-access resolver API (1)
    "unpaywall": "doi-api",
    # Tier 3: Opt-in credentialed official APIs + curated/URL fallback (2)
    "youtube": "opt-in-api",
    "kaggle": "opt-in-api",
    # Tier 4: Policy-compliant curated catalogs + canonical URL ingest (8)
    "bilibili": "catalog-link",
    "zhihu": "catalog-link",
    "google-mlcc": "catalog-link",
    "fast-ai": "catalog-link",
    "deep-learning-ai": "catalog-link",
    "coursera": "catalog-link",
    "xuetangx": "catalog-link",
    "icourse163": "catalog-link",
}


def normalize_source_id(value: str) -> str:
    lowered = value.strip().lower()
    return SOURCE_ALIASES.get(lowered, lowered)


def resolve_requested_sources(
    raw_items: Iterable[str],
    *,
    source_policy: str = "open",
    allow_wildcards: bool = False,
    allow_offline_categories: bool = False,
) -> list[str]:
    if source_policy not in VALID_SOURCE_POLICIES:
        raise ValueError(
            f"Unsupported source policy: {source_policy}. Expected one of: {', '.join(sorted(VALID_SOURCE_POLICIES))}."
        )
    registry = SourceRegistry.default()
    valid_list = ", ".join(sorted(registry.sources))
    resolved: list[str] = []
    for item in raw_items:
        if not isinstance(item, str):
            raise ValueError("Source identifier must be a string.")
        raw = item.strip()
        if not raw:
            continue
        lowered = raw.lower()
        if allow_wildcards and lowered == "auto":
            continue
        if allow_wildcards and lowered == "all":
            for src in registry.discover(source_policy=source_policy):
                if src.id not in resolved:
                    resolved.append(src.id)
            continue
        if allow_wildcards and lowered == "all-sources":
            for sid, src in registry.sources.items():
                if source_policy == "open" and src.restricted:
                    continue
                if sid not in resolved:
                    resolved.append(sid)
            continue
        canonical = normalize_source_id(raw)
        if allow_offline_categories and canonical in OFFLINE_CATEGORY_SHORTHANDS:
            if canonical not in resolved:
                resolved.append(canonical)
            continue
        if canonical not in registry.sources:
            raise ValueError(f"Unknown source '{raw}'. Valid sources: {valid_list}.")
        if source_policy == "open" and registry.sources[canonical].restricted:
            raise ValueError(f"Source '{canonical}' is restricted; pass --source-policy all to enable it.")
        if canonical not in resolved:
            resolved.append(canonical)
    return resolved


def adapter_status(source_id: str) -> str:
    if source_id in LIVE_SOURCES:
        return "implemented"
    if source_id in CONDITIONAL_API_SOURCES:
        return "conditional-api"
    if source_id in CATALOG_LINK_SOURCES:
        return "catalog-link"
    return "link-only"


def adapter_mode(source_id: str) -> str:
    return ADAPTER_MODES.get(source_id, "link-only")


@dataclass(slots=True)
class SourceRegistry:
    sources: dict[str, Source]

    @classmethod
    def from_yaml(cls, path: Path) -> "SourceRegistry":
        raw = path.read_text(encoding="utf-8")
        data = _load_yaml(raw)
        sources = {
            item["id"]: Source(
                id=item["id"],
                name=item["name"],
                category=item["category"],
                languages=item["languages"],
                access_mode=item["access_mode"],
                auth_required=bool(item.get("auth_required", False)),
                allowed_use=item["allowed_use"],
                quality_signals=item.get("quality_signals", []),
                restricted=bool(item.get("restricted", False)),
                notes=item.get("notes", ""),
            )
            for item in data["sources"]
        }
        return cls(sources=sources)

    @classmethod
    def default(cls) -> "SourceRegistry":
        return cls.from_yaml(default_registry_path())

    def discover(self, language_preference: str = "balanced", source_policy: str = "open") -> list[Source]:
        if source_policy not in VALID_SOURCE_POLICIES:
            raise ValueError(f"Unsupported source policy: {source_policy}. Expected one of: {', '.join(sorted(VALID_SOURCE_POLICIES))}.")
        preference = normalize_resource_language_preference(language_preference)
        output: list[Source] = []
        for source in self.sources.values():
            if source_policy == "open" and source.restricted:
                continue
            if preference == "zh-only" and "zh-CN" not in source.languages:
                continue
            if preference == "en-only" and "en" not in source.languages:
                continue
            output.append(source)
        return output

    def snapshot(self) -> dict[str, Any]:
        return {
            "sources": [
                {
                    **source.to_dict(),
                    "adapter_status": adapter_status(source.id),
                    "adapter_mode": adapter_mode(source.id),
                }
                for source in self.sources.values()
            ]
        }


def default_registry_path() -> Path:
    package_registry = files("fields_study_flow").joinpath("source-registry.yaml")
    if package_registry.is_file():
        return Path(str(package_registry))
    raise FileNotFoundError("source-registry.yaml was not found in the installed package data.")


def _load_yaml(raw: str) -> dict[str, Any]:
    try:
        import yaml
    except ImportError:  # pragma: no cover - dependency fallback
        import json

        try:
            return json.loads(raw)
        except json.JSONDecodeError as json_exc:
            raise RuntimeError("PyYAML is required for non-JSON source registry files.") from json_exc
    data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise ValueError("Source registry must contain a mapping at the top level.")
    return data
