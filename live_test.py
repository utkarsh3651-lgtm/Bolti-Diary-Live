import asyncio, os
from google import genai
from google.genai import types

async def main():
    c = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location="global")
    cfg = types.LiveConnectConfig(response_modalities=["TEXT"])
    async with c.aio.live.connect(model="gemini-3.8-live", config=cfg) as s:
        await s.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text="Say hi in Hindi, one line.")]),
            turn_complete=True,
        )
        async for msg in s.receive():
            if msg.text:
                print(msg.text, end="", flush=True)
            if msg.server_content and msg.server_content.turn_complete:
                break
    print()

asyncio.run(main())
