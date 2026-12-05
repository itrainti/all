# 参考资料（不是学习路径）

> **先看 [`LEARN.md`](LEARN.md)** —— 学习顺序、每节术语表、按步骤该敲什么，都在那里。
> 这份文件只放"查得到的事实"：版本号、论文、仓库、切入点。等 L1–L5 走完再来翻。

---

## 1. 版本锚点（2026-12-01 实测）

| 项 | 值 |
|---|---|
| A2A 规范 | **v1.0.1**（2026-05-28）；首个稳定 v1.0.0（2026-03-12） |
| 权威文件 | `specification/a2a.proto`（proto 包 `lf.a2a.v1`）；JSON Schema 是派生物 |
| 治理 | Google 发起 → Linux Foundation（2025-06）→ Agentic AI Foundation（2026-08） |
| Python SDK | `pip install "a2a-sdk[http-server]"` → **1.4.0**，Python ≥ 3.10 |
| 官方 CLI | `a2aproject/a2a-cli` **0.5.0**（本仓库 `bin/a2a.exe`） |
| 发现路径 | `GET /.well-known/agent-card.json` |
| 传输 | `JSONRPC` / `GRPC` / `HTTP+JSON`，都不强制；流式走 SSE |
| 方法名 | `SendMessage` / `GetTask` / `CancelTask` / `SubscribeToTask`（PascalCase） |
| Task 状态 | `SUBMITTED / WORKING / COMPLETED / FAILED / CANCELED / REJECTED / INPUT_REQUIRED / AUTH_REQUIRED` |

**四个必踩的坑**

1. 方法名是 PascalCase。2026 年前的教程写 `message/send`，全错。
2. `kind` 判别字段已删除；Part 是 `text / raw / url / data` 四选一。
3. 枚举是 `SCREAMING_SNAKE`（`ROLE_USER`、`TASK_STATE_WORKING`）。
4. SDK 版本滞后：Python/Java 跟上了 1.0，Go 还在 0.3，.NET 只有 preview。

---

## 2. 工程要点（四条，都是会让你静默出错的）

| 要点 | 一句话 | 为什么 |
|---|---|---|
| 大对象走引用 | `Part(url=...)` 传文件地址，`Part(text=...)` 只放 ≤2 KB 的决策信息 | PAE 是 N×N 矩阵（1000 残基 = 100 万浮点数），绝不可能塞进消息；`raw` 走 base64 还要膨胀 33% |
| 残基编号必须显式声明 | author numbering / `label_seq_id` / UniProt 编号 / PDB 重编号 四套体系 | 一个 agent 用 A、另一个用 B 算 ΔΔG，会产出一个自信的错误突变，协议层不报错 |
| 长任务用 push 而不是等 | `capabilities.pushNotifications=true` + webhook | Boltz 跑 30 分钟、MD 跑几小时；投递是 at-least-once，handler 必须幂等 |
| 结论必须绑 artifact | 每条结论形如 `{claim, artifact_id, field, value}` | 没有 artifact_id 的句子就是幻觉候选；verifier 可以是独立的进程和工具 |

---

## 3. 论文（全部核到 DOI / arXiv ID）

| # | 论文 | 出处 | 解决什么 | 你该看哪段 |
|---|---|---|---|---|
| 0 | **GUIA** | bioRxiv 2026-08-18, `10.64898/2026.08.13.744542` | **唯一用 A2A 搭生物医学 agent 网络的**：Orchestrator + Computational/Structural Biologist + Clinical Scientist，四层评测含跨 server 协作 | 它的跨 server 评测怎么做的；局限就是你论文的动机 |
| 1 | **Biomni** | *Science* 393(6813), 2026, `10.1126/science.adz4351` | 通用生物医学 agent，150 工具 / 59 数据库，用代码执行驱动 | 为什么选 CodeAct；以及它是**单体** |
| 2 | **Co-Scientist** | *Nature* 655:487–496, 2026, `10.1038/s41586-026-10644-y` | 6 agent + supervisor，generate–debate–evolve + Elo 锦标赛 | 协调原语是**锦标赛**不是消息总线 |
| 3 | **ProtAgents** | *Digital Discovery* 3:1389–1409, 2024, `10.1039/D4DD00013G` | AutoGen 多 agent + 物理/ML 工具做蛋白设计 | 唯一完整开源的多 agent×蛋白，但钉死 pyautogen 0.2.2，**只读不跑** |
| 4 | **MolLingo** | arXiv `2605.27853` | 三 agent + 共享内存，解决"分子不是自然语言" | 共享内存 vs 消息传递 |
| 5 | **AgentFold** | arXiv `2608.26747` | 多 agent 闭环搜索可执行代码变体，从 ESMFold 改进折叠模型 | "让 agent 改代码而不是改参数" |

