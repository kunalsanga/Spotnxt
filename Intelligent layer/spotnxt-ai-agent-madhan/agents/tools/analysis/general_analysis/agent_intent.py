from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request
from services.intent_analysis import analyze_intent

class AgentIntentMiddleware(BaseHTTPMiddleware):

    async def dispatch(self, request: Request, call_next):

        # Only apply to agent routes
        if request.url.path.startswith("/api/agent"):
            try:
                body = await request.json()
                user_input = body.get("input") or body.get("message")

                if user_input:
                    intent = analyze_intent(user_input)

                    # Attach intent to request lifecycle
                    request.state.intent = intent
            except Exception:
                pass

        response = await call_next(request)
        return response
