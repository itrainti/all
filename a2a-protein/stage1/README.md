# stage1 — A2A 微缩版（72 小时）

两个独立进程的 A2A agent，一条真实的链：

```
client ──SendMessage──> struct-fetcher (:8001) ──> AlphaFold DB
                              │  artifact: {text 摘要, url → AF-P00533-v6.cif}
                              ▼
client ──SendMessage──> struct-analyst (:8002) ──> gemmi 解析 / pLDDT 统计
                              │  artifact: {text 统计 JSON, url → report-*.md}
```

## 跑

```bash
python -m venv .venv && . .venv/Scripts/activate
pip install "a2a-sdk[http-server]" fastapi uvicorn httpx gemmi

python stage1/agent_a.py     # 终端 1
python stage1/agent_b.py     # 终端 2
python stage1/client.py P00533   # 终端 3
```

## 不写代码也能用（官方 CLI）

```powershell
.\bin\a2a.exe card get http://127.0.0.1:8001
.\bin\a2a.exe send -a http://127.0.0.1:8001 "P00533" --stream
```

实测输出：

```
Name:         struct-fetcher
Interfaces:   JSONRPC (A2A v1.0)  http://127.0.0.1:8001/a2a/jsonrpc
Skills:       fetch_af  Fetch AlphaFold model

Status:   submitted
[status] working: resolving on AlphaFold DB...
[artifact] {"uniprot": "P00533", ... "bytes": 1127973} file: AF-P00533-v6.cif
[status] completed
```

## 三个必看

1. `curl http://127.0.0.1:8001/.well-known/agent-card.json | jq .`
   —— 发现是靠这个约定路径，不是靠你配的 URL。
2. `agent_a.py` 的 `add_artifact()`：`Part(text=...)` 和 `Part(url=...)` **并列**。
   数据本体永远走 url，消息里只有引用。这就是生信场景里唯一可行的载荷设计。
3. 传一个不存在的 accession（`python stage1/client.py XXXXX`），看 Task 走到 `FAILED`。

## Block 2：不用 SDK，纯 curl

```bash
curl -s http://127.0.0.1:8001/a2a/jsonrpc \
  -H 'Content-Type: application/json' -H 'A2A-Version: 1.0' \
  -d '{"jsonrpc":"2.0","id":1,"method":"SendMessage",
       "params":{"message":{"messageId":"m1","role":"ROLE_USER",
                            "parts":[{"text":"P00533"}]}}}' | jq .
```

## 实测输出（2026-11-30，a2a-sdk 1.4.0 / Python 3.13 / gemmi 0.7.5）

```
[1] struct-fetcher  <- P00533
  card    : struct-fetcher  [('JSONRPC', '1.0')]
  state   : TASK_STATE_WORKING  resolving on AlphaFold DB...
  artifact: prediction
  state   : TASK_STATE_COMPLETED
    -> artifact reference: file:///D:/data/a2a-protein/stage1/artifacts/AF-P00533-v6.cif
[2] struct-analyst  <- file:///.../AF-P00533-v6.cif
  state   : TASK_STATE_WORKING  reading structure and scoring pLDDT...
  artifact: report
  state   : TASK_STATE_COMPLETED

{"file": "AF-P00533-v6.cif", "n_res": 1210, "mean": 75.9, "median": 89.1,
 "min": 23.8, "max": 98.6, "frac_ge_90": 0.474, "frac_ge_70": 0.707,
 "frac_lt_50": 0.228, "verdict": "confident"}
```

失败路径（`client.py NOPE123`）：AlphaFold 返回 400，Task 落到
`TASK_STATE_FAILED`，错误信息进 `status.message`——注意**不是** `REJECTED`。
（`REJECTED` 的语义是"agent 决定不接这个任务"，业务错误应该用 `FAILED`。）

裸 JSON-RPC 的返回（节选）：

```json
{"result": {"task": {"id": "920a…", "status": {"state": "TASK_STATE_COMPLETED"},
  "artifacts": [{"name": "prediction", "parts": [
     {"text": "{\"uniprot\":\"P00533\",\"version\":6,\"sha256\":\"485413c9…\",\"bytes\":1127973}"},
     {"url": "file:///D:/…/AF-P00533-v6.cif", "mediaType": "chemical/x-cif"}]}]}},
 "id": 1, "jsonrpc": "2.0"}
```

一个 1.1 MB 的结构，消息里走的只有 150 字节。这就是全部要点。

## SDK 1.4.0 实测踩到的四个坑（已修，勿再踩）

1. `TaskUpdater` 的方法是 **`failed()`**，不是 `fail()`。
2. **必须先 enqueue 一个 `Task`**，再发任何状态更新，否则客户端报
   `InvalidAgentResponseError: Agent should enqueue Task before TaskStatusUpdateEvent`。
3. `Part(data={"k": v})` **直接传 dict 会抛错**（protobuf Value 没有这个字段）。
   要 `json_format.ParseDict(d, Value())`，而且**整数会变成 float**（`6` → `6.0`）——
   科研 payload 里这就是精度事故。所以本 demo 一律 `Part(text=json.dumps(...))`。
4. `create_client()` 可以直接吃 URL 字符串，不必先 `A2ACardResolver`；
   `ClientConfig` 确实有 `streaming` 字段。
