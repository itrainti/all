"""serve(name, desc, fn, port) — 把任意函数挂成 A2A 节点。样板只写这一次。"""
import asyncio, json, pathlib

import uvicorn
from fastapi import FastAPI
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Part, Task, TaskState, TaskStatus

OUT = pathlib.Path(__file__).parent / "artifacts"
OUT.mkdir(exist_ok=True)


class _Exec(AgentExecutor):
    def __init__(self, fn):
        self.fn = fn

    async def cancel(self, context, event_queue):
        pass

    async def execute(self, context: RequestContext, queue: EventQueue):
        up = TaskUpdater(queue, context.task_id or "", context.context_id or "")
        await queue.enqueue_event(Task(  # 必须先入队 Task
            id=context.task_id or "", context_id=context.context_id or "",
            status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
            history=[context.message] if context.message else [],
        ))
        await up.start_work(message=up.new_agent_message(parts=[Part(text="working")]))
        try:
            text = context.get_user_input()
            if asyncio.iscoroutinefunction(self.fn):
                out = await self.fn(text)
            else:
                out = await asyncio.to_thread(self.fn, text)  # 同步函数不阻塞事件循环
            data, blob = out if isinstance(out, tuple) else (out, None)
        except Exception as e:
            return await up.failed(message=up.new_agent_message(parts=[Part(text=f"{type(e).__name__}: {e}")]))

        parts = [Part(text=json.dumps(data, ensure_ascii=False))]
        if blob:
            f = OUT / f"{context.task_id}.bin"
            f.write_bytes(blob)
            parts.append(Part(url=f.resolve().as_uri(), filename=f.name))
        await up.add_artifact(parts=parts, name="result", last_chunk=True)
        await up.complete()


def serve(name, desc, fn, port, public_url=None):
    # public_url: 跑在 Colab/远程时填隧道地址，否则 card 里的地址对方连不上
    base = (public_url or f"http://127.0.0.1:{port}").rstrip("/")
    card = AgentCard(
        name=name, description=desc, version="1.0.0",
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["text/plain"], default_output_modes=["text/plain"],
        skills=[AgentSkill(id=name.replace("-", "_"), name=name, description=desc, tags=["bio"])],
        supported_interfaces=[AgentInterface(protocol_binding="JSONRPC", protocol_version="1.0",
                                             url=f"{base}/a2a/jsonrpc")],
    )
    handler = DefaultRequestHandler(agent_executor=_Exec(fn), task_store=InMemoryTaskStore(), agent_card=card)
    app = FastAPI()
    add_a2a_routes_to_fastapi(app,
        agent_card_routes=create_agent_card_routes(agent_card=card),
        jsonrpc_routes=create_jsonrpc_routes(request_handler=handler, rpc_url="/a2a/jsonrpc"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