补充：BioMaster（*Patterns* 2026, `10.1016/j.patter.2026.101611`，49 任务 102 工具，95.9% 工作流成功率）；Robin（*Nature* 655:497–505, `10.1038/s41586-026-10652-y`）；BioAgents（*Sci Rep* 2025, `10.1038/s41598-025-25919-z`）；BioAgent Bench（ICML 2026, arXiv `2601.21800`）。

---

## 4. 仓库（星标 / 推送时间 2026-12-01 实测）

| 仓库 | ★ | 推送 | 定位 | 先读哪里 |
|---|---|---|---|---|
| [snap-stanford/Biomni](https://github.com/snap-stanford/Biomni) | 4,117 | 2026-11-23 | 生物医学 agent 参考实现 | `biomni/agent/a1.py` + `biomni/tool/tool_registry.py`；注意 `tutorials/examples/expose_biomni_server/` |
| [a2aproject/a2a-python](https://github.com/a2aproject/a2a-python) | 2,266 | 今天 | 协议本体 | `src/a2a/server/agent_execution/agent_executor.py` |
| [mims-harvard/ToolUniverse](https://github.com/mims-harvard/ToolUniverse) | 1,813 | 今天 | 2,700+ 工具注册层 | `src/` 工具注册表 + `compact_mode` 怎么把工具压到 4–5 个 |
| [genomoncology/biomcp](https://github.com/genomoncology/biomcp) | 687 | 2026-11-10 | 生信数据总线 MCP（Rust） | `src/cli/commands.rs`；`uv tool install biomcp-cli` |
| [PDBeurope/PDBe-MCP-Servers](https://github.com/PDBeurope/PDBe-MCP-Servers) | 48 | 2026-11-15 | EBI 官方结构 MCP | `pdbe_mcp_server/server.py`；`uvx pdbe-mcp-server` |

加分项：`charlesxu90/ProteinMCP` 77★（36 个蛋白设计 MCP 编排）、`Future-House/finch` 106★（Jupyter 数据分析 agent，本仓库已试接）、`Genentech/SpatialAgent` 226★（72 工具，空间组学）。

**可直接 pip 装的（2026-12-01 实测，本仓库已包成节点）**

| 包 | 版本 | 依赖 | 调用面 | 备注 |
|---|---|---|---|---|
| `clawbio` | 0.7.1 | 17 | `run_skill(name, **kw)`，97 个技能 | 技能含 GWAS / 变异注释 / scRNA / 药代 |
| `abi-agent` | 1.7.0 | 20 | CLI `abi query` + MCP + 工具描述符 | 核心包无插件，需另装 `abi-agent-plugin-*` |
| `tooluniverse` | 1.5.12 | 105 | `run_one_function({name, arguments})` | **2745 个工具**，一个节点覆盖一大片 |
| `virtual-lab` | 1.2.0 | 11（含 torch） | Python 包 | Nature 2025 那篇 92 个纳米抗体的官方实现 |

---

## 5. 切入点（写论文时再看）

**A. 结构断言的可验证性基准**。所有 protein agent 论文只评"任务准确率"，没人评"每条结论是否被 artifact 支持"。指标按错误代价加权。投 *Bioinformatics* → *Nature Methods*。

**B. A2A 的 `protein-structure` 扩展规范**。A2A 有现成 extension 机制（URI + `capabilities.extensions` + `A2A-Extensions` 头），但没人定义过结构生物学的扩展：mmCIF 引用语义、pLDDT/PAE 摘要 schema、残基映射、provenance。投 *Nature Methods* Comment 或 *Bioinformatics*。

**C. 跨模态落地**。通道蛋白突变 → 结构 → 电生理表型（SCN1A 类），配 EEG 表型检索。投 *Brain* / *Epilepsia*。

---

## 6. 实测记录

```
stage1（2026-11-30）: struct-fetcher → struct-analyst 端到端 11 s
  EGFR P00533 v6: n_res=1210, pLDDT mean 75.9, ≥90 占 47.4%
  错误路径 NOPE123: TASK_STATE_FAILED（不是 REJECTED）

agents（2026-12-01）:
  lit-node 4.8 s / 0 token     db-node 2.0 s / 0 token
  sum-node glm-4-flash 3.7 s   glm-4.7-flash 9.2 s
  降级测试: db-node 失败后，sum-node 明说"缺少数据库信息"，未编造
```
