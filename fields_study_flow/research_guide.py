"""Render version-pinned, human-curated teaching and interview material offline."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from fields_study_flow.research_case import _exact_keys, _ident, _items, _object, _read_limited, _text, inspect_case


def _parse(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_exact_keys)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Expected a bounded UTF-8 JSON file") from exc


def _localized(raw: Any, field: str, language: str) -> str:
    obj = _object(raw, field, {"zh", "en"})
    for key in ("zh", "en"):
        _text(obj[key], field)
    return obj[language]


def _levels(path: Path | None, today: date) -> dict[str, str]:
    if path is None:
        return {}
    profile = _object(_parse(_read_limited(path, 16_384)), "learner profile", set(), {"current", "history"})
    history: dict[str, tuple[date, set[str]]] = {}
    for raw in _items(profile.get("history", []), "profile history"):
        entry = _object(raw, "profile history item", {"topic", "level", "as_of", "basis"})
        topic = _ident(entry["topic"], "profile topic")
        if entry["level"] not in ("familiar", "needs_basics", "unknown") or entry["basis"] not in (
            "self_report", "worked_example", "independent_attempt"
        ):
            raise ValueError("Invalid profile level or basis")
        as_of = date.fromisoformat(_text(entry["as_of"], "profile date"))
        if not 0 <= (today - as_of).days <= 180:
            continue
        # Assisted work alone does not establish familiarity.
        level = "unknown" if entry["basis"] == "worked_example" and entry["level"] == "familiar" else entry["level"]
        if topic not in history or as_of > history[topic][0]:
            history[topic] = (as_of, {level})
        elif as_of == history[topic][0]:
            history[topic][1].add(level)
    levels = {topic: next(iter(values)) if len(values) == 1 else "unknown"
              for topic, (_, values) in history.items()}
    current = profile.get("current", {})
    if not isinstance(current, dict) or len(current) > 24:
        raise ValueError("Profile current must be an object with at most 24 topics")
    for key, value in current.items():
        topic = _ident(key, "profile topic")
        if value not in ("familiar", "needs_basics", "unknown"):
            raise ValueError("Invalid current profile level")
        levels[topic] = value
    return levels


def build_guide(manifest: Path, guide: Path, *, language: str = "zh", mode: str = "explain",
                question_id: str | None = None, profile: Path | None = None,
                expected_digests: tuple[str, str] | None = None) -> dict[str, Any]:
    if language not in ("zh", "en") or mode not in ("explain", "hr", "technical"):
        raise ValueError("Unsupported guide mode or language")
    case = inspect_case(manifest)
    title = case["title"]
    claims = {claim["id"]: claim for claim in case["claims"]}
    manifest_sha = case["manifest_sha256"]
    paths = {artifact["id"]: artifact["path"] for artifact in case["artifacts"]}
    guide_bytes = _read_limited(guide, 65_536)
    guide_sha = hashlib.sha256(guide_bytes).hexdigest()
    if expected_digests is not None and expected_digests != (manifest_sha, guide_sha):
        raise ValueError("Guide or manifest changed; start a fresh practice turn")
    deck = _object(_parse(guide_bytes), "guide", {"schema_version", "case_id", "manifest_sha256", "items"})
    if type(deck["schema_version"]) is not int or deck["schema_version"] != 1:
        raise ValueError("Unsupported guide schema version")
    if deck["case_id"] != case["case_id"] or deck["manifest_sha256"] != manifest_sha:
        raise ValueError("Guide belongs to a different case or manifest revision; review the guide against this version")
    levels = _levels(profile, date.today()) if mode == "explain" else {}
    parsed = []
    ids = set()
    for raw in _items(deck["items"], "guide items"):
        item = _object(raw, "guide item", {
            "id", "role", "topic", "claim_ids", "question", "tests", "intuition", "worked_answer",
        })
        qid = _ident(item["id"], "guide question id")
        if qid in ids:
            raise ValueError("Duplicate guide question ID")
        ids.add(qid)
        role = item["role"]
        if role not in ("hr", "technical"):
            raise ValueError("Guide role must be hr or technical")
        topic = _ident(item["topic"], "guide topic")
        refs = [_ident(value, "guide claim ID") for value in _items(item["claim_ids"], "guide claims")]
        if not refs or any(ref not in claims for ref in refs) or len(set(refs)) != len(refs):
            raise ValueError("Guide must reference distinct known claims")
        question = _localized(item["question"], "guide question", language)
        tests = _localized(item["tests"], "what it tests", language)
        intuition = _localized(item["intuition"], "teaching intuition", language)
        answer = _localized(item["worked_answer"], "worked answer", language)
        if (mode != "explain" and role != mode) or (question_id is not None and qid != question_id):
            continue
        item_out: dict[str, Any] = {"id": qid, "role": role, "question": question}
        missing = [ref for ref in refs if claims[ref]["unresolved_anchors"] or
                   claims[ref]["evidence_state"] in ("insufficient", "conflicting")]
        item_out["state"] = "blocked_by_evidence" if missing else "ready"
        if missing:
            # The question may quote a result that can no longer be located.
            item_out.pop("question")
            item_out["unavailable_claims"] = missing
        elif mode == "explain":
            level = levels.get(topic, "unknown")
            item_out.update(tests=tests, worked_answer=answer, claim_ids=refs)
            # Carry exact located references and their declared direction into
            # teaching/reveal output, not the question-only mock.
            item_out["claim_evidence"] = [
                {"id": ref, "scope": claims[ref]["scope"],
                 "evidence_state": claims[ref]["evidence_state"],
                 "anchors": [
                     {"path": paths[link["artifact"]], "relation": link["relation"],
                      "anchor": link["anchor"]}
                     for link in claims[ref]["evidence"]
                     if link["anchor_status"] == "located"
                 ]}
                for ref in refs
            ]
            if level != "familiar":
                item_out["intuition"] = intuition
        parsed.append(item_out)
    if not parsed:
        raise ValueError("No questions match the selected mode and question")
    return {"case_id": case["case_id"], "manifest_sha256": manifest_sha, "title": title,
            "guide_sha256": guide_sha,
            "mode": mode, "language": language, "items": parsed, "assessment": "not_run",
            "relations_source": "manifest", "scientific_validity": "not_assessed"}


def render_guide(result: dict[str, Any]) -> str:
    zh = result["language"] == "zh"
    out = [f"{'研究讲解' if result['mode'] == 'explain' and zh else 'Research guide' if not zh else '模拟面试'}: {result['title']}"]
    if result["mode"] == "explain":
        out.append("证据关系由清单提供，仅核对版本与定位；不判断科学结论或个人贡献。" if zh else
                   "Evidence relations are supplied by the manifest; versions and locations are checked, "
                   "not scientific validity or personal contributions.")
    states = {"artifact_linked": "支持锚点可定位", "challenged": "挑战锚点可定位"}
    relations = {"supports": "支持", "challenges": "挑战", "mentions": "提及"}
    for item in result["items"]:
        if item["state"] != "ready":
            refs = ", ".join(item["unavailable_claims"])
            out.append(f"\n[{item['role']}] {item['id']}: " +
                       (f"证据待核对（{refs}），暂不展示题目或答案。" if zh
                        else f"Evidence needs review ({refs}); question and answer withheld."))
            continue
        out.append(f"\n[{item['role']}] {item['question']}")
        if "intuition" in item:
            out.append(("先想象一下：" if zh else "Start with a picture: ") + item["intuition"])
        if "tests" in item:
            out.append(("在考什么：" if zh else "What it tests: ") + item["tests"])
            out.append(("怎么答：" if zh else "Worked answer: ") + item["worked_answer"])
            out.append("证据定位：" if zh else "Claim references:")
            for evidence in item["claim_evidence"]:
                state = evidence["evidence_state"]
                out.append(f"  {evidence['id']} [{states[state] if zh else state}]")
                out.append(f"    {'范围' if zh else 'Scope'}: {evidence['scope']}")
                for link in evidence["anchors"]:
                    anchor = link["anchor"]
                    if "line" in anchor:
                        loc = f"L{anchor['line']}"
                        if "end_line" in anchor and anchor["end_line"] != anchor["line"]:
                            loc += f"–L{anchor['end_line']}"
                    else:
                        loc = (f"第 {anchor['row']} 数据行" if zh else f"data row {anchor['row']}")
                        loc += f", {anchor['column']}"
                    relation = link["relation"]
                    out.append(f"    {relations[relation] if zh else relation}: {link['path']} ({loc})")
    return "\n".join(out)
