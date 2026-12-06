from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fields_study_flow.language import normalize_output_language, normalize_resource_language_preference
from fields_study_flow.mcp_tools import (
    _strip_sensitive_query_params,
    ingestUrl,
)
from fields_study_flow.models import LearnerProfile, Resource
from fields_study_flow.offline_catalog import offline_resources_for_goal
from fields_study_flow.ranking import rank_resources
from fields_study_flow.roadmap import build_roadmap, write_outputs
from fields_study_flow.sources import (
    VALID_SOURCE_POLICIES,
    SourceRegistry,
    adapter_mode,
    adapter_status,
    resolve_requested_sources,
)
from fields_study_flow.url_safety import normalized_public_host


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "research":
        try:
            return _research_inspect(args) if args.research_command == "inspect" else _research_guide(args)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.command == 'explain-paper':
        try:
            return _explain_paper(args)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.command in {"roadmap", "paper"}:
        try:
            return _roadmap(args) if args.command == "roadmap" else _paper(args)
        except ValueError as exc:
            parser.error(str(exc))
    if args.command == "ingest-url":
        try:
            return _ingest_url(args)
        except ValueError as exc:
            parser.error(str(exc))
    if args.command == "discover-sources":
        return _discover_sources(args)
    if args.command == "export":
        return _export(args)
    parser.print_help()
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fields-study-flow", description="Generate AI/CS learning roadmaps from multi-source resources.")
    subparsers = parser.add_subparsers(dest="command")

    roadmap = subparsers.add_parser("roadmap", help="Generate a learning roadmap.")
    roadmap.add_argument("--goal", required=True)
    roadmap.add_argument(
        "--sources",
        default="auto",
        help=(
            "Comma-separated source IDs/aliases (case-insensitive), 'auto', 'all', or 'all-sources' "
            "(respects --source-policy; restricted sources require --source-policy all; "
            "--offline [default] also accepts legacy category filters course, course-cn, video, video-cn, "
            "whereas --live requires registered source IDs or aliases)."
        ),
    )
    roadmap.add_argument(
        "--source-policy",
        default="open",
        choices=["open", "all"],
        help="Source access policy: 'open' excludes restricted sources (default); 'all' enables restricted link-only sources.",
    )
    roadmap.add_argument("--output-language", default="zh-CN")
    roadmap.add_argument("--resource-language", default="balanced")
    roadmap.add_argument("--known-topic", action="append", default=[])
    roadmap.add_argument("--level", action="append", default=[], help="Domain level as domain=beginner|familiar|advanced")
    roadmap.add_argument("--weekly-hours", type=int)
    roadmap.add_argument("--target-date")
    roadmap.add_argument("--output-dir", default="fields-study-flow-output")
    retrieval = roadmap.add_mutually_exclusive_group()
    retrieval.add_argument("--offline", action="store_true", help="Use the bundled deterministic resource catalog (default).")
    retrieval.add_argument(
        "--live",
        action="store_true",
        help="Query implemented platform adapters (public metadata APIs, opt-in credentialed APIs, and policy-compliant curated catalogs; defaults to arXiv and GitHub when --sources is auto).",
    )

    paper = subparsers.add_parser("paper", help="Generate a paper deep-reading roadmap.")
    paper.add_argument("--url", required=True)
    paper.add_argument("--goal", default="fully understand, derive, and reproduce the paper")
    paper.add_argument("--with-videos", action="store_true")
    paper.add_argument("--output-language", default="zh-CN")
    paper.add_argument("--resource-language", default="balanced")
    paper.add_argument("--output-dir", default="fields-study-flow-paper-output")

    ingest = subparsers.add_parser("ingest-url", help="Parse a user-provided resource URL at metadata level.")
    ingest.add_argument("url")
    ingest.add_argument("--source-hint")
    ingest.add_argument("--fetch-metadata", action="store_true")

    discover = subparsers.add_parser("discover-sources", help="List source adapters for a goal and language policy.")
    discover.add_argument("--goal", required=True)
    discover.add_argument("--language", default="balanced")
    discover.add_argument("--source-policy", default="open", choices=["open", "all"])

    export = subparsers.add_parser("export", help="Export an existing roadmap JSON.")
    export.add_argument("--input", default="fields-study-flow-output/roadmap.json")
    export.add_argument("--format", choices=["markdown", "json", "anki"], default="json",
                        help="anki is the legacy resource-list CSV, not a generated flashcard deck.")
    export.add_argument("--output-dir", default="fields-study-flow-export")

    explain = subparsers.add_parser('explain-paper', help='Organize offline evidence for a beginner explanation.')
    explain.add_argument('--url', required=True, help='Public arXiv URL or local UTF-8 text/metadata JSON file')
    explain.add_argument('--level', default='beginner', help='Host teaching hint; does not change offline extraction.')
    explain.add_argument('--language', default='zh')
    explain.add_argument('--text-file', help='User supplied UTF-8 body paragraphs; disables URL fetching')
    explain.add_argument('--json', action='store_true')
    research = subparsers.add_parser("research", help="Study a version-pinned local research case.")
    research_sub = research.add_subparsers(dest="research_command", required=True)
    inspect = research_sub.add_parser("inspect", help="Check a case manifest and its evidence anchors offline.")
    inspect.add_argument("manifest", type=Path)
    inspect.add_argument("--language", choices=("zh", "en"), default="zh")
    inspect.add_argument("--json", action="store_true")
    inspect.add_argument("--show-excerpts", action="store_true", help="Include short local source excerpts.")
    guide = research_sub.add_parser("guide", help="Explain likely questions or practice without seeing answers.")
    guide.add_argument("manifest", type=Path)
    guide.add_argument("guide", type=Path, help="Curated, revision-pinned question deck")
    guide.add_argument("--language", choices=("zh", "en"), default="zh")
    guide.add_argument("--mode", choices=("explain", "hr", "technical"), default="explain")
    guide.add_argument("--profile", type=Path, help="Optional local, user-approved learner profile")
    guide.add_argument("--question", help="Select one question ID")
    guide.add_argument("--interactive", action="store_true", help="Reveal a worked answer only after a local reply")
    guide.add_argument("--json", action="store_true")
    return parser


