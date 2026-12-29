"""api/routes/voice_agent.py

FastAPI WebSocket endpoint for the SpotNXT Voice Agent.

This route acts as a bridge between the browser's microphone/speaker
and the Azure OpenAI gpt-realtime-2 model.

Protocol (browser ↔ server):
  Browser sends:
    {"type": "audio", "data": "<base64 PCM16 audio>"}
    {"type": "text",  "text": "Create a 15-second ad for..."}

  Server sends:
    {"type": "audio",      "data": "<base64 PCM16 audio>"}
    {"type": "transcript", "text": "Sure! I'll create that ad for you..."}
    {"type": "status",     "message": "Connected to SpotNXT Voice Agent"}
    {"type": "user_transcript", "text": "Create an ad..."} 
"""

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from services.voice_agent.realtime import RealtimeSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/voice-agent", tags=["Voice Agent"])


@router.websocket("/ws")
async def voice_agent_ws(websocket: WebSocket):
    """WebSocket endpoint for live voice conversations with SpotNXT AI.

    The browser connects here, streams microphone audio, and receives
    AI-generated speech audio back in real-time.
    """
    await websocket.accept()
    logger.info("[VoiceAgent] Browser WebSocket connected.")

    session = RealtimeSession()

    try:
        # Connect to Azure Realtime API
        await session.connect()
        await websocket.send_json({
            "type": "status",
            "message": "Connected to SpotNXT Voice Agent. Start speaking!",
        })

        # ── Event forwarding: Azure → Browser ──────────────────────────
        async def forward_azure_events(event: dict):
            """Forward relevant Azure events to the browser."""
            event_type = event.get("type", "")

            # Audio response chunks → send to browser for playback
            if event_type == "response.audio.delta":
                audio_data = event.get("delta", "")
                if audio_data:
                    await websocket.send_json({
                        "type": "audio",
                        "data": audio_data,
                    })

            # AI response transcription → send as text
            elif event_type == "response.audio_transcript.delta":
                text = event.get("delta", "")
                if text:
                    await websocket.send_json({
                        "type": "transcript",
                        "text": text,
                    })

            # User's speech transcription (what the user said)
            elif event_type == "conversation.item.input_audio_transcription.completed":
                text = event.get("transcript", "")
                if text:
                    await websocket.send_json({
                        "type": "user_transcript",
                        "text": text,
                    })

            # Speech started/stopped indicators
            elif event_type == "input_audio_buffer.speech_started":
                await websocket.send_json({
                    "type": "status",
                    "message": "listening",
                })
            elif event_type == "input_audio_buffer.speech_stopped":
                await websocket.send_json({
                    "type": "status",
                    "message": "processing",
                })

            # Response complete
            elif event_type == "response.done":
                await websocket.send_json({
                    "type": "status",
                    "message": "ready",
                })

            # Errors
            elif event_type == "error":
                error_msg = event.get("error", {}).get("message", "Unknown error")
                logger.error("[VoiceAgent] Azure error: %s", error_msg)
                await websocket.send_json({
                    "type": "error",
                    "message": error_msg,
                })

        # Start listening for Azure events in the background
        azure_task = asyncio.create_task(
            session.receive_events(forward_azure_events)
        )

        # ── Browser → Azure: forward audio/text ────────────────────────
        try:
            while True:
                raw = await websocket.receive_text()
                msg = json.loads(raw)
                msg_type = msg.get("type", "")

                if msg_type == "audio":
                    # Forward audio chunk to Azure
                    await session.send_audio(msg.get("data", ""))

                elif msg_type == "text":
                    # Forward text message to Azure
                    await session.send_text(msg.get("text", ""))

                elif msg_type == "ping":
                    # Keep-alive
                    await websocket.send_json({"type": "pong"})

        except WebSocketDisconnect:
            logger.info("[VoiceAgent] Browser disconnected.")
        except Exception as exc:
            logger.error("[VoiceAgent] Browser receive error: %s", exc)

        # Cancel the Azure listener
        azure_task.cancel()
        try:
            await azure_task
        except asyncio.CancelledError:
            pass

    except Exception as exc:
        logger.error("[VoiceAgent] Session error: %s", exc)
        try:
            await websocket.send_json({
                "type": "error",
                "message": f"Failed to connect to voice agent: {str(exc)}",
            })
        except Exception:
            pass

    finally:
        await session.disconnect()
        logger.info("[VoiceAgent] Session ended.")
