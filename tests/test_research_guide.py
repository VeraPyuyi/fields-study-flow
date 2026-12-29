from __future__ import annotations

import io
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from fields_study_flow.cli import main
from fields_study_flow.research_guide import build_guide

_BASE = Path(__file__).resolve().parent.parent / "examples/research-case"


def _files(name="ecology"):
    root = _BASE / name
    return root / "case.json", root / "guide.json"


def _args(name="ecology"):
    return ["research", "guide", *(str(p) for p in _files(name))]


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_direct_default_includes_two_roles_and_worked_answers(capsys):
    assert main(_args() + ["--json"]) == 0
    obj = json.loads(capsys.readouterr().out)
    assert obj["mode"] == "explain" and obj["assessment"] == "not_run"
    assert {item["role"] for item in obj["items"]} == {"hr", "technical"}
    assert all({"question", "intuition", "tests", "worked_answer", "claim_ids"} <= item.keys()
               for item in obj["items"])
    contribution = next(i for i in obj["items"] if i["id"] == "personal-contribution")
    assert "不能证明你做过" in contribution["worked_answer"]


@pytest.mark.parametrize("role", ["hr", "technical"])
def test_mock_only_releases_questions(role, capsys):
    assert main(_args() + ["--mode", role, "--json"]) == 0
    obj = json.loads(capsys.readouterr().out)
    assert obj["assessment"] == "not_run"
    assert all(item["role"] == role for item in obj["items"])
    assert all(set(item) == {"id", "role", "question", "state"} for item in obj["items"])


def test_interactive_reveals_after_reply_without_echoing_it(monkeypatch, capsys):
    phrases = []

    class Input:
        def readline(self, size):
            phrases.append(capsys.readouterr().out)
            return "I would look at the two plots inside each park.\n"

    monkeypatch.setattr("sys.stdin", Input())
    assert main(_args("ecology-randomized") + ["--mode", "technical", "--question", "what-changed",
                                              "--interactive", "--language", "en"]) == 0
    after = capsys.readouterr().out
    assert "What can you now say?" in phrases[0] and "Worked answer:" not in phrases[0]
    assert "averaging −2 visits" in after and "I would" not in after


@pytest.mark.parametrize("reply", ["\n", ""])
def test_blank_or_eof_does_not_reveal(reply, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(reply))
    assert main(_args() + ["--mode", "technical", "--question", "same-means", "--interactive"]) == 0
    assert "怎么答" not in capsys.readouterr().out


def test_profile_only_changes_scaffolding_and_latest_wins(tmp_path):
    today = date.today().isoformat()
    default = build_guide(*_files(), question_id="same-means")["items"][0]
    profile = _write(tmp_path / "profile.json", {
        "history": [{"topic": "causal-design", "level": "needs_basics", "basis": "self_report", "as_of": today}],
        "current": {"causal-design": "familiar"},
    })
    adapted = build_guide(*_files(), question_id="same-means", profile=profile)["items"][0]
    assert "intuition" in default
    assert adapted == {k: v for k, v in default.items() if k != "intuition"}


@pytest.mark.parametrize("scenario", ["stale", "future", "contradictory", "assisted"])
def test_profile_stale_conflicting_or_assisted_stays_unknown(scenario, tmp_path):
    ago = {"stale": 181, "future": -1}.get(scenario, 0)
    at = (date.today() - timedelta(days=ago)).isoformat()
    entry = {"topic": "causal-design", "level": "familiar",
             "basis": "worked_example" if scenario == "assisted" else "self_report", "as_of": at}
    history = [entry, {**entry, "level": "needs_basics"}] if scenario == "contradictory" else [entry]
    profile = _write(tmp_path / "profile.json", {"history": history})
    res = build_guide(*_files(), profile=profile, question_id="same-means")
    assert "intuition" in res["items"][0]
    assert "history" not in json.dumps(res) and at not in json.dumps(res)


def test_mock_does_not_read_optional_private_profile(tmp_path):
    missing = tmp_path / "not-there.json"
    res = build_guide(*_files(), mode="technical", profile=missing, question_id="same-means")
    assert res["items"][0]["state"] == "ready"


def test_changed_provenance_suppresses_questions_and_answers(tmp_path):
    root = tmp_path / "case"
    shutil.copytree(_BASE / "ecology", root)
    (root / "results.tsv").write_text("older evidence\n", encoding="utf-8")
    for mode in ("explain", "technical"):
        item = build_guide(root / "case.json", root / "guide.json", mode=mode,
                           question_id="same-means")["items"][0]
        assert item["state"] == "blocked_by_evidence"
        assert "worked_answer" not in item and "question" not in item
        assert "observed-difference" in item["unavailable_claims"]


