import json
from fastapi import Request
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.responses import Response


class UTMTrackerMiddleware:
    """
    Pure-ASGI middleware — does NOT extend BaseHTTPMiddleware.

    Starlette's BaseHTTPMiddleware reads and re-wraps the request body,
    which breaks `UploadFile` / `Form()` parsing for multipart/form-data.
    This implementation avoids that bug entirely.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)

        # Extract UTM tracking params from query string
        params = request.query_params
        tracking_keys = [
            "utm_source", "utm_medium", "utm_campaign",
            "utm_content", "utm_term", "ref",
        ]
        utm_data = {key: params.get(key) for key in tracking_keys if params.get(key)}

        if not utm_data:
            # No UTM data — pass through without modification
            await self.app(scope, receive, send)
            return

        # We need to intercept the response to set a cookie
        cookie_value = json.dumps(utm_data)
        cookie_header = (
            f"utm_data={cookie_value}; "
            f"Max-Age={7 * 24 * 60 * 60}; "
            f"Path=/; HttpOnly; Secure; SameSite=Lax"
        )

        async def send_with_cookie(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"set-cookie", cookie_header.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_cookie)