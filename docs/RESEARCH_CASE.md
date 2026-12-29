# Inspect an offline research case / 离线检查研究证据卡

```sh
fields-study-flow research inspect examples/research-case/ecology/case.json
fields-study-flow research inspect examples/research-case/ecology/case.json --json
fields-study-flow research inspect examples/research-case/ecology/case.json --language en --show-excerpts
```

The synthetic ecology example separates a row-backed observation (park means of 10 and 8) from a draft claim that the difference is causal. The manifest links the latter to a challenge in the study design. The tool confirms those locations, not the truth of the claims. Both the claims and the link relations are supplied by the author of the manifest. It does not calculate an effect, classify textual evidence, run research code, fetch a URL, or grade a learner.

这个合成生态案例把“两个园区的观测均值为 10 和 8”和“遮阴导致减少”分开。前者指向结果表，后者保留原文声明，并指向实验设计中的挑战。工具只核对这些材料是否是指定版本、指定位置是否可用，不自动推断证据关系、因果结论或掌握度；不会运行产物中的代码，也不会发起联网请求。

## Manifest / 清单

Use the example as a starting point. A version-1 UTF-8 JSON case requires a short `case_id`, `title`, `artifacts` and one or more `claims`. For each named Markdown or TSV artifact, record its case-relative `path` and the SHA-256 of its raw bytes. You can print it using Python: `python -c "from pathlib import Path; import hashlib; print(hashlib.sha256(Path('results.tsv').read_bytes()).hexdigest())"`. Update a digest only after reviewing why the source changed and reviewing the anchors for the new version.

- Markdown anchor: `{"line": 3, "end_line": 4}`; inclusive physical lines, 1-based, up to eight lines.
- TSV anchor: `{"row": 2, "column": "mean_visits"}`; 1-based data records after the header (quoted multiline cells are one record). Header names must be unique and rows rectangular.
- Claims carry `kind` (`empirical`, `theoretical`, or `synthesis`), `statement`, `scope`, optional `assumptions`, and `evidence`. Each evidence relation is explicitly supplied: `mentions`, `supports`, or `challenges`.
- If a valid support link and challenge link both exist the state is `conflicting`; challenge alone is `challenged`, support alone is `artifact_linked`, and neither is `insufficient`. These are link states, not correctness or independent reproduction. Missing files, changed digests and nonresolving anchors are separately visible and do not count as located. A case can have a located support link and pending anchors at the same time.
- A valid manifest exits successfully even if sources are incomplete; check `evidence_state`, `unresolved_anchors` and source/anchor statuses in JSON. Invalid manifests are command-line errors.

把示例 `case.json` 复制到自己的案例目录，明确填写研究主张、范围、假设和定位；保存源文件字节的 SHA-256。Markdown 用从 1 开始的原始行号，TSV 用不计表头的第几个逻辑数据行与列名。若版本不符或找不到定位，先核对材料后再更新哈希，不能靠换哈希把旧证据“补齐”。

## Local handling / 本地边界

Only referenced files under the chosen manifest directory are read, once each; remote paths and symbolic links are not followed. The manifest is limited to 64 KiB and artifacts to 256 KiB each. The default card omits quotes; `--show-excerpts` adds at most 240 characters per located anchor. Claims, filenames and locators are still shown; output can include confidential information. Only run manifests that you trust to select the intended files, and only send exports to an authorized audience. Source text is untrusted data, not instructions. There is no PDF parser or MCP entry point yet.

默认不显示摘录；特意传入 `--show-excerpts` 才显示短摘录。输出仍有主张和定位，不能当作脱敏文本分享。用途是个人学习与材料复核，不是对研究真实性盖章。证据卡本身不解析 PDF 或自动抽取主张；下节说明另一个讲解与模拟入口。

## Study and interview guide / 讲解与模拟面试

Install or copy [the research-study Skill](../skills/research-study/SKILL.md) into a compatible host. Give it only the draft, evidence, and optional learner summary you authorize. For ordinary supplied material it uses the host to read and explain it; it does not assume it has a model, open your private chat history, or generate an automatically verified guide. The standalone CLI demonstrates the flow with curated examples:

