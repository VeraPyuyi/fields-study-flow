# Background resource roadmap / 可选的基础学习路线

Use [research-study](../skills/research-study/SKILL.md) first for your own research. The commands below retain their existing contracts for general AI/CS study and CLI/MCP integrations.

```sh
fields-study-flow roadmap --goal "从 Python 到掌握 Transformer" --output-language zh-CN --resource-language en-first --offline
fields-study-flow paper --url https://arxiv.org/abs/1706.03762 --with-videos --output-language bilingual
fields-study-flow explain-paper --url examples/paper-explainer/abstract.json --json
fields-study-flow discover-sources --goal Transformer
```

- `roadmap` uses a small, curated AI/CS catalog by default. Ordinary catalog/search suggestions without a direct term match or a dependency link are kept out of phases and the schedule; JSON preserves them as `supplemental_resources`. If none are selected it reports `no_matching_resources`. Explicitly supplied resources and selected target papers stay eligible. This is a lexical filter, not a semantic classifier or a claim of coverage across fields.
- `paper` adds a target paper to an offline road map; it does not fetch or parse its contents. `explain-paper` organizes candidate passages for a host; `--level` is a host hint and does not alter offline extraction. Supply local UTF-8 JSON/text or `--text-file`; public URL-only requests are limited to arXiv metadata. Missing sources do not establish missing results.
- `discover-sources` lists policy-compatible sources and labels actual adapters. Only GitHub and arXiv have live metadata adapters (`roadmap --live --sources arxiv,github`, or `ingest-url --fetch-metadata`). The other entries are links/catalogs. The authoritative catalog now lives at [fields_study_flow/source-registry.yaml](../fields_study_flow/source-registry.yaml); file-based custom catalog loading still accepts explicit paths.
- CLI and [MCP](MCP.md) continue to separate output language from resource language preference. Existing JSON, Markdown and snapshot files remain; `export --format anki` is a compatibility CSV listing resource titles and recommendation reasons, not a knowledge-card generator. Standard MCP is preferred; `git4study` and JSONL stay available for existing users.

基础学习路线不等于真实课程覆盖。不匹配的资料只放在补充区，不反推成必学先修。检索提示里的建议查询不代表执行过；从源码运行与安装包运行都使用同一来源表。没有新增付费调用、权限或抓取覆盖。
