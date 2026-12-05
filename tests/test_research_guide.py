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
