from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import unquote

from fields_study_flow.concepts import concept_id, tokenize
from fields_study_flow.models import LearnerProfile, Resource


OUTPUT_FILES = [
    "learner_profile.json",
    "resource_index.json",
    "source_registry_snapshot.json",
    "roadmap.md",
    "roadmap.json",
]


_MALFORMED_DOI_LIKE_RE = re.compile(
    r"^(?:https?://(?:dx\.)?doi\.org/|https?://api\.unpaywall\.org/v2/|doi:)?10\.\d{4,9}(?:/|%2[fF])",
    re.IGNORECASE,
)

_GENERIC_GOAL_WORDS = frozenset({
    "and", "for", "from", "how", "into", "learn", "learning", "read",
    "study", "the", "understand", "using", "what", "with", "this", "that",
    "to", "in", "on", "of", "at", "by", "or", "an", "as", "is", "it",
    "be", "do", "we", "my", "me", "no", "so", "up", "if",
})
_GENERIC_ZH_GOAL_WORDS = frozenset({
    "学习", "掌握", "理解", "入门", "基础", "教程", "指南", "课程", "从零",
})


def _extract_doi_tokens_and_strip(text: str) -> tuple[set[str], str]:
    try:
        from fields_study_flow.sources_adapters import (
            _expand_markdown_links,
            _extract_doi,
            _peel_prose_wrappers,
        )
    except ImportError:
        return set(), unquote(text)

    expanded = _expand_markdown_links(text, keep_labels=True)
    doi_tokens: set[str] = set()
    kept_tokens: list[str] = []
    for raw_tok in expanded.split():
        unwrapped = _peel_prose_wrappers(raw_tok)
        extracted = _extract_doi(unwrapped)
        if extracted is not None:
            doi_tokens.add(f"doi:{extracted.lower()}")
            continue
        probe = unwrapped.lstrip("([<\"'")
        if _MALFORMED_DOI_LIKE_RE.match(probe):
            continue
        kept_tokens.append(raw_tok)
    return doi_tokens, unquote(" ".join(kept_tokens))


def _extract_goal_terms(goal: str) -> set[str]:
    doi_tokens, stripped = _extract_doi_tokens_and_strip(goal)
    terms: set[str] = set(doi_tokens)
    for term in tokenize(stripped):
        if term.isascii():
            if len(term) >= 2 and term not in _GENERIC_GOAL_WORDS:
                terms.add(term)
        else:
            if len(term) >= 2 and term not in _GENERIC_ZH_GOAL_WORDS:
                terms.add(term)
    return terms


def _resource_match_text(resource: Resource) -> str:
    doi = str(resource.metadata.get("doi") or "")
    return " ".join([resource.title, *resource.concepts, doi])


def _extract_resource_terms(resource: Resource) -> set[str]:
    doi_tokens, stripped = _extract_doi_tokens_and_strip(_resource_match_text(resource))
    return doi_tokens | tokenize(stripped)


def build_roadmap(profile: LearnerProfile, resources: list[Resource]) -> dict[str, Any]:
    from fields_study_flow.prerequisites import order_resources, prerequisite_nodes, schedule
    automatic_origins = {"offline_catalog", "automatic_search"}
    goal_terms = _extract_goal_terms(profile.goal)
    explicit_seed = [
        resource
        for resource in resources
        if resource.metadata.get("selection_origin") not in automatic_origins
        or resource.metadata.get("target_paper")
    ]
    seed = [
        resource
        for resource in resources
        if resource.metadata.get("selection_origin") not in automatic_origins
        or resource.metadata.get("target_paper")
        or goal_terms.intersection(_extract_resource_terms(resource))
    ]
    # Establish prerequisite scope strictly from the goal and explicit/target resources.
    # Automatic/offline catalog candidates cannot back-inject broader topics.
    nodes = prerequisite_nodes(profile, explicit_seed)
    needed = {concept_id(node["id"]) for node in nodes if node["status"] == "required"}
    included = {id(resource) for resource in seed}
    while True:
        needed.update(concept_id(dep) for resource in resources if id(resource) in included
                      for dep in resource.prerequisites)
        providers = {id(resource) for resource in resources
                     if any(concept_id(concept) in needed for concept in resource.concepts)}
        if providers <= included:
            break
        included.update(providers)
    selected = [resource for resource in resources if id(resource) in included]
    ordered = order_resources(profile, nodes, selected)
    deferred = [resource for resource in resources if id(resource) not in included]
    phases = _build_phases(profile, ordered)
    checkpoints = _checkpoints(profile) if ordered or nodes else []
    timeline = schedule(profile, nodes, ordered)
    if not ordered and not nodes:
        # An unmatched topic isn't a zero-hour learning plan.
        timeline.update(estimated_hours=None, total_weeks=None, deadline_feasible=None)
    for index, phase in enumerate(phases):
        phase["checkpoints"] = [checkpoints[min(index, 2)]] if checkpoints else []
    return {
        'prerequisites': nodes,
        'schedule': timeline,
        "title": _title(profile),
        "profile": profile.to_dict(),
        "outputs": OUTPUT_FILES.copy(),
        "phases": phases,
        "checkpoints": checkpoints,
        "resource_match": "matched" if ordered else "no_matching_resources",
        "supplemental_resources": [resource.to_dict() for resource in deferred],
        "safety_policy": [
            "Use official APIs, open resources, or user-provided URLs.",
            "Do not bypass login, scrape restricted pages, or download videos.",
            "Summarize and link copyrighted material instead of copying long excerpts.",
        ],
    }


