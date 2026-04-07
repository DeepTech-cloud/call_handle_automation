import os
import json
import base64
import asyncio
import httpx
import websockets
from fastapi import FastAPI, WebSocket, Request
from fastapi.responses import Response
from dotenv import load_dotenv

load_dotenv()

app = FastAPI()

DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY")

# -----------------------------
# 🟢 1. Twilio Entry Endpoint
# -----------------------------
@app.post("/twilio-entry")
async def twilio_entry(request: Request):
    prompt = request.query_params.get("prompt", "You are a helpful assistant.")

    twiml = f"""
    <Response>
        <Connect>
            <Stream url="wss://your-domain.com/audio-stream?prompt={prompt}" />
        </Connect>
    </Response>
    """

    return Response(content=twiml, media_type="text/xml")


# -----------------------------
# 🔵 2. WebSocket Audio Stream
# -----------------------------
@app.websocket("/audio-stream")
async def audio_stream(ws: WebSocket):
    await ws.accept()
    print("🔗 Twilio connected")

    query = ws.url.query
    prompt = "You are a helpful assistant."
    if "prompt=" in query:
        prompt = query.split("prompt=")[-1]

    conversation = [
        {"role": "system", "content": prompt}
    ]

    # 🎧 Connect to Deepgram
    dg_ws = await websockets.connect(
        "wss://api.deepgram.com/v1/listen",
        extra_headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"}
    )

    async def receive_from_twilio():
        async for message in ws.iter_text():
            data = json.loads(message)

            if data["event"] == "media":
                audio_bytes = base64.b64decode(data["media"]["payload"])
                await dg_ws.send(audio_bytes)

    async def process_deepgram():
        async for msg in dg_ws:
            data = json.loads(msg)
            transcript = data.get("channel", {}).get("alternatives", [{}])[0].get("transcript")

            if not transcript:
                continue

            print("🗣️ User:", transcript)
            conversation.append({"role": "user", "content": transcript})

            # 🧠 OpenAI
            async with httpx.AsyncClient() as client:
                ai_res = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {OPENAI_API_KEY}"
                    },
                    json={
                        "model": "gpt-4o-mini",
                        "messages": conversation
                    }
                )

            reply = ai_res.json()["choices"][0]["message"]["content"]
            print("🤖 AI:", reply)

            conversation.append({"role": "assistant", "content": reply})

            # 🔊 ElevenLabs
            async with httpx.AsyncClient() as client:
                tts_res = await client.post(
                    "https://api.elevenlabs.io/v1/text-to-speech/YOUR_VOICE_ID",
                    headers={
                        "xi-api-key": ELEVENLABS_API_KEY
                    },
                    json={"text": reply}
                )

            audio_base64 = base64.b64encode(tts_res.content).decode()

            # 📤 Send back to Twilio
            await ws.send_text(json.dumps({
                "event": "media",
                "media": {
                    "payload": audio_base64
                }
            }))

    await asyncio.gather(
        receive_from_twilio(),
        process_deepgram()
    )