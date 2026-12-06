from __future__ import annotations

from collections.abc import Mapping
import inspect
from pathlib import Path
import re
import unicodedata
from typing import Any
from urllib.parse import urlsplit

from fields_study_flow.language import (
    build_language_queries,
    normalize_output_language,
    normalize_resource_language_preference,
)
from fields_study_flow.models import LearnerProfile, Resource
from fields_study_flow.ranking import rank_resources
from fields_study_flow.roadmap import build_roadmap
from fields_study_flow.sources import (
    SourceRegistry,
    adapter_mode,
    adapter_status,
    normalize_source_id,
    resolve_requested_sources,
)
from fields_study_flow.url_safety import (
    UnsafeUrlError,
    is_sensitive_key,
    normalized_public_host,
    safe_exc_text,
    scrub_secrets,
    strip_sensitive_query_text,
    strip_sensitive_url_params,
    validate_public_https_url,
)

DISALLOWED_URL_TERMS = (
    "z-lib",
    "zlibrary",
    "sci-hub",
    "scihub",
    "libgen",
    "annas-archive",
    "annasarchive",
    "anna-archive",
)
_DISALLOWED_HOST_LABELS = frozenset(
    variant
    for term in DISALLOWED_URL_TERMS
    for variant in (term, term.replace("-", ""))
)

_INGEST_FALLBACK_NEXT_ACTION = (
    "Check the URL or retry later; supply title, abstract and concept tags manually, "
    "set FIELDS_STUDY_FLOW_UNPAYWALL_EMAIL for DOI open-access lookup, or use an arXiv metadata URL. "
    "Ordinary PDF parsing is not supported."
)

# Bounded legacy-English compatibility, not a general semantic policy parser.
# Match each action/object in either voice, then resolve only local prohibition
# and coordination. Structured metadata.access_policy remains authoritative.
_ACCESS_DETERMINER = r'(?:(?:the|a|an|this|that|these|those|any|all|some|your|their)\s+)*'
_ACCESS_PREDICATE = r'(?:must|should|may|can|cannot|will|shall|is|are|needs?|has|have)'
_ACCESS_NEW_INSTRUCTION = re.compile(r'\b(?:' + _ACCESS_PREDICATE + r'|do|please)\b')
_ACCESS_OBJECTS = (
    (r'download(?:s|ed|ing)?', r'videos?(?:\s+content)?', 'downloaded'),
    (r'bypass(?:es|ed|ing)?', r'login', 'bypassed'),
    (r'(?:copy|copies|copied|copying)', r'(?:full\s+text|long\s+copyrighted(?:\s+(?:content|passages|excerpts))?)', 'copied'),
    (r'scrap(?:e|es|ed|ing)', r'restricted(?:\s+(?:pages|content))?', 'scraped'),
)
_ACCESS_ACTION = re.compile(
    r'\b(?:(?P<active>' + '|'.join(
        verb + r'\s+' + _ACCESS_DETERMINER + obj for verb, obj, _ in _ACCESS_OBJECTS
    ) + r')|(?P<tool>yt-dlp|youtube-dl)|(?P<passive>' + '|'.join(
        obj + r'\s+(?:(?:' + _ACCESS_PREDICATE + r'|be|been|being|not|never|to|required)\s+)+' + participle
        for _, obj, participle in _ACCESS_OBJECTS
    ) + r'))\b'
)
_ACCESS_NEGATION = re.compile(
    r"\b(?:not|never|cannot|no|don't|doesn't|mustn't|shouldn't|can't|won't)\s+"
    r'(?:(?:ever|use|run|to|be|allowed|permitted|attempt|try)\s+)*$'
)
_ACCESS_PREVENTION = re.compile(r'\b(?:avoid\s+|(?:forbidden|prohibited|banned)\s+(?:to|from)\s+)$')
_ACCESS_PROHIBITION = re.compile(
    r'\s+(?:is|are)\s+(?:strictly\s+)?(?:prohibited|forbidden|banned|(?:not|never)\s+(?:allowed|permitted))\b'
)


def _strip_sensitive_query_params(url: str) -> str:
    return strip_sensitive_url_params(url)


