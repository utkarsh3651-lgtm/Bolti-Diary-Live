import asyncio, os
from google import genai
from google.genai import types

async def main():
    c = genai.Client(vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location="us-central1")
    cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    audio_bytes, transcript = 0, ""
    async with c.aio.live.connect(model="gemini-3.8-live", config=cfg) as s:
        await s.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text="Say hi in Hindi, one line.")]),
            turn_complete=True)
        async for msg in s.receive():
            if msg.data:
                audio_bytes += len(msg.data)
            sc = msg.server_content
            if sc and sc.output_transcription and sc.output_transcription.text:
                transcript += sc.output_transcription.text
            if sc and sc.turn_complete:
                break
    print(f"audio bytes received: {audio_bytes}")
    print(f"transcript: {transcript.strip()}")

asyncio.run(main())