def _research_inspect(args: argparse.Namespace) -> int:
    from fields_study_flow.research_case import inspect_case, render_case

    result = inspect_case(args.manifest, show_excerpts=args.show_excerpts)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_case(result, language=args.language))
    return 0


def _research_guide(args: argparse.Namespace) -> int:
    from fields_study_flow.research_guide import build_guide, render_guide

    if args.interactive and (args.mode == "explain" or args.json):
        raise ValueError("--interactive requires hr or technical mode and plain text")
    kwargs = {"language": args.language, "question_id": args.question, "profile": args.profile}
    result = build_guide(args.manifest, args.guide, mode=args.mode, **kwargs)
    if args.interactive and len(result["items"]) != 1:
        raise ValueError("--interactive requires selecting one question with --question")
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_guide(result))
    if args.interactive:
        item = result["items"][0]
        if item["state"] != "ready":
            return 0
        prompt = "你的回答（留空跳过，不保存）： " if args.language == "zh" else "Your answer (blank skips; not saved): "
        print(prompt, end="", flush=True)
        answer = sys.stdin.readline(4097)
        if len(answer) > 4096:
            raise ValueError("Answer is too long for one practice turn")
        if answer.strip():
            verified = build_guide(args.manifest, args.guide, language=args.language, mode="explain",
                                   profile=args.profile, question_id=item["id"])
            if (verified["manifest_sha256"] != result["manifest_sha256"] or
                    verified["guide_sha256"] != result["guide_sha256"] or
                    verified["items"][0].get("question") != item.get("question")):
                raise ValueError("Question or manifest changed; start a fresh practice turn")
            print("\n" + render_guide(verified))
    return 0


def _explain_paper(args: argparse.Namespace) -> int:
    import re
    from fields_study_flow.mcp_tools import explainPaper
    metadata, paragraphs, url = None, [], args.url
    if '://' not in url:
        source = Path(url)
        content = source.read_text(encoding='utf-8-sig')
        if source.suffix.lower() == '.json':
            metadata = json.loads(content)
        else:
            paragraphs = re.split(r'\n\s*\n', content)
        url = None
    if args.text_file:
        paragraphs.extend(re.split(r'\n\s*\n', Path(args.text_file).read_text(encoding='utf-8-sig')))
    result = explainPaper(url, metadata, paragraphs or None, args.level, args.language)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else result['text'])
    return 0


def _roadmap(args: argparse.Namespace) -> int:
    profile = LearnerProfile(
        goal=args.goal,
        output_language=normalize_output_language(args.output_language),
        resource_language_preference=normalize_resource_language_preference(args.resource_language),
        known_topics=args.known_topic,
        levels=_parse_levels(args.level),
        weekly_hours=args.weekly_hours,
        target_date=args.target_date,
    )
    registry = SourceRegistry.default()
    from fields_study_flow.sources_adapters import SearchService
    selected_sources = sorted(
        _parse_sources(args.sources, source_policy=args.source_policy, offline=not args.live)
    ) or None
    retrieval = SearchService().search(
        args.goal,
        selected_sources,
        filters={"source_policy": args.source_policy},
        offline=not args.live,
    )
    resources = [Resource(**r) for r in retrieval['resources']]
    ranked = rank_resources(resources, profile)
    roadmap = build_roadmap(profile, ranked)
    roadmap['retrieval'] = {k: v for k, v in retrieval.items() if k != 'resources'}
    print(f"Retrieval: {retrieval['mode']}; {retrieval['degraded']}", file=sys.stderr)
    write_outputs(Path(args.output_dir), profile, ranked, roadmap, registry.snapshot())
    print(Path(args.output_dir).resolve())
    return 0