def test_deck_rejects_a_different_version_even_with_same_claims(tmp_path):
    root = tmp_path / "case"
    shutil.copytree(_BASE / "ecology", root)
    with (root / "case.json").open("ab") as handle:
        handle.write(b"\n")
    with pytest.raises(ValueError, match="manifest revision"):
        build_guide(root / "case.json", root / "guide.json")


def test_variant_preserves_means_but_changes_inference():
    old = build_guide(*_files(), question_id="same-means")["items"][0]
    new = build_guide(*_files("ecology-randomized"), question_id="what-changed")["items"][0]
    assert "8" in old["question"] and "10" in old["question"]
    assert "8" in new["question"] and "10" in new["question"]
    assert "不能识别" in old["worked_answer"]
    assert "估计" in new["worked_answer"] and "不能断言非零" in new["worked_answer"]


def test_skill_routes_explain_and_mock_separately():
    instructions = (_BASE.parents[1] / "skills/research-study/SKILL.md").read_text(encoding="utf-8")
    assert "Default: direct explanation" in instructions and "Opt-in mock" in instructions
    assert "Default to no history lookup" in instructions and "do not paste raw private logs" in instructions.lower()


def test_changed_guide_mid_mock_does_not_reveal_new_answer(tmp_path, monkeypatch, capsys):
    root = tmp_path / "case"
    shutil.copytree(_BASE / "ecology", root)

    class Input:
        def readline(self, size):
            with (root / "guide.json").open("ab") as handle:
                handle.write(b"\n")
            return "A practice answer.\n"

    monkeypatch.setattr("sys.stdin", Input())
    with pytest.raises(SystemExit) as exc:
        main(["research", "guide", str(root / "case.json"), str(root / "guide.json"),
              "--mode", "technical", "--question", "same-means", "--interactive"])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "changed" in captured.err and "怎么答" not in captured.out


@pytest.mark.parametrize("change", ["none", "answer", "manifest", "evidence"])
def test_two_call_mock_binds_answer_to_prompt_revision(tmp_path, capsys, change):
    root = tmp_path / "case"
    shutil.copytree(_BASE / "ecology-randomized", root)
    guide = root / "guide.json"
    manifest = root / "case.json"
    args = ["research", "guide", str(manifest), str(guide),
            "--language", "en", "--question", "what-changed", "--json"]

    assert main(args + ["--mode", "technical"]) == 0
    asked = json.loads(capsys.readouterr().out)
    item = asked["items"][0]
    assert item["state"] == "ready" and "What can you now say?" in item["question"]
    assert "worked_answer" not in item

    if change == "answer":
        deck = json.loads(guide.read_text(encoding="utf-8"))
        selected = next(entry for entry in deck["items"] if entry["id"] == item["id"])
        selected["worked_answer"]["en"] = "Changed answer must not be shown."
        _write(guide, deck)
    elif change == "manifest":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    elif change == "evidence":
        (root / "results.tsv").write_text("Changed evidence", encoding="utf-8")

    reveal = args + ["--expect-manifest-sha256", asked["manifest_sha256"],
                     "--expect-guide-sha256", asked["guide_sha256"]]
    if change in {"answer", "manifest"}:
        with pytest.raises(SystemExit) as exc:
            main(reveal)
        assert exc.value.code == 2
        captured = capsys.readouterr()
        assert captured.out == "" and "start a fresh practice turn" in captured.err
    else:
        assert main(reveal) == 0
        item_after = json.loads(capsys.readouterr().out)["items"][0]
        if change == "evidence":
            assert item_after["state"] == "blocked_by_evidence"
            assert "worked_answer" not in item_after
        else:
            assert item_after["question"] == item["question"]
            assert "averaging −2 visits" in item_after["worked_answer"]


def test_pinned_mock_reveal_requires_both_digests(capsys):
    with pytest.raises(SystemExit) as exc:
        main(_args() + ["--question", "same-means", "--json", "--expect-guide-sha256", "0" * 64])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "both SHA-256 options" in captured.err


