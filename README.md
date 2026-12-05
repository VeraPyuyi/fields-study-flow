# fields-study-flow

[简体中文](README.zh-CN.md) | English

**Understand the research you made with AI well enough to explain and challenge it.** Give the `research-study` Skill a draft, table, or proof you have chosen to share. It explains the idea from a concrete example, returns to the evidence, and distinguishes what the work shows from what it only suggests.

## Start with your own material

1. Install the CLI with `python -m pip install -e .` from this checkout and add [the research-study Skill](skills/research-study/SKILL.md) to a compatible agent host.
2. In the host choose your sources and ask: “Explain this study to me as a beginner. Then explain what an interviewer might ask and how I can answer from the evidence.”
3. You do **not** need to write a manifest or question deck to start with source material in the host. A host must be able to read what you provide. It does not fetch private conversations by default; an authorized summary of your knowledge can change the background explanation.

The Skill answers directly unless you choose a mock interview. HR practice focuses on your actual contribution; technical practice focuses on evidence, assumptions and what changes under a new condition. It should not invent what you, the AI, or a teammate did.

## See the offline example

```sh
fields-study-flow research guide examples/research-case/ecology/case.json examples/research-case/ecology/guide.json
```

This uses hand-curated materials, not an automatic paper parser. [Research case guide](docs/RESEARCH_CASE.md) covers evidence inspection, the randomized follow-up example, mock practice and optional local profiles. The tool checks the version and location of evidence; it does not decide whether a scientific claim is true.

## Optional: learn the background

- [AI/CS resource roadmap and compatibility commands](docs/ROADMAP.md) cover `roadmap`, `paper`, `explain-paper` and exports.
- [MCP](docs/MCP.md) documents the standard server and legacy compatibility. [Reproducible installation](docs/REPRODUCIBILITY.md) documents the pinned baseline.
- `python -m pip install -e ".[dev]"` followed by `python -m pytest -q` runs the tests.

MIT. See [LICENSE](LICENSE).
