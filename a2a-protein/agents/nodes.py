"""三个节点的业务函数。换领域 = 换这三个函数，host.py 不动。"""
import json, os, pathlib

os.environ.setdefault('LANGCHAIN_OPENAI_TCP_KEEPALIVE', '0')

import httpx
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv(pathlib.Path(__file__).parent.parent / ".env")
UA = {"User-Agent": "a2a-demo/1.0 (research)"}
CLIENT = {"trust_env": False}  # 系统代理挂了，不让 httpx 走它


def epmc(q: str) -> dict:
    r = httpx.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                  params={"query": q, "format": "json", "pageSize": 5, "resultType": "lite"},
                  headers=UA, timeout=30, **CLIENT)
    r.raise_for_status()
    d = r.json()
    return {"query": q, "hits": d["hitCount"],
            "top": [{"title": h.get("title"), "journal": h.get("journalTitle"),
                     "year": h.get("pubYear"), "pmid": h.get("pmid"), "doi": h.get("doi")}
                    for h in d["resultList"]["result"]]}


def uniprot(q: str) -> dict:
    # 先用 gene_exact 精确匹配，避免 "TP53" 命中 MDM2 那种模糊结果
    for query in (f"gene_exact:{q} AND organism_id:9606 AND reviewed:true",
                  f"({q}) AND organism_id:9606 AND reviewed:true"):
        r = httpx.get("https://rest.uniprot.org/uniprotkb/search",
                      params={"query": query, "format": "json", "size": 1},
                      headers=UA, timeout=30, **CLIENT)
        r.raise_for_status()
        res = r.json().get("results") or []
        if res:
            break
    if not res:
        raise ValueError(f"no human UniProt entry for {q!r}")
    p = res[0]
    return {"query": q, "accession": p["primaryAccession"],
            "protein": p["proteinDescription"]["recommendedName"]["fullName"]["value"],
            "length": p["sequence"]["length"],
            "genes": [g["geneName"]["value"] for g in p.get("genes", []) if "geneName" in g]}


def _chain():
    """LLM_CHAIN 是 JSON 数组，按顺序试；没配就退回智谱单模型。"""
    raw = os.environ.get("LLM_CHAIN")
    if raw:
        # 没填 key 的占位项直接跳过，免得每次白等一次超时
        return [c for c in json.loads(raw) if c.get("key") and "REPLACE" not in c["key"]]
    return [{"base": os.environ["ZHIPU_BASE"], "key": os.environ["ZHIPU_API_KEY"],
             "model": os.environ.get("GLM_MODEL", os.environ["ZHIPU_MODEL"])}]


def summarize(text: str) -> dict:
    last = None
    for c in _chain():
        try:
            llm = ChatOpenAI(model=c["model"], api_key=c["key"], base_url=c["base"],
                             temperature=0, timeout=90,
                             http_client=httpx.Client(trust_env=False))
            msg = llm.invoke([
                ("system", "你是生信分析助手。只依据输入的证据下结论，数字必须来自输入；证据不足就说不足。"),
                ("user", text),
            ])
            if not (msg.content or "").strip():   # 免费档偶尔吐空，当失败处理
                raise ValueError("empty")
            return {"summary": msg.content, "model": c["model"]}
        except Exception as e:
            last = f"{c['model']}: {type(e).__name__}"
            continue
    raise RuntimeError(f"all models failed, last={last} 落了 {len(_chain())} 次")


if __name__ == "__main__":  # 不启服务，先验函数
    print(epmc("TP53 CRISPR"))
    print(uniprot("TP53"))
