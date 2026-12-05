# fields-study-flow

简体中文 | [English](README.md)

**把自己用 AI 做出的研究讲懂、讲清，也知道结论哪里站不住。** 把你愿意分享的草稿、实验表或证明交给 `research-study` Skill。它先用一个小例子说明问题，再回到原始证据，区分数据真的说明什么和作者想据此推断什么。

## 从自己的材料开始

1. 在当前仓库运行 `python -m pip install -e .`，然后把 [research-study Skill](skills/research-study/SKILL.md) 加到支持 Skill 的 Agent。
2. 在 Agent 里选择材料，直接说：「我是初学者，讲懂这项研究，再告诉我面试可能问什么、怎么结合证据回答。」
3. **不用先写 JSON 清单或题册。** 这个入口由宿主读取你选中的材料。不会自动查阅私人聊天；你愿意提供的学习摘要可以用来调整哪些概念需要从头讲。

默认直接讲解。只有你主动选择模拟时，才先问后答。HR 面练习说清自己的贡献；技术面练习解释证据、假设和边界。这两种都不会把 AI 或同事做过的事说成你做的。

## 跑一个离线示例

```sh
fields-study-flow research guide examples/research-case/ecology/case.json examples/research-case/ecology/guide.json
```

这里用的是人工准备的案例和题册，不是自动论文解析。[研究案例指南](docs/RESEARCH_CASE.md)还包括证据检查、相同均值但不同研究设计的对照示例、模拟面试和可选学习档案。工具核对材料版本与位置，不替你判定科学结论是否成立。

## 可选：补基础

- [AI/CS 学习路线与兼容命令](docs/ROADMAP.md)保留 `roadmap`、`paper`、`explain-paper` 和导出。
- [MCP 文档](docs/MCP.md)和[可复现安装](docs/REPRODUCIBILITY.md)提供编辑器连接和环境配置。
- 开发：`python -m pip install -e ".[dev]"`，然后运行 `python -m pytest -q`。

MIT 许可证，见 [LICENSE](LICENSE)。
