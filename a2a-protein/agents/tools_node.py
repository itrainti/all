"""tools-node :8023 — ToolUniverse（2745 个工具）包成 A2A。
用 .venv-tools 的 python 启动：它自带 a2a-sdk，重依赖不进主环境。"""
import json

from tooluniverse import ToolUniverse

from host import serve

TU = ToolUniverse()
TU.load_tools(quiet=True)


def run(q: str) -> dict:
    """输入 'tool_name key=value key2=value2'，例如
       'UniProt_get_recommended_name_by_accession accession=P00533'。"""
    parts = q.split()
    args = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
    return {"tool": parts[0], "result": TU.run_one_function({"name": parts[0], "arguments": args})}


if __name__ == "__main__":
    serve("tools-node", f"ToolUniverse 工具箱（{len(TU.all_tools)} 个工具）", run, 8023)
