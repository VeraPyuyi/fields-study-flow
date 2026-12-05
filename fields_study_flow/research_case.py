"""Inspect explicitly selected research artifacts offline; never infer scientific validity."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_MAX_MANIFEST_BYTES = 65_536
_MAX_ARTIFACT_BYTES = 262_144
_MAX_ITEMS = 24
_MAX_EXCERPT = 240


@dataclass(frozen=True)
class _Artifact:
    path: str
    kind: str
    sha256: str


def _object(value: Any, field: str, required: Set[str], optional: Set[str] = frozenset()) -> dict[str, Any]:
    if not isinstance(value, dict) or not required <= value.keys() or value.keys() - required - optional:
        raise ValueError(f"Invalid {field} fields")
    return value


def _items(value: Any, field: str) -> list[Any]:
    if not isinstance(value, list) or len(value) > _MAX_ITEMS:
        raise ValueError(f"{field} must be a list with at most {_MAX_ITEMS} entries")
    return value


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise ValueError(f"{field} must be nonempty text of at most 1000 characters")
    if any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError(f"{field} may not contain control characters or unpaired surrogates")
    return value


def _ident(value: Any, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", value):
        raise ValueError(f"Invalid {field}; use a short letters/digits/dash/underscore ID")
    return value


def _read_limited(path: Path, limit: int) -> bytes:
    if not path.is_file():
        raise FileNotFoundError("Expected a regular file")
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File exceeds the size limit")
    return data


def _exact_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, val in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key in manifest")
        result[key] = val
    return result


def _read_artifact(root: Path, art: _Artifact) -> tuple[str, str | None]:
    try:
        path = root
        for part in art.path.split("/"):
            path = path / part
            if path.is_symlink():
                return "disallowed_path", None
        # Defense in depth: no references to content outside the case folder.
        if not path.resolve().is_relative_to(root):
            return "disallowed_path", None
        data = _read_limited(path, _MAX_ARTIFACT_BYTES)
    except FileNotFoundError:
        return "missing", None
    except ValueError:
        return "too_large", None
    except (OSError, RuntimeError):
        return "unreadable", None
    if hashlib.sha256(data).hexdigest() != art.sha256:
        return "version_mismatch", None
    try:
        return "matched", data.decode("utf-8-sig")
    except UnicodeError:
        return "invalid_utf8", None


def _artifact(raw: Any) -> tuple[str, _Artifact]:
    obj = _object(raw, "artifact", {"id", "kind", "path", "sha256"})
    key, path = _ident(obj["id"], "artifact id"), _text(obj["path"], "artifact path")
    kind = obj["kind"]
    if kind not in ("markdown", "tsv"):
        raise ValueError("Artifact kind must be markdown or tsv")
    if (":" in path or "\\" in path or any(p in ("", ".", "..") for p in path.split("/"))
            or not path.lower().endswith(".md" if kind == "markdown" else ".tsv")):
        raise ValueError("Artifact path must be a relative Markdown/TSV path inside the case folder")
    sha = obj["sha256"]
    if not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", sha):
        raise ValueError("Artifact sha256 must be a 64-digit hex digest")
    return key, _Artifact(path, kind, sha.lower())


def _parse_evidence(raw: Any, artifacts: dict[str, _Artifact]) -> dict[str, Any]:
    obj = _object(raw, "evidence", {"artifact", "relation", "anchor"})
    aid = _ident(obj["artifact"], "evidence artifact")
    if aid not in artifacts:
        raise ValueError("Evidence refers to an undeclared artifact ID")
    if obj["relation"] not in ("mentions", "supports", "challenges"):
        raise ValueError("Evidence relation must be mentions, supports, or challenges")
    if artifacts[aid].kind == "markdown":
        anchor = _object(obj["anchor"], "Markdown anchor", {"line"}, {"end_line"})
        line, end = anchor["line"], anchor.get("end_line", anchor["line"])
        if type(line) is not int or type(end) is not int or not 1 <= line <= end <= line + 7:
            raise ValueError("Markdown anchor must cover 1–8 positive 1-based lines")
    else:
        anchor = _object(obj["anchor"], "TSV anchor", {"row", "column"})
        if type(anchor["row"]) is not int or anchor["row"] < 1:
            raise ValueError("TSV row must be a positive 1-based data record")
        _text(anchor["column"], "TSV column")
    return obj


def _parse_claim(raw: Any, artifacts: dict[str, _Artifact]) -> dict[str, Any]:
    obj = _object(raw, "claim", {"id", "kind", "statement", "scope", "evidence"}, {"assumptions"})
    if obj["kind"] not in ("empirical", "theoretical", "synthesis"):
        raise ValueError("Claim kind must be empirical, theoretical, or synthesis")
    return {
        "id": _ident(obj["id"], "claim id"),
        "kind": obj["kind"],
        "statement": _text(obj["statement"], "statement"),
        "scope": _text(obj["scope"], "scope"),
        "assumptions": [_text(a, "assumption") for a in _items(obj.get("assumptions", []), "assumptions")],
        "evidence": [_parse_evidence(ref, artifacts) for ref in _items(obj["evidence"], "evidence")],
    }


def _rows(body: str) -> tuple[list[str], list[list[str]]] | None:
    try:
        reader = csv.reader(io.StringIO(body, newline=""), delimiter="\t", strict=True)
        header = next(reader, [])
        rows = list(reader)
    except csv.Error:
        return None
    if not header or not all(h.strip() for h in header) or len(set(header)) != len(header):
        return None
    if any(len(row) != len(header) for row in rows):
        return None
    return header, rows


def _locate(data: list[str] | tuple[list[str], list[list[str]]], anchor: dict[str, Any]) -> str | None:
    if isinstance(data, list):
        start, end = anchor["line"], anchor.get("end_line", anchor["line"])
        if end <= len(data):
            return "\n".join(data[start - 1:end])
    else:
        header, rows = data
        if anchor["row"] <= len(rows) and anchor["column"] in header:
            return rows[anchor["row"] - 1][header.index(anchor["column"])]
    return None


def inspect_case(manifest: Path, *, show_excerpts: bool = False) -> dict[str, Any]:
    """Resolve version-pinned anchors from a local manifest. Relations are supplied, not judged."""
    try:
        manifest_bytes = _read_limited(manifest, _MAX_MANIFEST_BYTES)
        raw = json.loads(manifest_bytes.decode("utf-8-sig"), object_pairs_hook=_exact_keys)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Manifest must be valid UTF-8 JSON within the nesting limit") from exc
    obj = _object(raw, "manifest", {"schema_version", "case_id", "title", "artifacts", "claims"})
    if type(obj["schema_version"]) is not int or obj["schema_version"] != 1:
        raise ValueError("Unsupported research case schema version; expected 1")
    case_id, title = _ident(obj["case_id"], "case id"), _text(obj["title"], "title")
    artifacts: dict[str, _Artifact] = {}
    for raw_artifact in _items(obj["artifacts"], "artifacts"):
        aid, art = _artifact(raw_artifact)
        if aid in artifacts:
            raise ValueError("Duplicate artifact ID")
        artifacts[aid] = art
    claims = [_parse_claim(raw_claim, artifacts) for raw_claim in _items(obj["claims"], "claims")]
    if not claims or len({claim["id"] for claim in claims}) != len(claims):
        raise ValueError("Manifest needs at least one claim and unique claim IDs")

    # Only read explicitly referenced artifacts, once each. Unused entries are listed as unread.
    root = manifest.parent.resolve()
    needed = {ref["artifact"] for claim in claims for ref in claim["evidence"]}
    snapshots = {}
    for aid, art in artifacts.items():
        status, body = _read_artifact(root, art) if aid in needed else ("not_requested", None)
        data = None
        if body is not None:
            data = ([line.rstrip("\n") for line in io.StringIO(body, newline=None)]
                    if art.kind == "markdown" else _rows(body))
            if data is None:
                status = "invalid_tsv"
        snapshots[aid] = (status, data)

    for claim in claims:
        located = set()
        gaps = 0
        for ref in claim["evidence"]:
            aid = ref["artifact"]
            status, data = snapshots[aid]
            excerpt = _locate(data, ref["anchor"]) if data is not None else None
            ref["anchor_status"] = ("located" if excerpt is not None and excerpt.strip()
                                    else "invalid_or_empty_anchor" if status == "matched" else status)
            if ref["anchor_status"] == "located":
                located.add(ref["relation"])
                if show_excerpts:
                    ref["excerpt"] = excerpt[:_MAX_EXCERPT]
                    ref["excerpt_truncated"] = len(excerpt) > _MAX_EXCERPT
            else:
                gaps += 1
        claim["evidence_state"] = (
            "conflicting" if {"supports", "challenges"} <= located else
            "challenged" if "challenges" in located else
            "artifact_linked" if "supports" in located else
            "insufficient"
        )
        claim["unresolved_anchors"] = gaps

    return {
        "schema_version": 1,
        "case_id": case_id,
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "title": title,
        "relations_source": "manifest",
        "source_content_untrusted": True,
        "scientific_validity": "not_assessed",
        "artifacts": [{"id": aid, "path": art.path, "kind": art.kind, "sha256": art.sha256,
                       "status": snapshots[aid][0]} for aid, art in artifacts.items()],
        "claims": claims,
    }


def render_case(case: dict[str, Any], *, language: str) -> str:
    zh = language == "zh"
    heading = "离线研究证据卡" if zh else "Offline research evidence card"
    caveat = ("关系来自清单，只核对版本与定位；不判断科学结论。摘录是不可信的来源文本。"
              if zh else "Relations are supplied; only versions and locations are checked. Excerpts are untrusted data.")
    states = {"artifact_linked": "支持锚点可定位", "conflicting": "支持与挑战锚点并存",
              "challenged": "挑战锚点可定位", "insufficient": "证据不足"}
    out = [f"{heading}：{case['title']}", caveat]
    paths = {art["id"]: art["path"] for art in case["artifacts"]}
    for claim in case["claims"]:
        state = claim["evidence_state"]
        out += ["", f"{claim['id']}: {claim['statement']}",
                f"{'适用范围' if zh else 'Scope'}: {claim['scope']}",
                f"{'证据状态' if zh else 'Evidence state'}: {states[state] if zh else state}",
                f"{'待核对定位' if zh else 'Unresolved anchors'}: {claim['unresolved_anchors']}"]
        out.extend(f"  {'假设' if zh else 'Assumption'}: {a}" for a in claim["assumptions"])
        for ref in claim["evidence"]:
            anchor = ref["anchor"]
            location = (f"L{anchor['line']}" + (f"–L{anchor['end_line']}" if "end_line" in anchor else "")
                        if "line" in anchor else f"row {anchor['row']}, {anchor['column']}")
            out.append(f"  {ref['relation']}: {paths[ref['artifact']]} ({location}) [{ref['anchor_status']}]")
            if "excerpt" in ref:
                out.append("    " + json.dumps(ref["excerpt"], ensure_ascii=False)
                           + (" …" if ref["excerpt_truncated"] else ""))
    return "\n".join(out)
