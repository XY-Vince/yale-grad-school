# Scout 与 strict 审计边界

命令均在技能根目录运行；CLI 是本地脚本入口，不是已注册的 MCP 工具。

```bash
PYTHONPATH=. python3 scripts/verify_investigation_bundle.py --mode scout --bundle-dir <案卷目录>
PYTHONPATH=. python3 scripts/verify_investigation_bundle.py --mode scout --json --bundle-dir <案卷目录>
```

默认 `--mode strict` 保留远端完整案卷检查。词面提示供人工复核。日常中英双语调研显式使用 scout。
两种模式均不调用模型、网络、付费服务或自动修写案卷。

## 轻量输入与单一记录来源

轻量输入可以只有带来源链接的 `recall_report.md`。建议保留 `source_inventory.jsonl`，以及少量用于身份、关键履历和消歧的 `verified_claims.jsonl`。
全量作品、课程、相关人物和弱线索直接进入附表，每行附 source_id 或 URL、证据语义、Attribution、时间与未确认项；无需重复制造 dossier statement。
`dossier.json`、manifest 和其他展示文件需要时才生成，内容来自已有记录，不手工复制多份事实。

最小展示例（合成示意，不是真人记录）：

| 记录 | 证据语义 | Attribution | 时间 | 来源 / 下一步 |
|---|---|---|---|---|
| 某论文的机构记录确实存在，尚未确认同名作者是否为目标 | S1 | PLAUSIBLE | 历史 | SRC-01 / 查作者 ID 与旧机构 |
| 某职业简介仅在索引中可见 | S4 | UNRESOLVED | 未知 | 原始 URL / 等待可读的公开原文 |

标签是报告维度；legacy 账本没有对应字段时写入 description 或表格，不臆造 Pydantic 字段。

## 来源留存字段

scout 的 source inventory 额外识别 `capture_method`：`raw_bytes`、`tool_text`、`search_snippet`、`reference_only`。
此扩展由审计脚本读取，不改变 legacy pipeline 的 Pydantic schema。

- 原始字节：登记 `local_path`、`sha256`（或已有 `raw_bytes_sha256`）、`byte_size` 和真实响应状态。
- 工具正文/摘要：标明 capture_method；未知 HTTP 状态使用 JSON `null`。本地保存工具文本的哈希只证明保存文本一致，不证明它是原站原始字节。
- 兼容已有 `http_status: "tool_fetched"`，但提示它不是 HTTP 状态。已捕获的 999 等非标准响应保留为受阻诊断。
- 有 source_id 引用时必须存在对应登记；原始字节、登记哈希或 manifest 已声明的哈希/文件不一致仍报 ERROR。不得为过检虚构引文、状态或哈希。
- 缺少 PyMuPDF 时 PDF 文本回放未执行；scout 标 PARTIAL，文件哈希检查仍照常执行。

## 结果解释

| 输出 | 含义 |
|---|---|
| `FAIL` | 检测到结构/引用错误、无法回放的已入账引文、错误主体、有限规则能识别的矛盾或证据损坏 |
| `PARTIAL` | 可交付，但 manifest、来源字节、核心账本、搜索日志等有未检查范围；不等于完整验收 |
| `CHECKED`（scout） | 当前登记范围的机械检查无错误；仍需 source→claim→转述的语义复核 |
| `PASS`（strict） | legacy 机械门槛通过；同样不证明事实、跨语言转述或开放网络 recall |

JSON 单列 `artifact_integrity`、`source_capture`、`semantic_review` 和 `open_web_recall`。
`semantic_review` 始终明确本脚本未执行语义验收，recall 仍为 UNKNOWN；不能用退出码 0 宣称整个档案已验证。

scout 不用中英 token 重叠率拒绝转述。仅对有限模式检查否定反转、计划升级为完成和部分新增头衔；
规则未命中不能证明没有其他虚构或语义错误。

主体继承只覆盖：姓名一致的 ORCID 自有履历/特定元数据节点、标题与主标题一致且回答段落明确为第一人称的单人访谈、
以及署名 CV 的职业/教育条目。作品中的其他作者、另一位发言人、引语和 CV 文献列表不能仅因同页出现目标姓名而继承。

## 可验证推断

`--mode scout` 接受单独登记的 `INFERRED` / `HYPOTHESIS`，要求非空依据和具体核查路径。
可引用登记的背景来源，无需提供 `CORROBORATED` 佐证。互相矛盾的状态、把背景当正面佐证、
写入 verified ledger、或缺少报告推断小节内的链接均报告错误。
脚本仅检查字段及明显占位符。验证路径是否能区分候选与替代解释，仍需审核。


在推断条目同一行同时链接已核实前提 `[VCLM-xx]` 和该条 `INFERRED` 线索 `[LEAD-xx]`，并明确写出
“推测”或“待核查”。事实与线索引用仍须链接到各自的证据锚点。该行属于推理说明，由人工复核。