def assessKnowledge(
    goal: str,
    knownTopics: list[str] | None = None,
    confidenceLevels: dict[str, str] | None = None,
    timeBudget: dict[str, Any] | None = None,
    outputLanguage: str = "zh-CN",
    resourceLanguagePreference: str = "balanced",
) -> dict[str, Any]:
    profile = LearnerProfile(
        goal=goal,
        output_language=normalize_output_language(outputLanguage),
        resource_language_preference=normalize_resource_language_preference(resourceLanguagePreference),
        known_topics=knownTopics or [],
        levels=confidenceLevels or {},
        weekly_hours=(timeBudget or {}).get("weekly_hours"),
        target_date=(timeBudget or {}).get("target_date"),
    )
    return profile.to_dict()


def discoverSources(
    goal: str,
    outputLanguage: str = "zh-CN",
    resourceLanguagePreference: str = "balanced",
    region: str = "global-cn",
    sourcePolicy: str = "open",
) -> dict[str, Any]:
    registry = SourceRegistry.default()
    sources = registry.discover(language_preference=resourceLanguagePreference, source_policy=sourcePolicy)
    return {
        "goal": goal,
        "output_language": normalize_output_language(outputLanguage),
        "resource_language_preference": str(normalize_resource_language_preference(resourceLanguagePreference)),
        "region": region,
        "sources": [
            {
                **source.to_dict(),
                "adapter_status": adapter_status(source.id),
                "adapter_mode": adapter_mode(source.id),
            }
            for source in sources
        ],
    }


def _sanitize_echo_query(query: str) -> str:
    if not isinstance(query, str) or "://" not in query:
        return query
    trimmed = query.strip()
    if trimmed and not any(ch.isspace() for ch in trimmed):
        try:
            return _strip_sensitive_query_params(trimmed)
        except UnsafeUrlError:
            pass
    return strip_sensitive_query_text(query)


def searchResources(
    query: str,
    sources: list[str] | None = None,
    filters: dict[str, Any] | None = None,
    languagePreference: str = "balanced",
) -> dict[str, Any]:
    from fields_study_flow.sources_adapters import SearchService

    if filters is not None and not isinstance(filters, Mapping):
        raise ValueError("filters must be a mapping")
    options = dict(filters or {})
    offline = bool(options.get("offline", True))
    source_policy = str(options.get("source_policy") or options.get("sourcePolicy") or "open").strip()

    normalized_sources: list[str] | None = None
    if sources is not None:
        if isinstance(sources, (str, bytes)) or not hasattr(sources, "__iter__"):
            raise ValueError("sources must be a list of source IDs")
        resolved = resolve_requested_sources(
            sources,
            source_policy=source_policy,
            allow_wildcards=True,
            allow_offline_categories=offline,
        )
        normalized_sources = resolved or None
    else:
        resolve_requested_sources((), source_policy=source_policy)

    result = SearchService().search(query, normalized_sources, options, offline=offline)
    resources = [Resource(**resource) for resource in result["resources"]]
    safe_echo_query = _sanitize_echo_query(query)
    profile = LearnerProfile(
        goal=safe_echo_query,
        resource_language_preference=normalize_resource_language_preference(languagePreference),
    )
    resources = rank_resources(resources, profile)
    safe_filters = {
        key: value
        for key, value in options.items()
        if not is_sensitive_key(key)
    }
    return {
        **result,
        # Compatibility field: query suggestions, not an execution receipt.
        "queries": build_language_queries(safe_echo_query, languagePreference),
        "filters": safe_filters,
        "resources": [resource.to_dict() for resource in resources],
    }


