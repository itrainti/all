"""模型探针：三关自动判分。用法：
   OPENAI_API_KEY=... OPENAI_BASE=... PROBE_MODEL=... python tests/probe.py
"""
import json, os, re, sys, time

from openai import OpenAI

cli = OpenAI(api_key=os.environ["OPENAI_API_KEY"],
             base_url=os.environ.get("OPENAI_BASE"),
             timeout=120,
             http_client=__import__("httpx").Client(trust_env=False))
MODEL = os.environ.get("PROBE_MODEL", "glm-4-flash")

TOOL = {"type": "function", "function": {
    "name": "get_plddt", "description": "Get mean pLDDT for a UniProt accession",
    "parameters": {"type": "object", "properties": {"acc": {"type": "string"}}, "required": ["acc"]}}}


def chat(**kw):
    t = time.time()
    for i in range(4):  # 免费档经常 429
        try:
            r = cli.chat.completions.create(model=MODEL, temperature=0, **kw)
            return r, round(time.time() - t, 1)
        except Exception as e:
            if i == 3 or "429" not in str(e):
                raise
            time.sleep(3 * (i + 1))


def t1_tool():
    r, s = chat(messages=[{"role": "user", "content": "P00533 的结构置信度是多少？用工具查。"}],
                tools=[TOOL], tool_choice="auto", max_tokens=2000)
    calls = r.choices[0].message.tool_calls
    if not calls:
        return False, f"没调工具（只回文字） {s}s"
    f = calls[0].function
    ok = f.name == "get_plddt" and "P00533" in f.arguments
    return ok, f"{f.name}({f.arguments}) {s}s"


def t2_code():
    q = ("只输出 Python 代码，不要解释。写函数 top_k_freq(xs, k)，返回出现次数最多的 k 个元素，"
         "按次数降序、同次数按元素原顺序。")
    r, s = chat(messages=[{"role": "user", "content": q}], max_tokens=2000)
    txt = r.choices[0].message.content or ""
    m = re.search(r"```(?:python)?\n(.*?)```", txt, re.S)
    code = m.group(1) if m else txt
    ns = {}
    try:
        exec(code, ns)
        f = ns["top_k_freq"]
        ok = f([1, 1, 2, 3, 3, 3], 2) == [3, 1] and f(["a", "b", "a"], 1) == ["a"]
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:40]} | 原文: {txt[:70]!r} {s}s"
    return ok, f"{'通过' if ok else '结果错'} {s}s"


def t3_loop():
    """两跳：先查 id，再用 id 查名字。检查是否按顺序调两次。"""
    tools = [
        {"type": "function", "function": {"name": "find_gene_id", "description": "gene symbol -> id",
         "parameters": {"type": "object", "properties": {"sym": {"type": "string"}}, "required": ["sym"]}}},
        {"type": "function", "function": {"name": "get_gene_name", "description": "id -> full name",
         "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}},
    ]
    msgs = [{"role": "user", "content": "TP53 的完整蛋白名是什么？先查 id 再用 id 查名字。"}]
    r, s = chat(messages=msgs, tools=tools, tool_choice="auto", max_tokens=2000)
    c1 = r.choices[0].message.tool_calls
    if not c1 or c1[0].function.name != "find_gene_id":
        return False, f"第一跳就不对 {s}s"
    msgs += [r.choices[0].message, {"role": "tool", "tool_call_id": c1[0].id, "content": '{"id":"7157"}'}]
    r2, s2 = chat(messages=msgs, tools=tools, tool_choice="auto", max_tokens=2000)
    c2 = r2.choices[0].message.tool_calls
    ok = bool(c2) and c2[0].function.name == "get_gene_name" and "7157" in c2[0].function.arguments
    return ok, f"第二跳 {'对' if ok else '错'} {s}+{s2}s"


if __name__ == "__main__":
    print(f"model: {MODEL}")
    for name, fn in (("T1 工具调用", t1_tool), ("T2 写代码", t2_code), ("T3 两跳 agent", t3_loop)):
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {str(e)[:80]}"
        print(f"  {'PASS' if ok else 'FAIL'}  {name:12s} {detail}")
