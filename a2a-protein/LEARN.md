# 学习路线（按顺序走，每节都有术语表）

> 这份文档只讲**你现在要做什么**。研究成果、论文清单、仓库清单在 `ROADMAP.md`，等第 7 课再看。
> 所有代码都在本仓库，能直接跑；标 ✅ 的是我实际跑通过的。

---

## 路线全图

```
L1 一个 agent 是什么        →  stage1/bio_agent.py        ✅
L2 把函数变成服务（A2A）    →  agents/host.py             ✅
L3 多个节点一起干活          →  agents/run.py + a2a CLI     ✅
L4 让它便宜、让它不崩        →  确定性节点 / 降级 / 换模型   ✅
L5 接别人的东西              →  MCP / 第三方 agent / 环境隔离  ⏳
L6 证明它有用                →  评测（还没有）
L7 往下走                    →  ROADMAP.md 的论文与仓库
```

新东西加进来时，按**它在链条哪一环**归位：工具（L1）→ 服务（L2）→ 调度（L3）→ 成本与可靠性（L4）→ 外部集成（L5）→ 评测（L6）。

---

## L1 一个 agent 是什么

**目标**：让模型自己决定"先调哪个工具、再回答什么"，而不是你写死流程。

**要做的**：跑 `stage1/bio_agent.py`，问它一句 `P00533 的结构模型可信吗？`

它内部发生了三件事：

1. 模型看到两个工具的说明（`get_model`、`plddt_stats`）；
2. 模型**自己决定**调用 `plddt_stats(acc="P00533")`；
3. 工具返回真实数字，模型拿数字组织语言。

实测输出：`mean_plddt 75.9，n_res 1210，frac_ge_90 0.474` —— 和本地 gemmi 算的一模一样。

**术语**

| 术语 | 一句话定义 | 类比 |
|---|---|---|
| LLM（大模型） | 只会"接着往下写"的概率模型 | 一个很会写字但没见过你数据的实习生 |
| Token | 模型计费/计长度的最小单位，约 0.5～1 个汉字 | 字数 |
| 工具调用（tool calling / function calling） | 模型输出的不是文字，而是一个"请帮我执行这个函数"的结构化请求 | 实习生递给你一张请求单 |
| Agent | 模型 + 工具 + 一个"循环直到搞定"的外壳 | 会打请求单、看结果、再打的实习生 |
| Context（上下文） | 这次对话里模型能看到的全部内容，有长度上限 | 桌面上能摊开的纸的总面积 |

**验收**：能说出"模型没有自己算 pLDDT，它只是决定去调工具"。

---

## L2 把函数变成服务（A2A）

**目标**：让**另一个进程**能给你派活。这一步之后，"调你的东西"就不需要读你的代码。

**要做的**：

```bash
python agents/run.py                                   # 起三个节点
./bin/a2a.exe card get http://127.0.0.1:8011           # 看它能干什么
./bin/a2a.exe send -a http://127.0.0.1:8011 "TP53"     # 派活
```

`agents/host.py` 只有 65 行，做三件事：**报告我是谁**（Agent Card）、**接活**（Task）、**交结果**（Artifact）。换领域时只改一个 `fn`。

**A2A 到底解决什么**：两个进程互相不认识、可能用不同语言写、在不同机器上——它们靠一份**说明书**（Agent Card）和一个**任务协议**（Task 状态机）协作，不需要共享代码。

**术语**

| 术语 | 一句话定义 | 类比 |
|---|---|---|
| A2A（Agent2Agent） | 让两个 agent 进程互相派活的开放协议 | 公司之间的公文格式 |
| MCP | 让一个 agent 调用工具/数据源的协议 | 公司内部的审批表单（等级更低、更细） |
| Agent Card | 一个 JSON，声明"我叫什么、能干什么、怎么连我" | 名片 + 服务目录 |
| Task | 一次有状态的工作单元，有 id、有状态、有历史 | 一张工单 |
| 状态机 | Task 只能按固定几个状态走：`SUBMITTED → WORKING → COMPLETED / FAILED / INPUT_REQUIRED` | 快递的物流状态 |
| Message / Part | agent 之间说的话；Part 是话里的一小块（文本 / 文件链接 / 结构化数据） | 邮件正文和附件 |
| Artifact | 任务的产出物（结果文件或结构化数据） | 交付物 |
| JSON-RPC | 一种"调远程函数"的简单格式：`{"method":"SendMessage", "params":{...}}` | 打电话报事由 |

**验收**：`curl` 手动发一条 `SendMessage` 也能拿到结果 —— 说明你懂了它不是魔法。

---

