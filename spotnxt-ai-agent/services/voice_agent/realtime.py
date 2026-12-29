"""services/voice_agent/realtime.py

Azure OpenAI Realtime Voice Agent — bridges a browser WebSocket to the
Azure OpenAI gpt-realtime-2 model for live voice conversations.

The agent is configured with SpotNXT-specific system instructions and has
access to tool functions (generate_draft, render_video, etc.) that it can
call during the conversation.

Architecture:
  Browser Mic → WebSocket → FastAPI → Azure Realtime WS → gpt-realtime-2
                                    ← Audio chunks ←
"""

import asyncio
import json
import base64
import logging
import os
from typing import Optional, Callable, Dict, Any

import websockets

logger = logging.getLogger(__name__)

# ── Azure Realtime Configuration ────────────────────────────────────────────

def _get_realtime_url() -> str:
    """Build the Azure OpenAI Realtime WebSocket URL."""
    endpoint = os.getenv("AZURE_REALTIME_ENDPOINT", "").rstrip("/")
    deployment = os.getenv("AZURE_REALTIME_DEPLOYMENT", "gpt-realtime-2")
    api_version = os.getenv("AZURE_API_VERSION", "2025-01-01-preview")

    if not endpoint:
        raise RuntimeError("AZURE_REALTIME_ENDPOINT is not set in .env")

    # Ensure wss:// protocol
    if endpoint.startswith("https://"):
        endpoint = endpoint.replace("https://", "wss://")
    elif not endpoint.startswith("wss://"):
        endpoint = f"wss://{endpoint}"

    return (
        f"{endpoint}/openai/realtime"
        f"?api-version={api_version}"
        f"&deployment={deployment}"
    )


def _get_api_key() -> str:
    """Get the Azure API key for authentication."""
    key = os.getenv("AZURE_REALTIME_API_KEY", "")
    if not key:
        raise RuntimeError("AZURE_REALTIME_API_KEY is not set in .env")
    return key


# ── System Instructions ─────────────────────────────────────────────────────

SYSTEM_INSTRUCTIONS = """You are SpotNXT Voice Assistant — a friendly, energetic AI marketing expert.

You help users create and manage advertising campaigns using the SpotNXT platform.
You speak in a confident, professional tone — like a senior marketing consultant.

Your capabilities:
1. Create AI video advertisements (15-second or 30-second cinematic ads)
2. Answer questions about campaign performance, ROAS, and optimization
3. Explain SpotNXT features and how to use them
4. Help users understand their ad analytics

When a user asks you to create an ad or campaign, use the create_video_ad tool.
Always confirm the details before creating.

Keep responses concise and actionable — you're a voice assistant, not a chatbot.
Speak naturally, use short sentences, and be enthusiastic about helping."""


# ── Tool Definitions (Function Calling) ──────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "name": "create_video_ad",
        "description": "Create a new AI-generated video advertisement. Call this when the user wants to create an ad, commercial, or video campaign.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Campaign title (e.g., 'SpotNXT South India Launch')"
                },
                "brief": {
                    "type": "string",
                    "description": "A detailed creative brief describing what the ad should contain"
                },
                "duration": {
                    "type": "string",
                    "enum": ["15-second", "30-second"],
                    "description": "Ad duration"
                },
                "language": {
                    "type": "string",
                    "description": "Target language for voiceover (e.g., 'english', 'tamil', 'hindi')"
                },
            },
            "required": ["title", "brief"],
        },
    },
    {
        "type": "function",
        "name": "check_campaign_status",
        "description": "Check the status of an existing video ad campaign by its workflow ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "workflow_id": {
                    "type": "string",
                    "description": "The workflow UUID of the campaign"
                },
            },
            "required": ["workflow_id"],
        },
    },
]


# ── Tool Execution ───────────────────────────────────────────────────────────

async def _execute_tool(tool_name: str, arguments: Dict[str, Any]) -> str:
    """Execute a tool function and return the result as a string."""
    try:
        if tool_name == "create_video_ad":
            from services.video_ads.orchestrator import generate_draft
            request_data = {
                "title": arguments.get("title", "Untitled Campaign"),
                "brief": arguments.get("brief", ""),
                "audience": {},
                "language": arguments.get("language", "english"),
            }
            # Include duration hint in the brief
            duration = arguments.get("duration", "15-second")
            if duration not in request_data["brief"].lower():
                request_data["brief"] = f"Create a {duration} ad. " + request_data["brief"]

            workflow_id = await generate_draft(request_data)
            return json.dumps({
                "success": True,
                "workflow_id": workflow_id,
                "message": f"Draft created successfully! Workflow ID: {workflow_id}. "
                           f"The user can review and approve it to start rendering.",
            })

        elif tool_name == "check_campaign_status":
            import uuid
            from sqlalchemy.future import select
            from db.session import AsyncSessionLocal
            from models.video_ad_job import VideoAdJob

            wf_id = uuid.UUID(arguments["workflow_id"])
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(VideoAdJob).where(VideoAdJob.id == wf_id)
                )
                job = result.scalars().first()
                if job is None:
                    return json.dumps({"success": False, "message": "Campaign not found."})
                return json.dumps({
                    "success": True,
                    "status": job.status,
                    "final_video_url": job.final_video_url,
                    "error_message": job.error_message,
                })

        else:
            return json.dumps({"error": f"Unknown tool: {tool_name}"})

    except Exception as exc:
        logger.error("Tool execution failed (%s): %s", tool_name, exc)
        return json.dumps({"error": str(exc)})