def ingestUrl(url: str, sourceHint: str | None = None, fetchMetadata: bool = False) -> dict[str, Any]:
    validate_public_https_url(url)
    sanitized_url = _strip_sensitive_query_params(url)
    canonical_hint = normalize_source_id(sourceHint) if isinstance(sourceHint, str) and sourceHint.strip() else None
    degraded = "Metadata fetch not requested; URL-only import"
    if fetchMetadata:
        from fields_study_flow.sources_adapters import SearchService, _collect_active_secrets

        try:
            service = SearchService()
            if canonical_hint is not None:
                try:
                    params = inspect.signature(service.ingest).parameters
                except (TypeError, ValueError):
                    params = {}
                if "source_hint" in params:
                    return service.ingest(sanitized_url, source_hint=canonical_hint)
            return service.ingest(sanitized_url)
        except UnsafeUrlError:
            raise
        except (OSError, ValueError, KeyError) as exc:
            clean_err = scrub_secrets(safe_exc_text(exc), _collect_active_secrets(include_usernames=True))
            degraded = f"{type(exc).__name__}: {clean_err}"
    source = canonical_hint or _guess_source(sanitized_url)
    parsed_clean = urlsplit(sanitized_url)
    fallback_title = parsed_clean.path.rstrip("/").split("/")[-1] or sanitized_url
    return Resource(
        title=fallback_title,
        url=sanitized_url,
        source=source,
        type="link",
        language="unknown",
        difficulty="intermediate",
        concepts=[],
        trust_score=0.45,
        license_or_access_note="User-provided URL. Parse metadata only; do not bypass login or copy long content.",
        metadata={
            "access_policy": {"action": "metadata", "bypass_login": False},
            "retrieval_mode": "degraded" if fetchMetadata else "offline",
            "degraded": degraded,
            "next_action": _INGEST_FALLBACK_NEXT_ACTION,
        },
    ).to_dict()


def explainPaper(
    url: str | None = None,
    metadata: dict[str, Any] | None = None,
    userText: list[str] | None = None,
    level: str = 'beginner',
    language: str = 'zh',
) -> dict[str, Any]:
    """Organize candidate evidence for a host-agent explanation; no model calls.

    Supplied metadata/body stays offline. URL-only requests fetch public arXiv
    metadata, never full text. Local files are supported by the CLI only.
    """
    from fields_study_flow.paper_explainer import explain_paper
    if url:
        try:
            parsed = validate_public_https_url(url)
            host = normalized_public_host(url)
        except UnsafeUrlError as exc:
            raise ValueError('Only public HTTPS arXiv abs/pdf URLs are supported; supply metadata or userText for other papers') from exc
        if (host != 'arxiv.org'
                or not re.fullmatch(r'/(?:abs|pdf)/(?:\d{4}\.\d{4,5}|[A-Za-z-]+(?:\.[A-Za-z-]+)?/\d{7})(?:v\d+)?(?:\.pdf)?', parsed.path)
                or parsed.query or parsed.fragment):
            raise ValueError('Only public HTTPS arXiv abs/pdf URLs are supported; supply metadata or userText for other papers')
    if metadata is None and not userText:
        if not url:
            raise ValueError('Supply a paper URL, metadata or userText')
        from fields_study_flow.sources_adapters import SearchService
        resource = SearchService().ingest(url)
        metadata = {**resource['metadata'], 'title': resource['title'],
                    'url': resource.get('url', url),
                    'license_or_access_note': resource.get('license_or_access_note', 'Public API abstract only; no full-paper permission implied.')}
    return explain_paper(metadata, userText, level, language)


def rankResources(
    resources: list[dict[str, Any]],
    learnerProfile: dict[str, Any],
    targetOutcome: str = "understand",
    languagePreference: str | None = None,
) -> dict[str, Any]:
    profile = _profile_from_dict(learnerProfile)
    if languagePreference:
        profile.resource_language_preference = normalize_resource_language_preference(languagePreference)
    ranked = rank_resources([Resource(**resource) for resource in resources], profile, target_outcome=targetOutcome)
    return {"target_outcome": targetOutcome, "resources": [resource.to_dict() for resource in ranked]}


def buildRoadmap(
    goal: str,
    profile: dict[str, Any],
    rankedResources: list[dict[str, Any]],
    outputLanguage: str = "zh-CN",
) -> dict[str, Any]:
    learner = _profile_from_dict({**profile, "goal": goal, "output_language": outputLanguage})
    resources = [Resource(**resource) for resource in rankedResources]
    return build_roadmap(learner, resources)


