"""struct-fetcher :8001 — UniProt acc -> AlphaFold mmCIF."""
import hashlib, json, pathlib

import httpx, uvicorn
from fastapi import FastAPI
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Part, Task, TaskState, TaskStatus

AF = "https://alphafold.ebi.ac.uk/api/prediction"
ART = pathlib.Path(__file__).parent / "artifacts"
ART.mkdir(exist_ok=True)


class Fetcher(AgentExecutor):
    async def cancel(self, context, event_queue):
        pass

    async def execute(self, context: RequestContext, queue: EventQueue):
        up = TaskUpdater(queue, context.task_id or "", context.context_id or "")
        # SDK 要求先入队 Task，才能发状态更新
        await queue.enqueue_event(Task(
            id=context.task_id or "", context_id=context.context_id or "",
            status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
            history=[context.message] if context.message else [],
        ))
        await up.start_work(message=up.new_agent_message(parts=[Part(text="fetching")]))

        acc = context.get_user_input().strip().split()[-1]
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.get(f"{AF}/{acc}")
                r.raise_for_status()
                meta = r.json()[0]
                cif = await c.get(meta["cifUrl"])
                cif.raise_for_status()
        except Exception as e:
            return await up.failed(message=up.new_agent_message(parts=[Part(text=f"{acc}: {e}")]))

        p = ART / f"AF-{acc}-v{meta['latestVersion']}.cif"
        p.write_bytes(cif.content)
        info = {"uniprot": acc, "id": meta.get("uniprotId"), "version": meta["latestVersion"],
                "bytes": len(cif.content), "sha256": hashlib.sha256(cif.content).hexdigest()}
        # 数据本体走 url，消息里只留引用
        await up.add_artifact(parts=[
            Part(text=json.dumps(info)),
            Part(url=p.resolve().as_uri(), media_type="chemical/x-cif", filename=p.name),
        ], name="prediction", last_chunk=True)
        await up.complete()


CARD = AgentCard(
    name="struct-fetcher",
    description="UniProt acc -> latest AlphaFold DB structure",
    version="1.0.0",
    capabilities=AgentCapabilities(streaming=True, push_notifications=False),
    default_input_modes=["text/plain"],
    default_output_modes=["text/plain"],
    skills=[AgentSkill(id="fetch_af", name="Fetch AlphaFold model",
                       description="Download the AlphaFold DB prediction for an accession",
                       tags=["protein", "structure"], examples=["P00533"])],
    supported_interfaces=[AgentInterface(protocol_binding="JSONRPC", protocol_version="1.0",
                                         url="http://127.0.0.1:8001/a2a/jsonrpc")],
)

handler = DefaultRequestHandler(agent_executor=Fetcher(), task_store=InMemoryTaskStore(), agent_card=CARD)
app = FastAPI()
add_a2a_routes_to_fastapi(app,
    agent_card_routes=create_agent_card_routes(agent_card=CARD),
    jsonrpc_routes=create_jsonrpc_routes(request_handler=handler, rpc_url="/a2a/jsonrpc"))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8001, log_level="warning")