# ── Realtime Session Manager ────────────────────────────────────────────────

class RealtimeSession:
    """Manages a single voice conversation session between the browser and Azure."""

    def __init__(self):
        self.azure_ws: Optional[websockets.WebSocketClientProtocol] = None
        self.is_connected = False

    async def connect(self) -> None:
        """Establish WebSocket connection to Azure OpenAI Realtime API."""
        url = _get_realtime_url()
        api_key = _get_api_key()

        logger.info("[VoiceAgent] Connecting to Azure Realtime: %s", url.split("?")[0])

        self.azure_ws = await websockets.connect(
            url,
            additional_headers={
                "api-key": api_key,
            },
            max_size=2**24,  # 16MB — audio can be large
            ping_interval=20,
            ping_timeout=60,
        )
        self.is_connected = True
        logger.info("[VoiceAgent] Connected to Azure Realtime API.")

        # Configure the session
        await self._configure_session()

    async def _configure_session(self) -> None:
        """Send session configuration to Azure (system prompt, tools, voice, etc.)."""
        config = {
            "type": "session.update",
            "session": {
                "modalities": ["text", "audio"],
                "instructions": SYSTEM_INSTRUCTIONS,
                "voice": "alloy",  # Options: alloy, echo, shimmer
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "input_audio_transcription": {
                    "model": "whisper-1",
                },
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": 0.5,
                    "prefix_padding_ms": 300,
                    "silence_duration_ms": 500,
                },
                "tools": TOOLS,
                "tool_choice": "auto",
                "temperature": 0.8,
            },
        }
        await self.azure_ws.send(json.dumps(config))
        logger.info("[VoiceAgent] Session configured with tools and voice settings.")

    async def send_audio(self, audio_base64: str) -> None:
        """Send audio data (base64-encoded PCM16) to Azure."""
        if not self.is_connected or not self.azure_ws:
            return

        event = {
            "type": "input_audio_buffer.append",
            "audio": audio_base64,
        }
        await self.azure_ws.send(json.dumps(event))

    async def send_text(self, text: str) -> None:
        """Send a text message to the model (for typed input)."""
        if not self.is_connected or not self.azure_ws:
            return

        event = {
            "type": "conversation.item.create",
            "item": {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": text,
                    }
                ],
            },
        }
        await self.azure_ws.send(json.dumps(event))

        # Trigger a response
        await self.azure_ws.send(json.dumps({"type": "response.create"}))

    async def receive_events(self, on_event: Callable) -> None:
        """Listen for events from Azure and forward them to the callback.

        Events include:
          - response.audio.delta     → audio chunks to play in the browser
          - response.audio_transcript.delta → text transcription of the response
          - response.function_call_arguments.done → tool call to execute
          - input_audio_buffer.speech_started → user started speaking
          - input_audio_buffer.speech_stopped → user stopped speaking
          - error → error message
        """
        if not self.azure_ws:
            return

        try:
            async for message in self.azure_ws:
                event = json.loads(message)
                event_type = event.get("type", "")

                # Handle tool calls (function calling)
                if event_type == "response.function_call_arguments.done":
                    tool_name = event.get("name", "")
                    arguments = json.loads(event.get("arguments", "{}"))
                    call_id = event.get("call_id", "")

                    logger.info("[VoiceAgent] Tool call: %s(%s)", tool_name, arguments)

                    # Execute the tool
                    result = await _execute_tool(tool_name, arguments)

                    # Send the result back to the model
                    tool_response = {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": result,
                        },
                    }
                    await self.azure_ws.send(json.dumps(tool_response))

                    # Trigger the model to respond with the tool result
                    await self.azure_ws.send(json.dumps({"type": "response.create"}))
                    continue

                # Forward all other events to the browser
                await on_event(event)

        except websockets.exceptions.ConnectionClosed:
            logger.info("[VoiceAgent] Azure WebSocket connection closed.")
        except Exception as exc:
            logger.error("[VoiceAgent] Error in receive loop: %s", exc)
        finally:
            self.is_connected = False

    async def disconnect(self) -> None:
        """Close the Azure WebSocket connection."""
        if self.azure_ws:
            await self.azure_ws.close()
            self.is_connected = False
            logger.info("[VoiceAgent] Disconnected from Azure Realtime API.")
