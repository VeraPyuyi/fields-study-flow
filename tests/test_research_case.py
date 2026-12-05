from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from fields_study_flow.cli import main
from fields_study_flow.research_case import inspect_case

_FIXTURE = Path(__file__).resolve().parent.parent / "examples/research-case/ecology"


@pytest.fixture
def local_case(tmp_path):
    path = tmp_path / "case"
    shutil.copytree(_FIXTURE, path)
    manifest = path / "case.json"
    return manifest, json.loads(manifest.read_text(encoding="utf-8"))


def _save(manifest, data):
    manifest.write_text(json.dumps(data), encoding="utf-8")


def _replace(manifest, data, index, body):
    art = data["artifacts"][index]
    (manifest.parent / art["path"]).write_bytes(body)
    art["sha256"] = hashlib.sha256(body).hexdigest()
    _save(manifest, data)


def test_cli_offline_case_no_excerpts_by_default(capsys):
    assert main(["research", "inspect", str(_FIXTURE / "case.json"), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["scientific_validity"] == "not_assessed"
    assert result["relations_source"] == "manifest"
    assert result["source_content_untrusted"] is True
    assert [c["evidence_state"] for c in result["claims"]] == ["artifact_linked", "challenged"]
    assert all("excerpt" not in ref for claim in result["claims"] for ref in claim["evidence"])
    assert all(art["status"] == "matched" for art in result["artifacts"])


def test_cli_opt_in_local_excerpt_flag_and_language(capsys):
    args = ["research", "inspect", str(_FIXTURE / "case.json"), "--show-excerpts"]
    assert main(args + ["--language", "en"]) == 0
    text = capsys.readouterr().out
    assert "Offline research evidence card" in text
    assert '"10"' in text and '"8"' in text
    assert main(args) == 0
    assert "挑战锚点可定位" in capsys.readouterr().out


def test_cli_invalid_input_is_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["research", "inspect", str(tmp_path / "missing.json")])
    assert exc.value.code == 2
    assert "Expected a regular file" in capsys.readouterr().err


def test_missing_artifacts_and_version_mismatch_are_not_evidence(local_case):
    manifest, _ = local_case
    (manifest.parent / "results.tsv").write_text("changed", encoding="utf-8")
    (manifest.parent / "method.md").unlink()
    result = inspect_case(manifest, show_excerpts=True)
    assert [a["status"] for a in result["artifacts"]] == ["matched", "version_mismatch", "missing"]
    assert [c["evidence_state"] for c in result["claims"]] == ["insufficient", "insufficient"]
    assert result["claims"][0]["unresolved_anchors"] == 2
    assert all("excerpt" not in ref for ref in result["claims"][0]["evidence"])
    assert result["claims"][1]["evidence"][0]["relation"] == "mentions"


def test_conflicting_manifest_relations_and_unresolved_anchors_stay_visible(local_case):
    manifest, data = local_case
    refs = data["claims"][0]["evidence"]
    refs[1]["relation"] = "challenges"
    missing = copy.deepcopy(refs[0])
    missing["anchor"]["column"] = "unknown_column"
    refs.append(missing)
    _save(manifest, data)
    claim = inspect_case(manifest)["claims"][0]
    assert claim["evidence_state"] == "conflicting"
    assert claim["unresolved_anchors"] == 1
    assert claim["evidence"][-1]["anchor_status"] == "invalid_or_empty_anchor"


def test_out_of_range_and_empty_anchors_do_not_count(local_case):
    manifest, data = local_case
    ref = data["claims"][1]["evidence"][1]
    ref["anchor"] = {"line": 100}
    _save(manifest, data)
    claim = inspect_case(manifest)["claims"][1]
    assert claim["evidence_state"] == "insufficient"
    assert claim["evidence"][1]["anchor_status"] == "invalid_or_empty_anchor"
    ref["anchor"] = {"line": 2}
    _save(manifest, data)
    assert inspect_case(manifest)["claims"][1]["evidence"][1]["anchor_status"] == "invalid_or_empty_anchor"


def test_tsv_uses_logical_data_records_not_physical_lines(local_case):
    manifest, data = local_case
    _replace(manifest, data, 1, b'park\tshade\tmean_visits\nx\t"a\nb"\t10\ny\tshade\t8\n')
    result = inspect_case(manifest, show_excerpts=True)
    assert [e["excerpt"] for e in result["claims"][0]["evidence"]] == ["10", "8"]


@pytest.mark.parametrize("body", [b"same\tsame\na\tb\n", b"x\ty\na\n", b'x\ty\na\t"unclosed\n'])
def test_malformed_table_does_not_create_evidence(local_case, body):
    manifest, data = local_case
    _replace(manifest, data, 1, body)
    result = inspect_case(manifest)
    assert result["artifacts"][1]["status"] == "invalid_tsv"
    assert result["claims"][0]["evidence_state"] == "insufficient"


def test_excerpt_limit_applies_after_locator_validation(local_case):
    manifest, data = local_case
    _replace(manifest, data, 0, ("a\nb\n" + "字" * 1000).encode())
    result = inspect_case(manifest, show_excerpts=True)
    ref = result["claims"][1]["evidence"][0]
    assert ref["excerpt"] == "字" * 240
    assert ref["excerpt_truncated"] is True


@pytest.mark.parametrize("body,status", [
    (b"\xff", "invalid_utf8"), (b"x" * 262_145, "too_large"),
])
def test_unreadable_artifact_states_are_explicit(local_case, body, status):
    manifest, data = local_case
    _replace(manifest, data, 0, body)
    result = inspect_case(manifest)
    assert result["artifacts"][0]["status"] == status


def test_unused_artifact_is_not_opened(local_case, monkeypatch):
    from fields_study_flow import research_case

    manifest, data = local_case
    data["claims"].pop()
    _save(manifest, data)
    before = research_case._read_artifact
    read = []

    def observe(root, art):
        read.append(art.path)
        return before(root, art)

    monkeypatch.setattr(research_case, "_read_artifact", observe)
    result = inspect_case(manifest)
    assert read == ["results.tsv"]
    assert result["artifacts"][0]["status"] == "not_requested"


@pytest.mark.parametrize("path", ["../other.md", "/other.md", "nested/../../other.md", "C:/other.md", "remote.csv"])
def test_path_selection_stays_under_case_root(local_case, path):
    manifest, data = local_case
    data["artifacts"][0]["path"] = path
    _save(manifest, data)
    with pytest.raises(ValueError, match="relative Markdown/TSV"):
        inspect_case(manifest)


def test_symlinked_artifact_not_read(local_case):
    manifest, data = local_case
    source = manifest.parent / "draft.md"
    copy_path = manifest.parent / "copy.md"
    source.rename(copy_path)
    try:
        source.symlink_to(copy_path)
    except OSError:
        pytest.skip("Symlink creation is unavailable")
    result = inspect_case(manifest, show_excerpts=True)
    assert result["artifacts"][0]["status"] == "disallowed_path"
    assert "excerpt" not in result["claims"][1]["evidence"][0]


@pytest.mark.parametrize("change,expected", [
    ("schema", "Unsupported research case"),
    ("duplicate", "unique claim IDs"),
    ("unknown", "undeclared artifact"),
    ("invalid_number", "positive 1-based"),
])
def test_manifest_contract(local_case, change, expected):
    manifest, data = local_case
    if change == "schema":
        data["schema_version"] = True
    elif change == "duplicate":
        data["claims"].append(data["claims"][0])
    elif change == "unknown":
        data["claims"][0]["evidence"][0]["artifact"] = "unknown"
    else:
        data["claims"][0]["evidence"][0]["anchor"]["row"] = True
    _save(manifest, data)
    with pytest.raises(ValueError, match=expected):
        inspect_case(manifest)


def test_manifest_rejects_duplicate_json_keys(local_case):
    manifest, _ = local_case
    manifest.write_bytes(b'{"schema_version":1,"schema_version":2}')
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        inspect_case(manifest)


def test_markdown_anchors_count_physical_lines_across_newline_styles(local_case):
    manifest, data = local_case
    _replace(manifest, data, 0, "header\r\nline\u2028separator\r\nclaim\r\n".encode())
    result = inspect_case(manifest, show_excerpts=True)
    assert result["claims"][1]["evidence"][0]["excerpt"] == "claim"
