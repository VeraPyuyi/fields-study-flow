# fields-study-flow

[简体中文](README.zh-CN.md) | English

**A learning skill for AI for Science.** Understand the science behind your AI-assisted research, even when the scientific domain is new to you. The [`research-study` Skill](skills/research-study/SKILL.md) starts from a concrete example, teaches the background you need, and takes you back to the original evidence so you can explain what the result does and does not show.

## What does it help you understand?

- **The scientific question.** What phenomenon are we trying to explain, measure, or predict? Why is it hard without this method?
- **What AI actually does.** Is it speeding up a simulation, estimating a hidden quantity, or suggesting a hypothesis? Which physical or mathematical assumptions still matter?
- **What the evidence supports.** What was compared, what was held fixed, and where might the conclusion stop applying?

For example, suppose a neural model predicts how heat spreads. Instead of starting with the model architecture, first imagine turning off a heater and watching a warm spot spread and cool. Then ask whether the model was tested on a new heat-source arrangement or only on ones it had seen before. A low error on familiar layouts does not establish that it works on new ones. The Skill connects that distinction back to the actual test setup and result table.

## Quick start with your own research

1. Copy [`skills/research-study/`](skills/research-study/) into your research project's Skill directory:
   - [Codex](https://developers.openai.com/api/reference/cli): `.agents/skills/research-study/`; invoke with `$research-study` in the CLI.
   - [Claude Code](https://code.claude.com/docs/en/skills): `.claude/skills/research-study/`; invoke with `/research-study`.
2. Give the host access to the specific files you want it to read. A draft and one results table are enough to start; no Python install, JSON manifest, or question deck is required for this path.
3. Try: “Explain the scientific problem first, then what the AI is doing and why. Use one small example before introducing the math. Point me to the evidence for the main result and tell me what it doesn't establish.”

The default is a direct explanation, not a quiz. An optional summary of what you already know helps the Skill choose which concepts to unpack; it does not search private chats by default. For **optional interview prep**, ask for likely HR or technical questions and evidence-based worked answers. To practise independently, explicitly request a mock interview.

## Try a curated example offline

From this repository:

```sh
python -m pip install -e .
fields-study-flow research guide examples/research-case/ecology/case.json examples/research-case/ecology/guide.json --language en
```

This synthetic case shows how the same difference in average insect visits can support different conclusions depending on how shade was assigned. The CLI reads a curated guide; it does not automatically parse arbitrary papers or decide whether a scientific claim is true. See the [research case guide](docs/RESEARCH_CASE.md) for evidence checks, mock practice, and local learner profiles.

[AI/CS roadmap and legacy commands](docs/ROADMAP.md) · [MCP](docs/MCP.md) · [Reproducible installation](docs/REPRODUCIBILITY.md) · [MIT license](LICENSE)
