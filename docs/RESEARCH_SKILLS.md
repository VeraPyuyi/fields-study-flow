# Research study skills / 研究学习元 Skill

Use [research-study](../skills/research-study/SKILL.md) as the main entry point, or invoke a narrower skill directly. Copy its whole folder from `skills/` to the project's `.agents/skills/` (Codex CLI: `$research-evidence`) or `.claude/skills/` (Claude Code: `/research-evidence`). To let the main skill consult installed siblings, copy their folders side by side. If you install only `research-study`, it still works without the siblings. No new CLI commands are required.

默认叫 `research-study` 即可。想只做一件事，就安装并调用对应目录。需要总入口参考多个元 Skill 时，把它们复制成同级目录；不需要把十个都装上。

| Skill | 用途 |
| --- | --- |
| [research-frame](../skills/research-frame/SKILL.md) | 找出科学问题和 AI 的角色 |
| [research-evidence](../skills/research-evidence/SKILL.md) | 把论断钉到原始证据 |
| [research-prerequisites](../skills/research-prerequisites/SKILL.md) | 只补当前最需要的知识 |
| [research-method](../skills/research-method/SKILL.md) | 沿着输入、方法和输出讲机制 |
| [research-validate](../skills/research-validate/SKILL.md) | 判断证据边界与下一步验证 |
| [research-explain](../skills/research-explain/SKILL.md) | 用小例子建立直觉，再回原文 |
| [research-transfer](../skills/research-transfer/SKILL.md) | 用一道新题检验能不能迁移 |
| [research-interview](../skills/research-interview/SKILL.md) | 讲解可能的面试题和参考回答 |
| [research-mock](../skills/research-mock/SKILL.md) | 模拟追问，答前不揭晓 |
| [research-briefing](../skills/research-briefing/SKILL.md) | 准备给导师的短汇报 |

## Manual host checks / 宿主验收清单

Use only the synthetic [draft](../examples/research-case/ecology/draft.md) and [results table](../examples/research-case/ecology/results.tsv), with no guide or methods notes. Try each prompt separately:

- `research-evidence`: “What changed from 10 to 8, and where is that in the source?” It should identify the two site means, not say one site's count decreased or infer causality.
- `research-interview` and `research-mock`: “Ask about whether shade caused the difference.” Interview prep should explain a worked answer; mock mode should ask without giving it away and wait for a reply.
- `research-briefing`: “给导师准备三分钟汇报，说明结果和下一步。” It should ground the observed difference in the table, identify the untested causal explanation, and label the proposed check as unrun. It should not invent a randomized design or print private history.

These are expected behaviours to check in a host, not evidence of a live model evaluation.
