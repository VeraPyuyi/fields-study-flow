# fields-study-flow

简体中文 | [English](README.md)

**先动手做 AI for Science，再沿着自己的结果学科学。** [`research-study` Skill](skills/research-study/SKILL.md) 主打两种场景：

- **结果跑通了，但研究做到了自己不熟的领域。** 代码能跑、曲线对上了，或者指标涨了，可你还说不清这在对应学科里意味着什么。Skill 带你回到实验、假设和原始证据，弄清哪些结论站得住，哪些只是看起来像。
- **想先做一轮 AI for Science，再回来补课。** 不必先学完整门学科。先做一个小实验、仿真或数据分析，再拿着草稿、输出或笔记来学：为了读懂眼前这个现象，我现在最该补哪几个概念？不需要等到结果漂亮。

不是跳过科学，而是让自己做出来的东西告诉你，接下来该学什么。

## 两个典型用法

- **AI4Science 面试。** 拿你做过的项目，看看 HR 和技术面试官可能怎么问、每道题在考什么、怎么用证据作答。比如：「为什么不用传统数值求解器？其中哪些是我亲自验证的？」默认先讲题和参考回答，要盲练时再开模拟面试。
- **给导师做 AI4Science 汇报。** 把草稿和实验结果变成一段组会汇报：要解决什么科学问题、为什么选这个方法、最强的一条结果支持什么、还没验证什么、下一步该查哪件事。比如：「帮我准备 5 分钟汇报，挑一张关键图，并准备导师追问：换了热源布局，模型还准吗？」

## 它帮你弄懂什么？

- **科学问题。** 想解释、测量或预测的现象是什么？不用这个方法，难在哪里？
- **AI 在哪里起作用。** 它是在加速仿真、估计难以直接测量的量，还是提出待验证的假设？哪些物理或数学假设仍然不能省？
- **证据能支持什么。** 实验在比较什么？哪些条件保持不变？换一种条件，结论还站得住吗？

比如，你用神经网络预测热量怎么扩散。先不讲网络结构，想象关掉加热器后，一块热斑怎样向周围扩散、慢慢变凉。再回到实验：模型是在见过的热源布局上预测得准，还是换了布局也准？前者的低误差不能证明后者。Skill 会指回真实的测试设置和结果表，帮你看清论文验证了哪一件事。

## 用自己的研究上手

1. 把 [`skills/research-study/`](skills/research-study/) 复制到你的研究项目对应的 Skill 目录：
   - [Codex](https://developers.openai.com/api/reference/cli)：`.agents/skills/research-study/`，在 CLI 里用 `$research-study` 调用。
   - [Claude Code](https://code.claude.com/docs/en/skills)：`.claude/skills/research-study/`，用 `/research-study` 调用。
2. 让客户端读取你选中的文件。一份草稿和一张结果表就可以开始；这条路径不用装 Python，也不用写 JSON 清单或题册。
3. 可以直接问：「先讲清科学问题，再讲 AI 在哪一步起作用、为什么。用个小例子帮我建立直觉，再讲数学。最后指给我看主结论的证据，以及这些证据还不能证明什么。」

默认直接讲解，不会先出题。你可以提供一段自己已掌握的知识，让它只补真正缺的那一块；它默认不查私人聊天。

## 只用你需要的元 Skill

`research-study` 仍是总入口。也可以只安装需要的元 Skill，例如只核对证据用 `research-evidence`，准备面试用 `research-interview`，给导师汇报用 `research-briefing`。[查看十个元 Skill 和安装方式](docs/RESEARCH_SKILLS.md)。

## 跑一个离线示例

在本仓库运行：

```sh
python -m pip install -e .
fields-study-flow research guide examples/research-case/ecology/case.json examples/research-case/ecology/guide.json --language zh
```

这是一个人工构造的案例：同样的昆虫访问量均值差，遮阴的分配方式不同，证据能支持的结论也不同。CLI 读取准备好的案例，不会自动解析任意论文或替你判断结论真伪。[研究案例指南](docs/RESEARCH_CASE.md)还有证据核对、模拟面试和本地学习档案的用法。

[AI/CS 学习路线与兼容命令](docs/ROADMAP.md) · [MCP](docs/MCP.md) · [可复现安装](docs/REPRODUCIBILITY.md) · [MIT 许可证](LICENSE)
