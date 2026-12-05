"""abi-node :8022 — 第三方 CLI（abi-agent）包成 A2A。输入 'type [stages|tools|resources]'。"""
import json, pathlib, subprocess

from host import serve

ROOT = pathlib.Path(__file__).parent.parent
ABI = ROOT / ".venv-abi" / "Scripts" / "abi.exe"


def run(q: str) -> dict:
    parts = (q.split() + ["stages"])[:2]
    r = subprocess.run([str(ABI), "query", "--type", parts[0], "--what", parts[1]],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-300:])
    return json.loads(r.stdout)["result"]


def types() -> list:
    r = subprocess.run([str(ABI), "list-types"], capture_output=True, text=True, encoding="utf-8")
    return [t["type"] for t in json.loads(r.stdout)] if r.returncode == 0 else []


if __name__ == "__main__":
    n = types()
    serve("abi-node", f"ABI 插件化分析流水线元数据（已装 {n}）", run, 8022)