@pytest.mark.parametrize("skill", ["research-study", "research-mock"])
def test_mock_skill_requires_pinned_reveal(skill):
    instructions = (_BASE.parents[1] / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "--language LANG --question ID --expect-manifest-sha256" in instructions
    assert "--expect-guide-sha256 GUIDE_SHA" in instructions
    assert "without the digests" in instructions


def test_circular_fence_table_matches_exhaustive_counts():
    import csv
    from itertools import product

    def count(signs, m):
        def valid(x):
            adjacent = zip(x, (*x[1:], x[0]), signs)
            return all(a <= b if sign == "+" else a >= b for a, b, sign in adjacent)

        return sum(valid(x) for x in product(range(1, m + 1), repeat=4))

    with (_BASE / "circular-fence" / "counts.tsv").open(encoding="utf-8", newline="") as stream:
        rows = [tuple(map(int, r)) for r in list(csv.reader(stream, delimiter="\t"))[1:]]
    assert [m for m, _, _ in rows] == [2, 3]
    for m, crown, diamond in rows:
        assert (crown, diamond) == (count("+-+-", m), count("++--", m))


@pytest.mark.parametrize("language", ["zh", "en"])
def test_circular_fence_mock_hides_transfer_until_guarded_reveal(language, capsys):
    args = _args("circular-fence")
    assert main(args + ["--question", "two-labels", "--language", language, "--json"]) == 0
    direct = json.loads(capsys.readouterr().out)["items"][0]
    assert direct["claim_ids"] == ["counts-m2"]
    assert "7" in direct["worked_answer"] and "6" in direct["worked_answer"]
    assert main(args + ["--mode", "technical", "--question", "three-label-transfer",
                        "--language", language, "--json"]) == 0
    prompt = json.loads(capsys.readouterr().out)
    assert set(prompt["items"][0]) == {"id", "role", "question", "state"}
    assert "26" not in prompt["items"][0]["question"]
    assert main(args + ["--question", "three-label-transfer", "--language", language, "--json",
                        "--expect-manifest-sha256", prompt["manifest_sha256"],
                        "--expect-guide-sha256", prompt["guide_sha256"]]) == 0
    answer = json.loads(capsys.readouterr().out)["items"][0]
    assert answer["claim_ids"] == ["counts-m3"]
    assert "26" in answer["worked_answer"] and "20" in answer["worked_answer"]


def test_circular_fence_changed_table_withholds_transfer(tmp_path, capsys):
    root = tmp_path / "case"
    shutil.copytree(_BASE / "circular-fence", root)
    table = root / "counts.tsv"
    table.write_text(table.read_text(encoding="utf-8").replace("26", "99"), encoding="utf-8")
    assert main(["research", "guide", str(root / "case.json"), str(root / "guide.json"),
                 "--question", "three-label-transfer", "--json"]) == 0
    item = json.loads(capsys.readouterr().out)["items"][0]
    assert item["state"] == "blocked_by_evidence"
    assert "worked_answer" not in item and "question" not in item


@pytest.mark.parametrize("language", ["zh", "en"])
def test_direct_guide_exposes_locators_and_declared_direction(language, capsys):
    args = _args() + ["--question", "same-means", "--language", language]
    assert main(args + ["--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["scientific_validity"] == "not_assessed"
    assert result["relations_source"] == "manifest"
    observed, causal = result["items"][0]["claim_evidence"]
    assert observed["id"] == "observed-difference"
    assert observed["evidence_state"] == "artifact_linked"
    assert observed["anchors"] == [
        {"path": "results.tsv", "relation": "supports", "anchor": {"row": row, "column": "mean_visits"}}
        for row in (1, 2)
    ]
    assert causal["id"] == "causal-overreach" and causal["evidence_state"] == "challenged"
    assert causal["anchors"] == [
        {"path": "draft.md", "relation": "mentions", "anchor": {"line": 3}},
        {"path": "method.md", "relation": "challenges", "anchor": {"line": 3, "end_line": 4}},
    ]
    assert "excerpt" not in json.dumps(result)
    assert main(args) == 0
    rendered = capsys.readouterr().out
    assert "results.tsv" in rendered and "mean_visits" in rendered and "method.md (L3–L4)" in rendered
    assert ("挑战锚点可定位" if language == "zh" else "[challenged]") in rendered
    assert ("不判断科学结论或个人贡献" if language == "zh" else "not scientific validity or personal contributions") in rendered


@pytest.mark.parametrize("language", ["zh", "en"])
@pytest.mark.parametrize("changed", [False, True])
def test_hr_mock_evidence_only_on_current_reveal(language, changed, tmp_path, capsys):
    root = tmp_path / "case"
    shutil.copytree(_BASE / "ecology", root)
    args = ["research", "guide", str(root / "case.json"), str(root / "guide.json"),
            "--question", "personal-contribution", "--language", language, "--json"]
    assert main(args + ["--mode", "hr"]) == 0
    prompt = json.loads(capsys.readouterr().out)
    assert set(prompt["items"][0]) == {"id", "role", "question", "state"}
    if changed:
        (root / "method.md").write_text("Stale or different evidence\n", encoding="utf-8")
    assert main(args + ["--expect-manifest-sha256", prompt["manifest_sha256"],
                        "--expect-guide-sha256", prompt["guide_sha256"]]) == 0
    item = json.loads(capsys.readouterr().out)["items"][0]
    if changed:
        assert item["state"] == "blocked_by_evidence"
        assert "claim_evidence" not in item and "worked_answer" not in item
    else:
        assert item["state"] == "ready"
        assert item["claim_evidence"][0]["evidence_state"] == "challenged"
        assert ("不能证明你做过" if language == "zh" else "does not establish who did it") in item["worked_answer"]