## L3 多个节点一起干活

**目标**：一个任务拆给几个节点并行做，再汇总。**调度是谁？是你（Claude Code），不是代码。**

**要做的**：并行发两个请求，收 artifact，拼成一段文本发给第三个节点。

```bash
./bin/a2a.exe send -o json -a http://127.0.0.1:8011 "TP53 CRISPR" > lit.json &
./bin/a2a.exe send -o json -a http://127.0.0.1:8012 "TP53"        > db.json  &
wait
./bin/a2a.exe send -a http://127.0.0.1:8013 "$(cat merged.txt)"
```

实测：文献节点 4.8 s、数据库节点 2.0 s、汇总节点 9.2 s。

**为什么这算"调度"**：谁先跑、谁并行、失败了怎么办、结果怎么拼——这些决策在**你**脑子里，不在代码里。这就是"编排器是 Claude Code 时，调度 0 行代码"的意思。

**术语**

| 术语 | 一句话定义 | 类比 |
|---|---|---|
| 编排器（orchestrator） | 决定谁干活、干什么、怎么合并的角色 | 工头 |
| 分发（dispatch） | 把子任务发给某个节点 | 派工单 |
| 聚合（aggregate） | 把多个结果合成一个 | 汇总报告 |
| 节点（node） | 网络里一个可被调用的 agent 进程 | 一个工位 |

**验收**：能画出你刚跑的那张"谁先谁后"的图。

---

## L4 让它便宜、让它不崩

**目标**：搞清楚钱花在哪，以及一个节点挂了会怎样。

**钱的真相**：不省钱的地方是"让 LLM 去做本来不用判断的事"。

| 做法 | token | 说明 |
|---|---|---|
| 让 LLM 写 HTTP 请求、解析 JSON | 每次约 3k | 又慢又贵还可能写错 |
| 写成一个确定性函数 | **0** | 快 100 倍，永不出错 |

所以：**能写成函数的就别交给模型**。模型只做"决定调哪个、怎么解释结果"。

**不崩的真相**：给 db-node 传一个不存在的基因，它返回 `FAILED` 而不是让整个进程挂掉；汇总节点只拿到一半证据时，会明说"缺少数据库信息"，**不编**。

**术语**

| 术语 | 一句话定义 | 类比 |
|---|---|---|
| 确定性节点 | 同样输入永远同样输出，不依赖模型 | 计算器 |
| 降级（graceful degradation） | 少一个零件也能跑，只是能力打折 | 备用轮胎 |
| 幻觉（hallucination） | 模型编出一个看起来合理但不存在的事实 | 背书背串了 |
| 编排成本 | 调度本身花掉的钱（token / 时间） | 管理费 |

**验收**：能说出你这个系统里哪一步是 0 token、哪一步花钱、为什么。

---

## L5 接别人的东西（下一步）

**目标**：把自己的函数换成**别人写好的** agent / 工具。

三条路，按成本从低到高：

| 路子 | 例子 | 代价 | 现状 |
|---|---|---|---|
| 别人的**数据/工具 API** | UniProt、PDBe、Europe PMC | 免费、免 key | ✅ 已在用 |
| 别人的 **MCP server** | PDBe MCP、BioMCP | 起一个进程 | 没试 |
| 别人的**完整 agent** | Finch、SpatialAgent、Biomni | 重依赖 / 要 key / 要 GPU | ✅ Finch 已跑通（要强模型） |

### 已经接进来的（2026-12-01 实测）

| 节点 | 包 | 调用面 | 状态 |
|---|---|---|---|
| `clawbio-node :8021` | clawbio 0.7.1（97 个技能：GWAS / 变异注释 / scRNA / 药代） | `run_skill(name, **kw)` | ✅ `pharmgx demo=true` 出 html+json |
| `abi-node :8022` | abi-agent 1.7.0 + metatranscriptomics 插件 | CLI `abi query --type X --what Y` | ✅ 返回 pipeline 阶段 |
| `tools-node :8023` | tooluniverse 1.5.12（**2745 个工具**） | `run_one_function({name, arguments})` | ✅ UniProt 查名成功 |
| `finch-node :8014` | Future-House Finch（Jupyter 数据分析） | `ldp` rollout | ⏳ 能执行代码，弱模型跑不完循环 |

**两个教训**：
1. **"框架"往往是空壳**：abi-agent 核心包一个插件都不带（`abi list tools` 返回 `[]`），价值全在插件里。
2. **弱模型跑不动 agent 循环**：glm-4-flash 在 Finch 里 4 步写不出一行代码；glm-4.7-flash 第 1 步就开始写 pandas 并真跑了。**同一个框架，换模型就是能不能用的分界线。**

