import asyncio, os
from google import genai
from google.genai import types

MODELS = ["gemini-3.8-live", "gemini-live-2.5-flash-native-audio", "gemini-3.5-live-translate-preview"]
LOCATIONS = ["global", "us-central1"]

async def try_one(model, location):
    c = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location=location)
    cfg = types.LiveConnectConfig(response_modalities=["AUDIO"])
    try:
        async with c.aio.live.connect(model=model, config=cfg) as s:
            await s.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text="Say hi in Hindi, one line.")]),
                turn_complete=True)
            out = ""
            async for msg in s.receive():
                if msg.text:
                    out += msg.text
                if msg.server_content and msg.server_content.turn_complete:
                    break
        print(f"OK   {model} @ {location}: {out.strip()}")
    except Exception as e:
        print(f"FAIL {model} @ {location}: {str(e)[:120]}")

async def main():
    for m in MODELS:
        for loc in LOCATIONS:
            await try_one(m, loc)

asyncio.run(main())
