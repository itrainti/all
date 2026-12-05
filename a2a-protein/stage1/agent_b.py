"""struct-analyst :8002 — mmCIF -> pLDDT report."""
import json, pathlib, statistics, tempfile
from urllib.parse import urlparse
from urllib.request import url2pathname

import gemmi, httpx, uvicorn
from fastapi import FastAPI
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Part, Task, TaskState, TaskStatus

OUT = pathlib.Path(__file__).parent / "artifacts"
OUT.mkdir(exist_ok=True)


def local(ref: str) -> pathlib.Path:
    if ref.startswith(("http://", "https://")):
        data = httpx.get(ref, timeout=60, follow_redirects=True)
        data.raise_for_status()
        tmp = pathlib.Path(tempfile.gettempdir()) / pathlib.Path(urlparse(ref).path).name
        tmp.write_bytes(data.content)
        return tmp
    return pathlib.Path(url2pathname(urlparse(ref).path)) if ref.startswith("file://") else pathlib.Path(ref)


def score(path: pathlib.Path) -> dict:
    st = gemmi.read_structure(str(path))
    ca = [a.b_iso for m in st for ch in m for r in ch for a in r if a.name == "CA"]
    if not ca:
        raise ValueError("no CA atoms")
    frac = lambda t: round(sum(v >= t for v in ca) / len(ca), 3)
    return {"file": path.name, "n_res": len(ca), "mean": round(statistics.mean(ca), 1),
            "median": round(statistics.median(ca), 1), "min": round(min(ca), 1),
            "frac_ge_90": frac(90), "frac_ge_70": frac(70), "frac_lt_50": round(1 - frac(50), 3)}


class Analyst(AgentExecutor):
    async def cancel(self, context, event_queue):
        pass

    async def execute(self, context: RequestContext, queue: EventQueue):
        up = TaskUpdater(queue, context.task_id or "", context.context_id or "")
        await queue.enqueue_event(Task(
            id=context.task_id or "", context_id=context.context_id or "",
            status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
            history=[context.message] if context.message else [],
        ))
        await up.start_work(message=up.new_agent_message(parts=[Part(text="scoring")]))

        ref = context.get_user_input().strip().split()[-1]
        try:
            rep = score(local(ref))
        except Exception as e:
            return await up.failed(message=up.new_agent_message(parts=[Part(text=f"{ref}: {e}")]))

        md = "\n".join([
            f"# {rep['file']}", "",
            f"- residues: {rep['n_res']}",
            f"- pLDDT mean {rep['mean']} / median {rep['median']} / min {rep['min']}",
            f"- >=90: {rep['frac_ge_90']:.0%}   >=70: {rep['frac_ge_70']:.0%}   <50: {rep['frac_lt_50']:.0%}",
            f"- call: **{'confident' if rep['mean'] >= 70 else 'low-confidence'}**",
        ])
        out = OUT / f"report-{pathlib.Path(rep['file']).stem}.md"
        out.write_text(md, encoding="utf-8")

        await up.add_artifact(parts=[
            Part(text=json.dumps(rep)),
            Part(url=out.resolve().as_uri(), media_type="text/markdown", filename=out.name),
        ], name="report", last_chunk=True)
        await up.complete()


CARD = AgentCard(
    name="struct-analyst",
    description="pLDDT distribution + confidence call for an mmCIF",
    version="1.0.0",
    capabilities=AgentCapabilities(streaming=True, push_notifications=False),
    default_input_modes=["text/plain"],
    default_output_modes=["text/plain"],
    skills=[AgentSkill(id="score_plddt", name="pLDDT report",
                       description="Given a structure reference, report pLDDT and whether to trust it",
                       tags=["protein", "plddt"], examples=["file:///D:/tmp/AF-P00533-v6.cif"])],
    supported_interfaces=[AgentInterface(protocol_binding="JSONRPC", protocol_version="1.0",
                                         url="http://127.0.0.1:8002/a2a/jsonrpc")],
)

handler = DefaultRequestHandler(agent_executor=Analyst(), task_store=InMemoryTaskStore(), agent_card=CARD)
app = FastAPI()
add_a2a_routes_to_fastapi(app,
    agent_card_routes=create_agent_card_routes(agent_card=CARD),
    jsonrpc_routes=create_jsonrpc_routes(request_handler=handler, rpc_url="/a2a/jsonrpc"))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8002, log_level="warning")
