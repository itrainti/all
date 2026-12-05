"""起三个节点：python agents/run.py"""
import threading, time

from host import serve
from nodes import epmc, summarize, uniprot

NODES = [
    ("lit-node", "Europe PMC 文献检索", epmc, 8011),
    ("db-node", "UniProt 蛋白事实", uniprot, 8012),
    ("sum-node", "GLM 证据汇总", summarize, 8013),
]

if __name__ == "__main__":
    for name, desc, fn, port in NODES:
        threading.Thread(target=serve, args=(name, desc, fn, port), daemon=True).start()
    print("up:", ", ".join(f"{n}:{p}" for n, _, _, p in NODES), flush=True)
    while True:
        time.sleep(3600)
