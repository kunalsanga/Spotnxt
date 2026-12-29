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
            "utm_content", "utm_term", "ref", "partner",
        ]
        utm_data = {key: params.get(key) for key in tracking_keys if params.get(key)}

        if not utm_data:
            # No UTM data — pass through without modification
            await self.app(scope, receive, send)
            return

        # Merge with existing UTM cookie data if present (to avoid overwriting partner code)
        existing_cookie = request.cookies.get("utm_data")
        if existing_cookie:
            try:
                existing_data = json.loads(existing_cookie)
                if isinstance(existing_data, dict):
                    merged = existing_data.copy()
                    merged.update(utm_data)
                    utm_data = merged
            except Exception:
                pass

        # We need to intercept the response to set a cookie
        from config import settings
        domain_attr = ""
        if settings.ENV != "local":
            domain_attr = "; Domain=spotnxt.com"

        cookie_value = json.dumps(utm_data)
        cookie_header = (
            f"utm_data={cookie_value}; "
            f"Max-Age={7 * 24 * 60 * 60}; "
            f"Path=/; HttpOnly; Secure; SameSite=Lax{domain_attr}"
        )

        async def send_with_cookie(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"set-cookie", cookie_header.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_cookie)