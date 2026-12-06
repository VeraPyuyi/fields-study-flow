import csv
import json

import pytest

from fields_study_flow.cli import main
from fields_study_flow.models import LearnerProfile, Resource
from fields_study_flow.roadmap import build_roadmap


def _roadmap(tmp_path, goal):
    assert main(["roadmap", "--goal", goal, "--offline", "--output-dir", str(tmp_path)]) == 0
    return json.loads((tmp_path / "roadmap.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("goal", [
    "生态学：比较遮阴对传粉昆虫到访的影响",
    "Study the effect of shade on the number of pollinator visits",
])
def test_out_of_domain_catalog_stays_out_of_learning_plan(tmp_path, goal):
    data = _roadmap(tmp_path, goal)
    assert data["resource_match"] == "no_matching_resources"
    assert data["prerequisites"] == []
    assert data["schedule"]["items"] == []
    assert data["schedule"]["estimated_hours"] is None
    assert data["schedule"]["deadline_feasible"] is None
    assert all(not phase["resources"] and not phase["checkpoints"] for phase in data["phases"])
    assert len(data["supplemental_resources"]) == 2
    assert "没有找到" in (tmp_path / "roadmap.md").read_text(encoding="utf-8")


def test_transformer_keeps_real_prerequisites_and_target(tmp_path):
    data = _roadmap(tmp_path, "理解 Transformer")
    assert data["resource_match"] == "matched"
    assert {node["id"] for node in data["prerequisites"]} >= {"math", "python", "deep learning", "transformer"}
    assert any(resource["url"] == "https://arxiv.org/abs/1706.03762"
               for phase in data["phases"] for resource in phase["resources"])


def test_explicit_material_still_works_without_lexical_match():
    item = Resource(title="Local annotated source", url="https://example.org/source", source="user",
                    type="article", concepts=["shade", "pollination"])
    data = build_roadmap(LearnerProfile(goal="生态观察"), [item])
    assert data["resource_match"] == "matched"
    assert data["phases"][0]["resources"][0]["title"] == "Local annotated source"


def test_only_needed_automatic_provider_joins_plan_without_extra_prerequisites():
    def auto(name, concepts, prereqs=()):
        return Resource(title=name, url=f"https://example.org/{name}", source="course", type="article",
                        concepts=list(concepts), prerequisites=list(prereqs),
                        metadata={"selection_origin": "automatic_search"})
    empirical = auto("shade", ["measurement"], ["sampling"])
    helper = auto("provider", ["sampling", "transformer"])
    unrelated = auto("architecture", ["diffusion"])
    plan = build_roadmap(LearnerProfile(goal="shade"), [empirical, helper, unrelated])
    assert [r["title"] for phase in plan["phases"] for r in phase["resources"]] == ["provider", "shade"]
    assert [r["title"] for r in plan["supplemental_resources"]] == ["architecture"]
    assert plan["prerequisites"] == []


def test_legacy_anki_export_escapes_titles_and_multiline_reason(tmp_path):
    title = 'A "quoted" title, today'
    reason = "Line one\nLine two"
    recipe = tmp_path / "plan.json"
    recipe.write_text(json.dumps({"phases": [{"resources": [{"title": title, "why_recommended": reason}]}]}),
                      encoding="utf-8")
    assert main(["export", "--input", str(recipe), "--format", "anki", "--output-dir", str(tmp_path)]) == 0
    with (tmp_path / "anki.csv").open(encoding="utf-8", newline="") as csv_file:
        assert list(csv.reader(csv_file)) == [["front", "back"], [title, reason]]


def test_discover_cli_and_mcp_label_live_and_link_only(capsys):
    from fields_study_flow.mcp_tools import discoverSources
    from fields_study_flow.sources import (
        ADAPTER_MODES,
        CATALOG_LINK_SOURCES,
        CONDITIONAL_API_SOURCES,
        LIVE_SOURCES,
        SourceRegistry,
        adapter_mode,
        adapter_status,
    )

    assert main(["discover-sources", "--goal", "data", "--source-policy", "all"]) == 0
    cli = {
        s["id"]: (s["adapter_status"], s["adapter_mode"])
        for s in json.loads(capsys.readouterr().out)
    }
    mcp = {
        s["id"]: (s["adapter_status"], s["adapter_mode"])
        for s in discoverSources("data", sourcePolicy="all")["sources"]
    }
    snap = {
        s["id"]: (s["adapter_status"], s["adapter_mode"])
        for s in SourceRegistry.default().snapshot()["sources"]
    }
    assert cli == mcp == snap
    assert len(cli) == 18
    assert set(cli) == set(ADAPTER_MODES)
    assert {sid for sid, (status, _) in cli.items() if status == "implemented"} == set(LIVE_SOURCES)
    assert {sid for sid, (status, _) in cli.items() if status == "conditional-api"} == set(CONDITIONAL_API_SOURCES)
    assert {sid for sid, (status, _) in cli.items() if status == "catalog-link"} == set(CATALOG_LINK_SOURCES)
    assert all(
        status == adapter_status(sid)
        and mode == ADAPTER_MODES[sid]
        and mode == adapter_mode(sid)
        for sid, (status, mode) in cli.items()
    )
    assert adapter_status("unregistered-source") == "link-only"
    assert adapter_mode("unregistered-source") == "link-only"
