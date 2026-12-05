"""clawbio-node :8021 — 第三方技能库（clawbio）包成 A2A。主 venv 只有壳，真跑在 .venv-clawbio。"""
import json, os, pathlib, subprocess

from host import serve

ROOT = pathlib.Path(__file__).parent.parent
PY = ROOT / ".venv-clawbio" / "Scripts" / "python.exe"
RUN = ("import sys,json;from clawbio import run_skill;"
       "print(json.dumps(run_skill(sys.argv[1], **json.loads(sys.argv[2])), default=str))")


def _py(code: str, *args: str) -> str:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # clawbio 会 print 中文/符号，GBK 控制台会炸
    r = subprocess.run([str(PY), "-c", code, *args], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=900)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-400:])
    return r.stdout.strip().splitlines()[-1]


SKDIR = ROOT / ".venv-clawbio" / "Lib" / "site-packages" / "clawbio" / "skills"


def skills() -> list:
    # list_skills() 只 print 不返回，直接读技能目录
    return sorted(p.name for p in SKDIR.glob("*") if p.is_dir()) if SKDIR.exists() else []


def run(q: str) -> dict:
    """输入形如 'gwas-lookup rsid=rs3798220' 或 'pharmgx demo=true'。"""
    parts = q.split()
    kw = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
    kw = {k: (v == "true" if v in ("true", "false") else v) for k, v in kw.items()}
    return json.loads(_py(RUN, parts[0], json.dumps(kw)))


if __name__ == "__main__":
    n = len(skills())
    serve("clawbio-node", f"生信技能库 clawbio（{n} 个技能：GWAS / 变异注释 / scRNA / 药代）", run, 8021)
