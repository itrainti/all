"""finch-node :8014 — 第三方 agent（Finch）包成 A2A。壳在主 venv，实际执行在 .venv-finch。"""
import json, os, pathlib, subprocess

from host import serve

ROOT = pathlib.Path(__file__).parent.parent
PY = ROOT / ".venv-finch" / "Scripts" / "python.exe"
BRIDGE = ROOT / "agents" / "finch_bridge.py"
DATA = ROOT / "agents" / "sample_proteins.csv"


def finch(q: str) -> dict:
    # Finch 的 ReAct 循环用 glm-4-flash 写不出代码，默认抬到 4.7
    env = {**os.environ, "NO_PROXY": "*", "GLM_MODEL": os.environ.get("GLM_MODEL", "glm-4.7-flash")}
    r = subprocess.run([str(PY), str(BRIDGE), q, str(DATA), "6"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, timeout=900)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-400:])
    return json.loads(r.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    serve("finch-node", "第三方 Jupyter 数据分析 agent（Finch）", finch, 8014)