> **关于 Docker**：我之前说 Finich 要 Docker，**说错了**。Finch 的 `USE_DOCKER` 默认就是 `false`，用本地 Jupyter kernel 就能跑；Docker 只在你要那套预装生信库的镜像（scanpy、seurat 等）时才需要。所以这轮**不用装 Docker**——真要装，得管理员权限 + 重启，不值得为了一个 demo 付这个代价。

**包装别人 agent 的三种姿势**（`host.py` 一个模板通吃）：

| 对方是什么 | 怎么包 | 例子 |
|---|---|---|
| 一个函数 / 一个库 | 直接 `serve(name, desc, fn, port)` | UniProt 查询、gemmi 分析 |
| 一个 CLI | `subprocess.run([...])` 拿 stdout | `uvx pdbe-mcp-server`、`a2a` 自己 |
| 自带 async 循环的 agent | 包它的 `run()`，用独立 venv | Finch、SpatialAgent、Biomni |

**关键技术点：环境隔离。** A2A 让每个节点可以是**独立进程、独立 venv、独立 Python 版本**。所以 Finch 那堆重依赖（jupyter、pandas 锁定版本）装在 `.venv-finch` 里，主环境一点不脏。这不是麻烦，这是协议最大的好处。

**Colab 上跑重 agent**：可以，但 Colab 没有公网入口，本地主 agent 连不上。两步解决：

```python
# Colab 里
!wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O cf
!chmod +x cf && ./cf tunnel --url http://127.0.0.1:8011 &   # 输出 https://xxx.trycloudflare.com
```
然后把隧道地址传给 `serve(..., public_url="https://xxx.trycloudflare.com")`——
**Agent Card 里必须写公网地址**，否则对方拿到的是 `127.0.0.1`，那是它自己的机器。

**术语**

| 术语 | 一句话定义 | 类比 |
|---|---|---|
| venv / 虚拟环境 | 一个独立的 Python 依赖目录 | 单独的工具箱 |
| Docker / 容器 | 把"操作系统 + 依赖"一起打包的运行环境 | 便携式实验室 |
| 依赖冲突 | 两个库要同一个包的不同版本，装一起就炸 | 两个人抢一把椅子 |

**验收**：能说出"为什么第三方 agent 不该装进主环境"。

---

## L6 证明它有用（还没做）

**目标**：不是"能跑"，而是"比单 agent 好，好在哪"。

要测的六个维度：

| 维度 | 怎么测 |
|---|---|
| 完成率 | 同一批任务，多节点 vs 单 agent 各自成功几次 |
| 正确性 | 结论里的数字能不能对上原始数据 |
| 可复现性 | 同样输入跑两次，结果是否一致 |
| 协作收益 | 多节点是否真的更好，还是只是更慢 |
| 成本 | token 数 × 单价 + 耗时 |
| 可替换性 | 换掉一个节点，系统还转不转 |

**这一节做出来，才是论文，不是 demo。**

**术语**

| 术语 | 一句话定义 | 类比 |
|---|---|---|
| 基准（benchmark） | 一套固定的题 + 固定的评分方式 | 高考卷 |
| 消融（ablation） | 拿掉一个部件再测，看它到底有没有用 | 拆零件测试 |
| 基线（baseline） | 用来对比的"最朴素做法" | 对照组 |

---

## L7 往下走

1. **读论文**：按 [`READING.md`](READING.md) 的顺序，每篇只读三段。
2. **查资料**：`ROADMAP.md` 的「论文」「仓库」两节是硬事实清单（DOI、星标、源码路径都核过）。
3. **接更多节点**：`agents/README.md` 里有已接进来的七个节点和它们的调用方式。

---

## 术语总表（速查）

| 术语 | 定义 |
|---|---|
| Agent | 模型 + 工具 + 循环 |
| Tool calling | 模型输出"请执行某函数"的结构化请求 |
| A2A | agent 之间派活的协议 |
| MCP | agent 调用工具的协议 |
| Agent Card | agent 的能力说明书（JSON） |
| Task | 一次有状态的工作，有 id 和状态机 |
| Artifact | 任务产出物 |
| Part | 消息/产出物里的一小块内容 |
| JSON-RPC | 远程调函数的简单格式 |
| 编排器 | 决定谁干什么的角色 |
| 确定性节点 | 不依赖模型的固定函数 |
| 降级 | 少部件也能跑 |
| 幻觉 | 模型编造事实 |
| venv | 独立 Python 环境 |
| Docker | 打包好的运行环境 |
| Benchmark | 固定题目 + 固定评分 |
