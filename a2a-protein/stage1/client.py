"""Chain struct-fetcher -> struct-analyst over A2A."""
import asyncio, sys, uuid

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.types import Message, Part, Role, SendMessageRequest, TaskState

A, B = "http://127.0.0.1:8001", "http://127.0.0.1:8002"


async def ask(url: str, text: str):
    async with httpx.AsyncClient() as h:
        card = await A2ACardResolver(h, url).get_agent_card()
    client = await create_client(card, client_config=ClientConfig(streaming=True))
    msg = Message(role=Role.ROLE_USER, message_id=str(uuid.uuid4()),
                  parts=[Part(text=text)], context_id=str(uuid.uuid4()))
    arts, state = [], "?"
    async for ev in client.send_message(SendMessageRequest(message=msg)):
        if ev.HasField("status_update"):
            state = TaskState.Name(ev.status_update.status.state)
            print("  ", state)
        elif ev.HasField("artifact_update"):
            arts.append(ev.artifact_update.artifact)
    await client.close()
    return arts, state


async def main():
    acc = sys.argv[1] if len(sys.argv) > 1 else "P00533"
    arts, state = await ask(A, acc)
    ref = next((p.url for a in arts for p in a.parts if p.WhichOneof("content") == "url"), None)
    if not ref:
        sys.exit(f"fetcher ended in {state}")
    print("  ->", ref)
    for a in (await ask(B, ref))[0]:
        for p in a.parts:
            print(getattr(p, p.WhichOneof("content")))


if __name__ == "__main__":
    asyncio.run(main())
