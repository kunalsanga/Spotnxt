# dashboard_server.py
"""
SpotNXT Intelligence Layer Developer Console - Server Bridge (v1.5)

Acts as a developer bridge & proxy server between dashboard.html and the main SpotNXT backend API.
Features:
- Configurable target backend URL via .env (BACKEND_URL) or runtime UI configuration.
- Standardized API response format { success, latency_ms, backend, timestamp, data, error, status }.
- Periodic & on-demand backend health check monitor (/api/health & /api/config).
- Transparent proxying of Task Creation, Status, Result, Document Upload, and SSE Event Streams.
- Request logging buffer powering the API Inspector and timeline views.
- Direct invocation of SignalAggregator.aggregate(state) for zero-latency local signal debugging.
- COMPREHENSIVE DEBUGGING INSTRUMENTATION FOR ALL ENDPOINTS

Usage:
    python dashboard_server.py
"""

import os
import sys
import time
import socket
import logging
import asyncio
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List

import uvicorn
import httpx
from fastapi import FastAPI, HTTPException, Request, Response, BackgroundTasks, status
from fastapi.responses import HTMLResponse, FileResponse, StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Load environment variables
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Import the live Python SignalAggregator
from agents.tools.analysis.signals.signal_aggregator import SignalAggregator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("developer_console_server")

BASE_DIR = Path(__file__).parent
DASHBOARD_HTML_PATH = BASE_DIR / "dashboard.html"

# Default target backend URL
DEFAULT_BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8081").rstrip("/")

class ConsoleState:
    def __init__(self):
        self.backend_url = DEFAULT_BACKEND_URL
        self.request_logs: List[Dict[str, Any]] = []
        self.max_log_history = 100

console_state = ConsoleState()

app = FastAPI(
    title="SpotNXT Intelligence Layer Developer Console Bridge",
    description="Bridge & Proxy Server for SpotNXT Intelligence Layer Engineering Console",
    version="1.5.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def build_response(
    success: bool,
    data: Any = None,
    error: Optional[str] = None,
    status_code: int = 200,
    latency_ms: float = 0.0,
) -> JSONResponse:
    """Helper to return standardized JSON responses."""
    payload = {
        "success": success,
        "latency_ms": round(latency_ms, 2),
        "backend": console_state.backend_url,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": data,
        "error": error,
        "status": status_code,
    }
    return JSONResponse(content=payload, status_code=status_code)


def log_request(
    method: str,
    endpoint: str,
    target_url: str,
    status_code: int,
    latency_ms: float,
    success: bool,
    error: Optional[str] = None,
):
    """Logs proxied requests into memory ring buffer."""
    log_entry = {
        "id": len(console_state.request_logs) + 1,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "method": method,
        "endpoint": endpoint,
        "target_url": target_url,
        "status_code": status_code,
        "latency_ms": round(latency_ms, 2),
        "success": success,
        "error": error,
    }
    console_state.request_logs.insert(0, log_entry)
    if len(console_state.request_logs) > console_state.max_log_history:
        console_state.request_logs.pop()


# =============================================================================
# 🟢 CONFIG & HEALTH CHECK API
# =============================================================================

class TargetConfigPayload(BaseModel):
    backend_url: str

@app.get("/api/config")
def get_config():
    """Returns current console configuration and backend target."""
    return build_response(
        success=True,
        data={
            "backend_url": console_state.backend_url,
            "version": "1.5.0",
            "environment": os.getenv("ENV", "local"),
            "max_logs": console_state.max_log_history,
        }
    )

@app.post("/api/config")
def update_config(payload: TargetConfigPayload):
    """Updates target backend URL dynamically at runtime."""
    new_url = payload.backend_url.strip().rstrip("/")
    if not new_url.startswith("http://") and not new_url.startswith("https://"):
        return build_response(success=False, error="URL must start with http:// or https://", status_code=400)
    
    logger.info(f"Target backend URL updated from '{console_state.backend_url}' to '{new_url}'")
    console_state.backend_url = new_url
    return build_response(success=True, data={"backend_url": console_state.backend_url})

