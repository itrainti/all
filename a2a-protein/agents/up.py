"""一条命令起全部节点：python agents/up.py（Ctrl-C 全停）"""
import pathlib, subprocess, sys, time

ROOT = pathlib.Path(__file__).parent.parent
MAIN = ROOT / ".venv" / "Scripts" / "python.exe"
VENV = lambda n: ROOT / f".venv-{n}" / "Scripts" / "python.exe"

# (名字, 解释器, 脚本, 端口)
NODES = [
    ("lit/db/sum", MAIN, "agents/run.py", "8011-8013"),
    ("finch", MAIN, "agents/finch_node.py", "8014"),
    ("clawbio", MAIN, "agents/clawbio_node.py", "8021"),
    ("abi", MAIN, "agents/abi_node.py", "8022"),
    ("tools", VENV("tools"), "agents/tools_node.py", "8023"),
]

if __name__ == "__main__":
    procs = []
    for name, py, script, port in NODES:
        if not py.exists():
            print(f"skip {name}: {py} 不存在")
            continue
        procs.append((name, subprocess.Popen([str(py), script], cwd=ROOT)))
        print(f"up  :{port:10s} {name}")
    print("\n卡口: ./bin/a2a.exe card get http://127.0.0.1:8023")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        for name, p in procs:
            p.terminate()
        print("\nall stopped")