def _paper(args: argparse.Namespace) -> int:
    target_resource = _paper_resource_from_url(args.url)
    clean_url = target_resource.url
    profile = LearnerProfile(
        goal=f"{args.goal}: {clean_url}",
        output_language=normalize_output_language(args.output_language),
        resource_language_preference=normalize_resource_language_preference(args.resource_language),
        levels={"paper_reading": "beginner"},
    )
    registry = SourceRegistry.default()
    resources = [target_resource]
    resources.extend(offline_resources_for_goal(f"{args.goal} {clean_url} {_paper_topic_hint(clean_url)}"))
    if not args.with_videos:
        resources = [resource for resource in resources if resource.type != "video"]
    ranked = rank_resources(resources, profile)
    roadmap = build_roadmap(profile, ranked)
    write_outputs(Path(args.output_dir), profile, ranked, roadmap, registry.snapshot())
    print(Path(args.output_dir).resolve())
    return 0


def _ingest_url(args: argparse.Namespace) -> int:
    print(json.dumps(ingestUrl(args.url, args.source_hint, fetchMetadata=args.fetch_metadata), ensure_ascii=False, indent=2))
    return 0


def _discover_sources(args: argparse.Namespace) -> int:
    registry = SourceRegistry.default()
    sources = registry.discover(language_preference=args.language, source_policy=args.source_policy)
    payload = [
        {
            **source.to_dict(),
            "adapter_status": adapter_status(source.id),
            "adapter_mode": adapter_mode(source.id),
        }
        for source in sources
    ]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _export(args: argparse.Namespace) -> int:
    source = Path(args.input)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if args.format == "json":
        target = output_dir / "roadmap.json"
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    elif args.format == "markdown":
        data = json.loads(source.read_text(encoding="utf-8"))
        from fields_study_flow.roadmap import render_markdown

        target = output_dir / "roadmap.md"
        target.write_text(render_markdown(data), encoding="utf-8")
    else:
        import csv

        data = json.loads(source.read_text(encoding="utf-8"))
        target = output_dir / "anki.csv"
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["front", "back"])
            for phase in data.get("phases", []):
                for resource in phase.get("resources", []):
                    writer.writerow([resource["title"], resource["why_recommended"]])
    print(target.resolve())
    return 0


def _parse_sources(value: str, source_policy: str = "open", *, offline: bool = True) -> set[str]:
    if source_policy not in VALID_SOURCE_POLICIES:
        raise ValueError(
            f"Unsupported source policy: {source_policy}. Expected one of: {', '.join(sorted(VALID_SOURCE_POLICIES))}."
        )
    cleaned = value.strip()
    if not cleaned or cleaned.lower() == "auto":
        return set()
    return set(
        resolve_requested_sources(
            cleaned.split(","),
            source_policy=source_policy,
            allow_wildcards=True,
            allow_offline_categories=offline,
        )
    )


def _parse_levels(values: list[str]) -> dict[str, str]:
    levels: dict[str, str] = {}
    for value in values:
        if "=" not in value or not value.split("=", 1)[0].strip():
            raise ValueError('--level must be domain=beginner|familiar|advanced')
        key, level = value.split("=", 1)
        levels[key.strip()] = level.strip()
    return levels


def _paper_resource_from_url(url: str) -> Resource:
    host = normalized_public_host(url)
    sanitized_url = _strip_sensitive_query_params(url)
    is_arxiv = host in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}
    hint = _paper_topic_hint(sanitized_url)
    title = "Target paper"
    concepts: list[str] = ["paper reading"]
    if "1706.03762" in sanitized_url:
        title = "Attention Is All You Need"
        concepts.extend(["transformer", "self attention"])
    elif hint:
        concepts.append(hint)
    return Resource(
        title=title,
        url=sanitized_url,
        source="arxiv" if is_arxiv else "user-paper",
        type="paper",
        language="en",
        difficulty="advanced",
        concepts=concepts,
        estimated_time="4-8h",
        trust_score=0.95 if is_arxiv else 0.7,
        why_recommended="Target paper for the deep-reading route.",
        license_or_access_note="User-provided paper URL. Link and summarize; do not copy long copyrighted passages.",
        metadata={"target_paper": True},
    )


def _paper_topic_hint(url: str) -> str:
    lowered = url.lower()
    if "1706.03762" in lowered or "attention" in lowered:
        return "transformer"
    if "diffusion" in lowered:
        return "diffusion"
    if "ppo" in lowered or "trpo" in lowered:
        return "ppo"
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