@app.get("/api/health")
async def health_check():
    """Checks availability and latency of target backend."""
    start_time = time.perf_counter()
    backend_status = "offline"
    backend_message = ""
    backend_data = None
    
    if ":8000" in console_state.backend_url:
        logger.info("Auto-correcting target backend URL from port 8000 to port 8081")
        console_state.backend_url = "http://localhost:8081"

    target_health_url = f"{console_state.backend_url}/health"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(target_health_url)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            
            if resp.status_code == 200:
                backend_status = "connected"
                backend_data = resp.json()
                backend_message = "Backend is responsive and healthy"
            else:
                backend_status = "degraded"
                backend_message = f"Backend returned HTTP {resp.status_code}"
                
            log_request("GET", "/health", target_health_url, resp.status_code, elapsed_ms, resp.status_code == 200)
            return build_response(
                success=resp.status_code == 200,
                data={
                    "backend_status": backend_status,
                    "target_url": console_state.backend_url,
                    "health_data": backend_data,
                    "message": backend_message
                },
                latency_ms=elapsed_ms,
                status_code=resp.status_code if resp.status_code in (200, 500) else 200
            )
    except Exception as e:
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        logger.warning(f"Health check failed for {target_health_url}: {e}")
        log_request("GET", "/health", target_health_url, 503, elapsed_ms, False, str(e))
        return build_response(
            success=False,
            error=f"Cannot connect to backend at {console_state.backend_url}: {str(e)}",
            data={"backend_status": "offline", "target_url": console_state.backend_url},
            latency_ms=elapsed_ms,
            status_code=503
        )


@app.get("/api/logs")
def get_logs():
    """Returns proxied request logs for Postman inspector & timeline."""
    return build_response(success=True, data=console_state.request_logs)


# =============================================================================
# ⚡ LIVE SIGNAL AGGREGATOR (LOCAL EXECUTOR)
# =============================================================================

@app.post("/api/aggregate")
def aggregate_signals(state: Dict[str, Any]):
    """
    Executes live Python SignalAggregator directly on AgentState JSON.
    Useful for instant local signal debugging without hitting external API.
    """
    start_time = time.perf_counter()
    try:
        aggregated = SignalAggregator.aggregate(state)
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        return build_response(
            success=True,
            data={
                "active_count": aggregated.get_active_signal_count(),
                "signals": aggregated.model_dump(),
                "correlations": aggregated.correlations,
                "llm_context": aggregated.to_llm_context(),
            },
            latency_ms=elapsed_ms
        )
    except Exception as e:
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        logger.error(f"SignalAggregator error: {e}", exc_info=True)
        return build_response(success=False, error=str(e), latency_ms=elapsed_ms, status_code=400)


# =============================================================================
# 🔄 PROXY CONTROLLERS FOR SPOTNXT BACKEND
# =============================================================================