def write_outputs(
    output_dir: Path,
    profile: LearnerProfile,
    ranked_resources: list[Resource],
    roadmap: dict[str, Any],
    source_registry_snapshot: dict[str, Any],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "learner_profile.json").write_text(
        json.dumps(profile.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "resource_index.json").write_text(
        json.dumps([resource.to_dict() for resource in ranked_resources], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "source_registry_snapshot.json").write_text(
        json.dumps(source_registry_snapshot, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "roadmap.json").write_text(
        json.dumps(roadmap, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "roadmap.md").write_text(render_markdown(roadmap), encoding="utf-8")


def render_markdown(roadmap: dict[str, Any]) -> str:
    lines = [f"# {roadmap['title']}", ""]
    profile = roadmap["profile"]
    lines.extend(
        [
            f"- Goal: {profile['goal']}",
            f"- Output language: {profile['output_language']}",
            f"- Resource language preference: {profile['resource_language_preference']}",
            "",
            "## Phases",
            "",
        ]
    )
    if roadmap.get("resource_match") == "no_matching_resources":
        notes = {
            "zh-CN": "没有找到与目标直接相关的资源。下方若有先修，来自目标本身，而非无关候选。",
            "en": "No matching resources were found. Any prerequisites below come from the goal, not unrelated suggestions.",
            "bilingual": "No matching resources were found. / 没有找到与目标直接相关的资源。",
        }
        lines.extend([notes.get(profile["output_language"], notes["en"]), ""])
    for phase in roadmap["phases"]:
        lines.extend([f"### {phase['name']}", phase["objective"], ""])
        for checkpoint in phase.get('checkpoints', []):
            lines.append(f'- [ ] {checkpoint}')
        if not phase["resources"]:
            lines.append("- No resources selected yet; add sources with `fields-study-flow ingest-url`.")
        for resource in phase["resources"]:
            lines.extend(
                [
                    f"- [{resource['title']}]({resource['url']})",
                    f"  - Source: {resource['source']} / {resource['type']} / {resource['language']}",
                    f"  - Difficulty: {resource['difficulty']} | Time: {resource['estimated_time']} | Trust: {resource['trust_score']}",
                    f"  - Concepts: {', '.join(resource['concepts']) or 'not tagged'}",
                    f"  - Why: {resource['why_recommended']}",
                    f"  - Access: {resource['license_or_access_note']}",
                    f"  - Translation: {resource['translation_note']}",
                ]
            )
        lines.append("")
    lines.extend(['## Prerequisites', ''])
    for node in roadmap.get('prerequisites', []):
        lines.append(f"- {node['id']}: {node['status']} ({node['reason']}); {node['estimated_hours']}h")
    lines.extend(['', '## Schedule', ''])
    schedule = roadmap.get('schedule', {})
    lines.append(f"- Estimated weeks: {schedule.get('total_weeks', 'unknown')}; target date: {schedule.get('target_date') or 'not set'}")
    lines.append(f"- Deadline feasible: {schedule.get('deadline_feasible')}; unknown durations: {len(schedule.get('unknown_estimates', []))}")
    lines.append(f"- Shortfall: {schedule.get('shortfall_hours')}h; lower bound: {schedule.get('shortfall_is_lower_bound', False)}")
    for item in schedule.get('items', []):
        lines.append(f"- {item['id']}: {item['hours'] if item['hours'] is not None else 'unknown'}h; weeks {item['start_week']}–{item['end_week']}")
    lines.extend(['', "## Checkpoints", ""])
    for checkpoint in roadmap["checkpoints"]:
        lines.append(f"- {checkpoint}")
    lines.extend(["", "## Safety Policy", ""])
    for policy in roadmap["safety_policy"]:
        lines.append(f"- {policy}")
    lines.append("")
    return "\n".join(lines)


def _build_phases(profile: LearnerProfile, resources: list[Resource]) -> list[dict[str, Any]]:
    if not resources:
        return [
            {
                "name": _phase_name(profile, "Phase 1", "阶段 1", "Foundation"),
                "objective": _objective(profile, "Add relevant source material before planning further.", "先补充与目标相关的材料。"),
                "resources": [],
            }
        ]
    buckets = [
        ("Foundation", "基础", "Build prerequisites and vocabulary.", "补齐前置知识和术语。"),
        ("Core Understanding", "核心理解", "Study the target concepts with primary resources.", "学习目标概念和核心材料。"),
        ("Practice and Reproduction", "实践复现", "Turn understanding into code, notes, or proof steps.", "把理解转成代码、笔记或推导步骤。"),
    ]
    phases: list[dict[str, Any]] = []
    target_index = next((i for i, resource in enumerate(resources) if resource.metadata.get('target_paper')), None)
    if target_index is None:
        chunk_size = max(1, (len(resources) + len(buckets) - 1) // len(buckets))
        chunks = [resources[i * chunk_size:(i + 1) * chunk_size] for i in range(len(buckets))]
    else:
        # Change phase boundaries, never the dependency order. A target paper
        # follows every foundation resource and precedes its dependent practice.
        core_end = max(i for i, resource in enumerate(resources) if resource.metadata.get('target_paper')) + 1
        chunks = [resources[:target_index], resources[target_index:core_end], resources[core_end:]]
    for index, (en_name, zh_name, en_obj, zh_obj) in enumerate(buckets):
        chunk = chunks[index]
        if not chunk and index > 0:
            continue
        phases.append(
            {
                "name": _phase_name(profile, f"Phase {index + 1}", f"阶段 {index + 1}", en_name, zh_name),
                "objective": _objective(profile, en_obj, zh_obj),
                "resources": [resource.to_dict() for resource in chunk],
            }
        )
    return phases


def _title(profile: LearnerProfile) -> str:
    if profile.output_language == "bilingual":
        return f"Learning Roadmap / 学习路线: {profile.goal}"
    if profile.output_language == "en":
        return f"Learning Roadmap: {profile.goal}"
    return f"学习路线: {profile.goal}"


def _phase_name(profile: LearnerProfile, prefix_en: str, prefix_zh: str, name_en: str, name_zh: str | None = None) -> str:
    name_zh = name_zh or name_en
    if profile.output_language == "bilingual":
        return f"{prefix_en} / {prefix_zh}: {name_en} / {name_zh}"
    if profile.output_language == "en":
        return f"{prefix_en}: {name_en}"
    return f"{prefix_zh}: {name_zh}"


def _objective(profile: LearnerProfile, en: str, zh: str) -> str:
    if profile.output_language == "bilingual":
        return f"{en} / {zh}"
    if profile.output_language == "en":
        return en
    return zh


def _checkpoints(profile: LearnerProfile) -> list[str]:
    if profile.output_language == "en":
        return [
            "Explain the core idea without notes.",
            "Reproduce one derivation, proof step, or minimal implementation.",
            "Write a one-page summary with remaining questions.",
        ]
    if profile.output_language == "bilingual":
        return [
            "Explain the core idea without notes. / 不看笔记讲清核心思想。",
            "Reproduce one derivation, proof step, or minimal implementation. / 复现一个推导、证明步骤或最小实现。",
            "Write a bilingual one-page summary with remaining questions. / 写一页双语总结和未解决问题。",
        ]
    return [
        "不看笔记讲清核心思想。",
        "复现一个推导、证明步骤或最小实现。",
        "写一页总结，列出仍然卡住的问题。",
    ]