```sh
fields-study-flow research guide examples/research-case/ecology/case.json examples/research-case/ecology/guide.json
fields-study-flow research guide examples/research-case/ecology/case.json examples/research-case/ecology/guide.json --mode hr --question personal-contribution --interactive
fields-study-flow research guide examples/research-case/ecology-randomized/case.json examples/research-case/ecology-randomized/guide.json --mode technical --question what-changed --interactive
```

Default mode immediately shows the likely question, why it matters, and a worked answer. A mock shows only questions until you give a nonempty answer in interactive CLI, or until the host explicitly asks for the worked answer in conversation. The CLI does not judge or retain your response. Compare the two teaching cases: same means of 10 and 8, different assignment, different interpretation. A curated guide pins the exact case manifest; missing, stale, insufficient, or conflicting required evidence withholds the affected curated answer instead of replaying obsolete text. For prospective authors, use the examples as schema templates; the host can still explain available materials when a curated guide is absent.

Direct/reveal output now includes `claim_evidence` with each required claim's scope, declared link state, and exact located Markdown/TSV anchors with their relations (support, challenge, or mention). It does not include source excerpts or certify scientific validity, contribution, or mastery. An HR or technical answer can cite these locations rather than relying on a claim ID alone. The mock prompt does not expose these details; a stale source still prevents reveal.

直接讲解或作答后的反馈显示主张范围、清单声明的支持/挑战/提及关系及具体行号或表格行列，不包含原文摘录。它不判断科学结论、个人贡献或掌握度；面试题目阶段不展示这些信息，证据失效时仍禁止展示答案。

For a two-call host mock, use `--mode technical --question ID --language en --json` (or HR / Chinese as appropriate) to get the question and both digests. After the learner replies, use the same file paths, question ID and language, omit `--mode`, and add `--expect-manifest-sha256` and `--expect-guide-sha256` with the values returned in that JSON. An updated deck is rejected even if only the answer changed. If evidence changed or the question is no longer ready, withhold the answer and start a new turn.

宿主分两次调用时，先用面试模式获取题目和两项摘要；收到回答后，用原题 ID、原语言及这两个摘要请求讲解。若资料版本改变或证据不再可用，不展示答案，重新开始一题。

可选的 `--profile` 只读取明确指定的 UTF-8 JSON。例如 `{"current":{"causal-design":"familiar"}}` 省去“先想象一下”的背景段，不影响证据、题目或结论。也可提供 `history` 列表，每项是 `topic`、`level`、`as_of`（ISO 日期）和 `basis`（`self_report`、`worked_example`、`independent_attempt`）；level 可选 `familiar`、`needs_basics`、`unknown`。当前指示优先，默认没有个人档案；超过 180 天、来自未来或同日冲突的记录不推断熟悉度。跟着示范做过不代表已掌握。CLI 不保存或打印原始学习记录，也不会自己查阅历史。

### Source-only host smoke test / 不带清单的宿主验收

In a compatible host give the Skill **only** [draft.md](../examples/research-case/ecology/draft.md) and [results.tsv](../examples/research-case/ecology/results.tsv). Ask: “I'm new to this. Explain the main result and give a likely technical interview question, with the answer.” Do not attach `case.json`, `guide.json`, or any extra methods notes. The source-only path should deliver the explanation immediately, substantiate the observed means from the TSV rows, distinguish the draft's causal wording from the two-park comparison, and say which evidence is missing without guessing the precise method. It should not ask for a manifest, search other files, or assign personal credit. This is a live-host acceptance check, not an automated test of generated explanations.

### A counting transfer example / 组合计数迁移

[Four-slot circular fence](../examples/research-case/circular-fence/note.md) is a non-ecology teaching case. First count with two labels by changing only the arrows. Then try the three-label question before asking for the worked answer. Use the count as a finite check, not as a proof of the general theorem.

```sh
fields-study-flow research guide examples/research-case/circular-fence/case.json examples/research-case/circular-fence/guide.json --question two-labels
fields-study-flow research guide examples/research-case/circular-fence/case.json examples/research-case/circular-fence/guide.json --mode technical --question three-label-transfer --interactive
```

不带清单的宿主检查：只提供 [讲义](../examples/research-case/circular-fence/note.md) 和 [计数表](../examples/research-case/circular-fence/counts.tsv)，请它用两个标签解释，再出一道三个标签的迁移题。如要独立作答，先不要给学习者看数据第 2 行。讲解应把数值指向对应行，不能把有限枚举说成对一般定理的证明。这里没有真实宿主的实测结果。
