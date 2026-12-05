from importlib.resources import files

from fields_study_flow.sources import SourceRegistry, default_registry_path


def test_source_registry_loads_declared_platforms():
    registry = SourceRegistry.default()

    assert "github" in registry.sources
    assert "youtube" in registry.sources
    assert "bilibili" in registry.sources
    assert registry.sources["github"].access_mode == "official-api"


def test_default_registry_is_packaged_with_library():
    registry_path = default_registry_path()
    registry = SourceRegistry.default()

    assert registry_path.name == "source-registry.yaml"
    assert "github" in registry.sources


def test_registry_resolves_to_one_packaged_catalog(tmp_path, monkeypatch):
    packaged_registry = files("fields_study_flow").joinpath("source-registry.yaml")

    assert packaged_registry.is_file()
    # The default stays usable outside a source checkout and ignores unrelated files.
    (tmp_path / "source-registry.yaml").write_text("sources: []", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert default_registry_path().read_bytes() == packaged_registry.read_bytes()
    assert "github" in SourceRegistry.default().sources


def test_source_registry_filters_by_language_and_policy():
    registry = SourceRegistry.default()

    zh_sources = registry.discover(language_preference="zh-only", source_policy="open")
    source_ids = {source.id for source in zh_sources}

    assert "bilibili" in source_ids
    assert "zhihu" in source_ids
    assert "youtube" in source_ids
    assert "arxiv" not in source_ids
    assert all("zh-CN" in source.languages for source in zh_sources)


def test_restricted_sources_are_excluded_for_open_policy():
    registry = SourceRegistry.default()

    open_sources = {source.id for source in registry.discover(language_preference="balanced", source_policy="open")}

    assert "coursera" not in open_sources
    assert "deep-learning-ai" in open_sources


def test_source_registry_accepts_standard_yaml_syntax(tmp_path):
    registry_file = tmp_path / "registry.yaml"
    registry_file.write_text(
        """
sources:
  - id: custom-course
    name: Custom Course
    category: course
    languages:
      - en
    access_mode: link-only
    auth_required: false
    allowed_use: Recommend public course pages by link.
    quality_signals:
      - syllabus
    restricted: false
""".strip(),
        encoding="utf-8",
    )

    registry = SourceRegistry.from_yaml(registry_file)

    assert registry.sources["custom-course"].name == "Custom Course"


def test_source_registry_rejects_unknown_source_policy():
    registry = SourceRegistry.default()

    try:
        registry.discover(language_preference="balanced", source_policy="opne")
    except ValueError as exc:
        assert "Unsupported source policy" in str(exc)
    else:
        raise AssertionError("Expected invalid source policy to raise")
