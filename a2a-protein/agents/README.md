# agents/ — 把任意东西挂成 A2A 节点

## 0. 一句话

A2A 不要求对面是 A2A。**任何能被一个函数、一个 CLI、一次 `run()` 调起来的东西，都能包成节点。**
`host.py` 就是那个适配器，65 行，写一次。

## 1. 节点清单（2026-12-01 实测）

| 节点 | 后端 | 跑在 | 输入 | 状态 |
|---|---|---|---|---|
| `lit-node :8011` | Europe PMC REST | 主 venv | 查询词 | ✅ 0 token |
| `db-node :8012` | UniProt REST | 主 venv | 基因名 | ✅ 0 token |
| `sum-node :8013` | GLM-4.x | 主 venv | 证据文本 | ✅ 免费模型 |
| `finch-node :8014` | [Finch](https://github.com/Future-House/finch)（第三方） | `.venv-finch` | 问题 + CSV | ✅ 能执行 notebook |
| `clawbio-node :8021` | [clawbio](https://pypi.org/project/clawbio/)（97 技能） | `.venv-clawbio` | `skill key=value` | ✅ |
| `abi-node :8022` | [abi-agent](https://pypi.org/project/abi-agent/) + 插件 | `.venv-abi` | `type what` | ✅ |
| `tools-node :8023` | [tooluniverse](https://pypi.org/project/tooluniverse/)（**2745 工具**） | `.venv-tools` | `tool key=value` | ✅ |

> 四个第三方节点都**跑在自己的 venv 里**，重依赖不进主环境——这是 A2A 相比"装一个包 import 进来"的真实优势。

## 2. 起

```bash
python agents/up.py        # 一条命令起全部七个节点，Ctrl-C 全停
```

各起各的也行：

```bash
python agents/run.py                                     # 三个自建节点
python agents/finch_node.py                              # :8014
python agents/clawbio_node.py                            # :8021
python agents/abi_node.py                                # :8022
NO_PROXY='*' ./.venv-tools/Scripts/python.exe agents/tools_node.py   # :8023
```

## 3. 用（编排器是 Claude Code，不写代码）

```bash
./bin/a2a.exe card get http://127.0.0.1:8023
./bin/a2a.exe send -a http://127.0.0.1:8021 "pharmgx demo=true"
./bin/a2a.exe send -a http://127.0.0.1:8023 "UniProt_get_recommended_name_by_accession accession=P00533"
./bin/a2a.exe send -a http://127.0.0.1:8022 "metatranscriptomics stages"
```

## 4. 三个真实教训

1. **"框架"常常是空壳**：`abi-agent` 装完 `abi list-types` 返回 `[]`，价值全在插件（`abi-agent-plugin-*`）里，得单独装 wheel。
2. **弱模型跑不动 agent 循环**：glm-4-flash 在 Finch 里 4 步写不出代码；glm-4.7-flash 第一步就开始写 pandas 并真执行了。同一个框架，换模型就是能不能用的分界线。
3. **控制台编码会炸**：clawbio 会 print 中文/符号，GBK 控制台直接 `UnicodeEncodeError`。子进程里必须 `PYTHONIOENCODING=utf-8`；`subprocess` 读 stderr 时加 `errors="replace"`，否则 finch 那类会写非 UTF-8 的库会让 reader 线程抛 `UnicodeDecodeError`，表现为"节点返回空"。

## 5. 两个环境坑

- **Windows 系统代理**：注册表里挂着 `127.0.0.1:7890` 但代理没开，`httpx`/`requests`/`pip` 全报 `SSL: UNEXPECTED_EOF`，`curl` 却正常。解法：`trust_env=False`，装包时 `NO_PROXY='*'`。
- **`a2a` CLI 的 `-o json`** 输出末尾会被后台任务追加 `[exited with code N]`，解析前先 `split("[exited")[0]`。
- **`a2a send` 默认超时很短**，跑几分钟的任务会报 `A2ACLI_ERR_TIMEOUT`。加 `--timeout 600s`，或用 `--async` 拿 task-id 后轮询 `a2a task get`。