def extract_forward_headers(request: Request) -> Dict[str, str]:
    """Passes authorization, content-type, and accept headers transparently, generating a dev token fallback if missing."""
    headers = {}
    for key, value in request.headers.items():
        key_lower = key.lower()
        if key_lower in ("authorization", "content-type", "accept", "cookie"):
            headers[key] = value
            
    if not any(k.lower() == "authorization" for k in headers):
        try:
            from jose import jwt
            from config import settings
            token = jwt.encode({"user_id": 1}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
            headers["Authorization"] = f"Bearer {token}"
        except Exception:
            pass

    return headers


@app.post("/api/proxy/task/async")
async def proxy_trigger_agent(request: Request):
    """Proxies task execution creation to POST {BACKEND_URL}/api/agent/task/async."""
    import traceback
    import json

    start_time = time.perf_counter()
    if ":8000" in console_state.backend_url:
        console_state.backend_url = "http://localhost:8081"
    target_url = f"{console_state.backend_url}/api/agent/task/async"

    # =========================================================================
    # DEBUG: Incoming request body
    # =========================================================================
    body = await request.body()
    logger.info("=" * 70)
    logger.info("[PROXY DEBUG] Incoming Request")
    logger.info(f"[PROXY DEBUG] Method: POST")
    logger.info(f"[PROXY DEBUG] Endpoint: /api/proxy/task/async")
    logger.info(f"[PROXY DEBUG] Body (raw): {body}")
    try:
        logger.info(f"[PROXY DEBUG] Body (parsed JSON): {json.dumps(json.loads(body), indent=2)}")
    except Exception:
        logger.info(f"[PROXY DEBUG] Body (not valid JSON): {body.decode('utf-8', errors='replace')}")

    # =========================================================================
    # DEBUG: Headers (Authorization masked except first 15 chars)
    # =========================================================================
    headers = extract_forward_headers(request)
    logger.info("[PROXY DEBUG] Headers:")
    for key, value in headers.items():
        if key.lower() == "authorization":
            masked_value = value[:15] + "..." if len(value) > 15 else value
            logger.info(f"[PROXY DEBUG]   {key}: {masked_value}")
        else:
            logger.info(f"[PROXY DEBUG]   {key}: {value}")

    # =========================================================================
    # DEBUG: Cookies
    # =========================================================================
    cookies = request.cookies
    logger.info(f"[PROXY DEBUG] Cookies: {dict(cookies) if cookies else 'None'}")

    # =========================================================================
    # DEBUG: Target URL
    # =========================================================================
    logger.info(f"[PROXY DEBUG] Target URL: {target_url}")

    try:
        json_payload = json.loads(body) if body else None
        async with httpx.AsyncClient(timeout=120.0) as client:
            if json_payload is not None:
                resp = await client.post(target_url, json=json_payload, headers=headers)
            else:
                resp = await client.post(target_url, content=body, headers=headers)
            elapsed_ms = (time.perf_counter() - start_time)

            # =========================================================================
            # DEBUG: Response status
            # =========================================================================
            logger.info(f"[PROXY DEBUG] Response status: {resp.status_code}")

            # =========================================================================
            # DEBUG: Response body
            # =========================================================================
            try:
                resp_json = resp.json()
                logger.info(f"[PROXY DEBUG] Response body (JSON): {json.dumps(resp_json, indent=2)}")
            except Exception:
                resp_text = resp.text
                logger.info(f"[PROXY DEBUG] Response body (text): {resp_text}")
                resp_json = {"raw": resp_text}

            success = resp.status_code < 400
            log_request("POST", "/api/agent/task/async", target_url, resp.status_code, elapsed_ms, success)
            return build_response(
                success=success,
                data=resp_json if success else None,
                error=resp_json.get("detail") if not success and isinstance(resp_json, dict) else (resp.text if not success else None),
                status_code=resp.status_code,
                latency_ms=elapsed_ms
            )
    except Exception as e:
        elapsed_ms = (time.perf_counter() - start_time)
        logger.error(f"[PROXY DEBUG] Exception occurred!")
        logger.error(f"[PROXY DEBUG] Exception type: {type(e).__name__}")
        logger.error(f"[PROXY DEBUG] Exception message: {e}")
        logger.error(f"[PROXY DEBUG] Full traceback:")
        logger.error(traceback.format_exc())
        log_request("POST", "/api/agent/task/async", target_url, 502, elapsed_ms, False, str(e))
        return build_response(success=False, error=f"Proxy error: {str(e)}", status_code=502, latency_ms=elapsed_ms)


@app.get("/api/proxy/task/{task_id}/status")
async def proxy_task_status(task_id: str, request: Request):
    """Proxies task status snapshot to GET {BACKEND_URL}/api/agent/task/{task_id}/status."""
    start_time = time.perf_counter()
    target_url = f"{console_state.backend_url}/api/agent/task/{task_id}/status"
    headers = extract_forward_headers(request)

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(target_url, headers=headers)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            try:
                resp_json = resp.json()
            except Exception:
                resp_json = {"raw": resp.text}

            success = resp.status_code < 400
            log_request("GET", f"/api/agent/task/{task_id}/status", target_url, resp.status_code, elapsed_ms, success)
            return build_response(
                success=success,
                data=resp_json if success else None,
                error=resp.text if not success else None,
                status_code=resp.status_code,
                latency_ms=elapsed_ms
            )
    except Exception as e:
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        return build_response(success=False, error=str(e), status_code=502, latency_ms=elapsed_ms)


@app.get("/api/proxy/task/{task_id}/result")
async def proxy_task_result(task_id: str, request: Request):
    """Proxies task result retrieval to GET {BACKEND_URL}/api/agent/task/{task_id}/result."""
    start_time = time.perf_counter()
    target_url = f"{console_state.backend_url}/api/agent/task/{task_id}/result"
    headers = extract_forward_headers(request)

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(target_url, headers=headers)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            try:
                resp_json = resp.json()
            except Exception:
                resp_json = {"raw": resp.text}

            success = resp.status_code < 400
            log_request("GET", f"/api/agent/task/{task_id}/result", target_url, resp.status_code, elapsed_ms, success)
            return build_response(
                success=success,
                data=resp_json if success else None,
                error=resp.text if not success else None,
                status_code=resp.status_code,
                latency_ms=elapsed_ms
            )
    except Exception as e:
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        return build_response(success=False, error=str(e), status_code=502, latency_ms=elapsed_ms)


@app.get("/api/proxy/stream/{task_id}")
async def proxy_stream_task_status(task_id: str, request: Request):
    """
    Proxies high-performance Server-Sent Events (SSE) stream from backend
    GET {BACKEND_URL}/api/agent/stream/{task_id} back to frontend.
    """
    target_url = f"{console_state.backend_url}/api/agent/stream/{task_id}"
    headers = extract_forward_headers(request)
    headers["Accept"] = "text/event-stream"

    logger.info(f"Connecting SSE stream proxy to {target_url}")

    async def sse_event_stream_generator():
        client = httpx.AsyncClient(timeout=None)
        try:
            async with client.stream("GET", target_url, headers=headers) as response:
                if response.status_code >= 400:
                    error_payload = f"event: error\ndata: {{\"error\": \"Backend returned HTTP {response.status_code}\"}}\n\n"
                    yield error_payload.encode("utf-8")
                    return

                async for line in response.aiter_lines():
                    if line:
                        yield f"{line}\n".encode("utf-8")
                    else:
                        yield b"\n"
        except Exception as e:
            logger.error(f"SSE proxy stream error: {e}")
            err_msg = f"event: error\ndata: {{\"error\": \"SSE Stream disconnect: {str(e)}\"}}\n\n"
            yield err_msg.encode("utf-8")
        finally:
            await client.aclose()

    return StreamingResponse(
        sse_event_stream_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


# =============================================================================
# 🖥️ SERVE FRONTEND INTERFACE
# =============================================================================

@app.get("/", response_class=HTMLResponse)
def serve_dashboard():
    if DASHBOARD_HTML_PATH.exists():
        return FileResponse(DASHBOARD_HTML_PATH)
    return HTMLResponse("<h1>Dashboard HTML not found</h1>", status_code=404)


if __name__ == "__main__":
    def find_free_port(preferred_ports=[8050, 8000, 8080, 8888]):
        for port in preferred_ports:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return 8050

    target_port = find_free_port()

    print("=" * 70)
    print("SpotNXT Intelligence Layer Developer Console - Bridge Server")
    print(f"Target Backend URL : {console_state.backend_url}")
    print(f"Console Web Interface: http://127.0.0.1:{target_port}")
    print("=" * 70)

    uvicorn.run(app, host="127.0.0.1", port=target_port, log_level="info")