def _affirmative_access_actions(note: str) -> list[str]:
    actions = []
    # A fresh subject, modal, or imperative ends inherited negation, even when
    # its subject is omitted ("do not copy ... and must download ...").
    clauses = re.split(
        r'[.;:!?\n]|\b(?:but|however|then|instead)\b|\b(?:and|or)\s+'
        r'(?=(?:you|we|they|he|she|it|one|the|users?|agents?|must|should|may|can|will|shall|do|please)\b)',
        note.lower().replace('’', "'"),
    )
    for clause in clauses:
        matches = list(_ACCESS_ACTION.finditer(clause))
        # Commas share scope only in an action list with an explicit final
        # conjunction. A bare comma still starts an independent instruction.
        list_links = set()
        for index in range(1, len(matches)):
            gap = clause[matches[index - 1].end():matches[index].start()]
            if not re.fullmatch(r'\s*,?\s*\b(?:and|or)\s+', gap):
                continue
            list_links.add(index)
            for earlier in range(index - 1, 0, -1):
                gap = clause[matches[earlier - 1].end():matches[earlier].start()]
                if not re.fullmatch(r'\s*,\s*', gap):
                    break
                list_links.add(earlier)
        negated, previous_end = False, 0
        prohibited = set()
        for index, match in enumerate(matches):
            if not _ACCESS_PROHIBITION.match(clause[match.end():]):
                continue
            prohibited.add(index)
            # A trailing predicate can govern a list of gerunds or tool names.
            # Do not extend it over an imperative or a separate finite clause.
            for earlier in range(index - 1, -1, -1):
                left, right = matches[earlier:earlier + 2]
                same_form = (left.lastgroup == right.lastgroup == 'tool' or
                             (left.group().split()[0].endswith('ing') and
                              right.group().split()[0].endswith('ing')))
                if not same_form or earlier + 1 not in list_links:
                    break
                prohibited.add(earlier)
        for index, match in enumerate(matches):
            before = clause[previous_end:match.start()]
            direct = _ACCESS_NEGATION.search(before)
            prevention = _ACCESS_PREVENTION.search(before)
            if prevention and not _ACCESS_NEGATION.search(before[:prevention.start()]):
                direct = True
            # A passive clause or gerund with its own predicate has its own
            # subject; it cannot inherit the previous action's prohibition.
            own_subject = (match.lastgroup == 'passive' or
                           re.match(r'\s+' + _ACCESS_PREDICATE + r'\b', clause[match.end():]))
            # A finite predicate or imperative marker anywhere in the gap
            # starts a new instruction, even with intervening ordinary actions
            # ("and students must watch and download videos"). Do not infer
            # arbitrary English subjects or verbs; only these explicit markers.
            new_instruction = _ACCESS_NEW_INSTRUCTION.search(before)
            coordinated = (not own_subject and not new_instruction and
                           (index in list_links or (',' not in before and
                            re.search(r'\b(?:and|or)\s+(?:(?:use|run)\s+)?$', before))))
            # An infinitive purpose stays inside the negated action:
            # "do not use yt-dlp / bypass login to download videos".
            purpose = (index > 0 and not own_subject and
                       re.fullmatch(r'\s+to\s+', before))
            passive_negative = (match.lastgroup == 'passive' and
                                re.search(r'\b(?:not|never|cannot)\b', match.group()))
            negated = bool(direct or passive_negative or (negated and (coordinated or purpose)))
            if not negated and index not in prohibited:
                actions.append(match.group())
            previous_end = match.end()
    return actions


