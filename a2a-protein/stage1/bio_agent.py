"""bio-agent :8003 — LangGraph ReAct + Zhipu GLM, over AlphaFold tools."""
import json, os, pathlib

import gemmi, httpx, uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Part, Task, TaskState, TaskStatus

load_dotenv(pathlib.Path(__file__).parent.parent / ".env")
ART = pathlib.Path(__file__).parent / "artifacts"
ART.mkdir(exist_ok=True)


def _fetch(acc: str):
    d = httpx.get(f"https://alphafold.ebi.ac.uk/api/prediction/{acc}", timeout=60).json()[0]
    p = ART / f"AF-{acc}-v{d['latestVersion']}.cif"
    if not p.exists():
        p.write_bytes(httpx.get(d["cifUrl"], timeout=120).content)
    return d, p


@tool
def get_model(acc: str) -> dict:
    """AlphaFold 模型元数据。输入 UniProt 登录号，如 P00533。"""
    d, _ = _fetch(acc)
    return {"uniprot": acc, "name": d["uniprotId"], "version": d["latestVersion"]}


@tool
def plddt_stats(acc: str) -> dict:
    """计算 AlphaFold 模型的 pLDDT 分布与可信度。输入 UniProt 登录号，如 P00533。"""
    _, p = _fetch(acc)
    ca = [a.b_iso for m in gemmi.read_structure(str(p)) for ch in m for r in ch for a in r if a.name == "CA"]
    if not ca:
        return {"error": "no CA atoms"}
    frac = lambda t: round(sum(v >= t for v in ca) / len(ca), 3)
    mean = sum(ca) / len(ca)
    return {"n_res": len(ca), "mean_plddt": round(mean, 1), "frac_ge_90": frac(90),
            "frac_lt_50": round(1 - frac(50), 3), "verdict": "confident" if mean >= 70 else "low-confidence"}


graph = create_agent(
    ChatOpenAI(model=os.environ["ZHIPU_MODEL"], api_key=os.environ["ZHIPU_API_KEY"],
               base_url=os.environ["ZHIPU_BASE"], temperature=0),
    tools=[get_model, plddt_stats],
    system_prompt="你是蛋白结构助手。任何关于结构可信度的问题，必须先调用 plddt_stats 工具；"
                  "回答里必须带上工具返回的 mean_plddt、n_res、frac_ge_90 三个真实数值，不许自己编。",
)


class BioAgent(AgentExecutor):
    async def cancel(self, context, event_queue):
        pass

    async def execute(self, context: RequestContext, queue: EventQueue):
        up = TaskUpdater(queue, context.task_id or "", context.context_id or "")
        await queue.enqueue_event(Task(
            id=context.task_id or "", context_id=context.context_id or "",
            status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
            history=[context.message] if context.message else [],
        ))
        await up.start_work(message=up.new_agent_message(parts=[Part(text="thinking")]))
        try:
            out = await graph.ainvoke({"messages": [("user", context.get_user_input())]})
            text = out["messages"][-1].content
        except Exception as e:
            return await up.failed(message=up.new_agent_message(parts=[Part(text=str(e))]))
        await up.add_artifact(parts=[Part(text=text)], name="answer", last_chunk=True)
        await up.complete()


CARD = AgentCard(
    name="bio-agent",
    description="Ask questions about a protein structure; answers are grounded in AlphaFold data",
    version="1.0.0",
    capabilities=AgentCapabilities(streaming=False, push_notifications=False),
    default_input_modes=["text/plain"],
    default_output_modes=["text/plain"],
    skills=[AgentSkill(id="structure_qa", name="Structure Q&A",
                       description="Answer whether an AlphaFold model is trustworthy",
                       tags=["protein", "structure", "llm"], examples=["P00533 的模型可信吗"])],
    supported_interfaces=[AgentInterface(protocol_binding="JSONRPC", protocol_version="1.0",
                                         url="http://127.0.0.1:8003/a2a/jsonrpc")],
)

handler = DefaultRequestHandler(agent_executor=BioAgent(), task_store=InMemoryTaskStore(), agent_card=CARD)
app = FastAPI()
add_a2a_routes_to_fastapi(app,
    agent_card_routes=create_agent_card_routes(agent_card=CARD),
    jsonrpc_routes=create_jsonrpc_routes(request_handler=handler, rpc_url="/a2a/jsonrpc"))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8003, log_level="warning")