def validateSources(plan: dict[str, Any]) -> dict[str, Any]:
    issues: list[str] = []
    all_resources: list[dict[str, Any]] = [
        resource
        for phase in plan.get("phases", [])
        if isinstance(phase, Mapping)
        for resource in phase.get("resources", [])
        if isinstance(resource, Mapping)
    ]
    all_resources.extend(
        resource for resource in plan.get("supplemental_resources", []) if isinstance(resource, Mapping)
    )

    for resource in all_resources:
        url = resource.get("url", "")
        access_note = resource.get("license_or_access_note")
        title = resource.get("title")

        host = ""
        try:
            host = normalized_public_host(url)
        except UnsafeUrlError:
            issues.append(f"Resource has unsafe URL: {title}")
            try:
                parsed = urlsplit(url) if isinstance(url, str) else None
                raw_host = unicodedata.normalize("NFKC", parsed.hostname or "") if parsed else ""
                host = raw_host.lower().rstrip(".")
            except ValueError:
                host = ""

        if host:
            labels = [label for label in re.split(r"[.\u3002\uff0e\uff61]+", host) if label]
            label_variants = {
                variant
                for label in labels
                for variant in (label, label.replace("-", ""))
            }
            if label_variants & _DISALLOWED_HOST_LABELS:
                issues.append(f"Disallowed source detected: {url}")

        raw_meta = resource.get("metadata")
        if raw_meta is None:
            policy = None
        elif not isinstance(raw_meta, Mapping):
            policy = {"action": "__invalid__"}
        else:
            policy = raw_meta.get("access_policy")

        if policy is not None:
            if (
                not isinstance(policy, Mapping)
                or policy.get("action", "metadata") not in {"metadata", "link", "summarize"}
                or policy.get("bypass_login")
                or policy.get("mirror")
                or policy.get("authorized") is False
            ):
                issues.append(f"Disallowed access policy: {title}")
        elif isinstance(access_note, str) and access_note.strip():
            for term in _affirmative_access_actions(access_note):
                issues.append(f"Disallowed access instruction ({term}): {title}")

        if not isinstance(access_note, str) or not access_note.strip():
            issues.append(f"Missing access note: {title}")
    return {"valid": not issues, "issues": issues}


def exportPlan(plan: dict[str, Any], outputDir: str) -> dict[str, str]:
    output = Path(outputDir)
    output.mkdir(parents=True, exist_ok=True)
    target = output / "roadmap.json"
    import json

    target.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"roadmap_json": str(target)}


def _profile_from_dict(data: dict[str, Any]) -> LearnerProfile:
    return LearnerProfile(
        goal=data.get("goal", ""),
        output_language=normalize_output_language(data.get("output_language") or data.get("outputLanguage") or "zh-CN"),
        resource_language_preference=normalize_resource_language_preference(
            data.get("resource_language_preference") or data.get("resourceLanguagePreference") or "balanced"
        ),
        known_topics=data.get("known_topics") or data.get("knownTopics") or [],
        levels=data.get("levels") or data.get("confidenceLevels") or {},
        weekly_hours=data.get("weekly_hours"),
        target_date=data.get("target_date"),
        goal_type=data.get("goal_type", "skill"),
    )


def _guess_source(url: str) -> str:
    if not isinstance(url, str):
        return "user-url"
    try:
        host = normalized_public_host(url)
        parsed = urlsplit(url)
    except UnsafeUrlError:
        return "user-url"
    path = parsed.path.lower()
    if host in {"github.com", "www.github.com", "api.github.com"}:
        return "github"
    if host in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        return "arxiv"
    if host in {"openalex.org", "www.openalex.org", "api.openalex.org"}:
        return "openalex"
    if host in {"semanticscholar.org", "www.semanticscholar.org", "api.semanticscholar.org"}:
        return "semantic-scholar"
    if host in {"doi.org", "dx.doi.org", "unpaywall.org", "api.unpaywall.org"}:
        return "unpaywall"
    if host in {"paperswithcode.com", "www.paperswithcode.com"}:
        return "papers-with-code"
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        return "youtube"
    if host in {"bilibili.com", "www.bilibili.com", "m.bilibili.com", "b23.tv"}:
        return "bilibili"
    if host == "zhihu.com" or host.endswith(".zhihu.com"):
        return "zhihu"
    if host in {"huggingface.co", "www.huggingface.co"}:
        return "hugging-face"
    if host in {"kaggle.com", "www.kaggle.com"}:
        return "kaggle"
    if host in {"ocw.mit.edu", "www.ocw.mit.edu", "openlearninglibrary.mit.edu", "api.learn.mit.edu"}:
        return "mit-ocw"
    if host == "developers.google.com" and path.startswith("/machine-learning"):
        return "google-mlcc"
    if host == "fast.ai" or host.endswith(".fast.ai"):
        return "fast-ai"
    if host == "deeplearning.ai" or host.endswith(".deeplearning.ai"):
        return "deep-learning-ai"
    if host in {"coursera.org", "www.coursera.org"}:
        return "coursera"
    if host in {"xuetangx.com", "www.xuetangx.com", "next.xuetangx.com"}:
        return "xuetangx"
    if host in {"icourse163.org", "www.icourse163.org"}:
        return "icourse163"
    return "user-url"
