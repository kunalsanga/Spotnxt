import json
import logging
from typing import Dict, Any
import httpx
from httpx import AsyncClient, HTTPStatusError, RequestError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type, RetryCallState
import io

from .meta_api import BASE_URL, API_VERSION, parse_meta_error, log_retry_attempt

log = logging.getLogger("whatsapp_api_client")

class WhatsAppService:
    async def log_request(self, request: httpx.Request):
        log.info(f"--- [WHATSAPP API REQUEST] ---")
        log.info(f"Method: {request.method} URL: {request.url}")

    async def log_response(self, response: httpx.Response):
        await response.aread()
        log.info(f"--- [WHATSAPP API RESPONSE] ---")
        log.info(f"Status: {response.status_code} URL: {response.url}")

    def __init__(self, timeout: float = 30.0):
        self.client = AsyncClient(
            base_url=f"{BASE_URL}/{API_VERSION}",
            timeout=timeout,
            event_hooks={'request': [self.log_request], 'response': [self.log_response]}
        )
        self._robust_request = retry(
            wait=wait_exponential(multiplier=1, min=1, max=10),
            stop=stop_after_attempt(5),
            retry=retry_if_exception_type((HTTPStatusError, RequestError)),
            retry_error_callback=self._retry_failed_callback,
            before_sleep=log_retry_attempt
        )(self._make_request)

    def _retry_failed_callback(self, retry_state: RetryCallState):
        exc = retry_state.outcome.exception()
        log.error(f"WhatsApp API request failed after {retry_state.attempt_number} attempts.")
        if isinstance(exc, HTTPStatusError):
            raise parse_meta_error(exc.response)
        raise Exception(f"Failed to complete WhatsApp API request after multiple retries: {exc}")

    async def _make_request(self, method: str, endpoint: str, access_token: str, **kwargs) -> Dict[str, Any]:
        if method == "GET":
            params = kwargs.pop('params', {})
            params['access_token'] = access_token
            kwargs['params'] = params
        else: # POST
            data = dict(kwargs.pop('data', {}))
            data['access_token'] = access_token
            for key, val in data.items():
                if isinstance(val, (list, dict)):
                    data[key] = json.dumps(val)
            kwargs['data'] = data

        response = await self.client.request(method, endpoint, **kwargs)
        if response.status_code >= 400 and response.status_code not in (429, 500, 503, 504):
            raise parse_meta_error(response)
            
        response.raise_for_status() 
        return response.json()

    # --- WhatsApp Flows API ---

    async def create_flow(self, waba_id: str, access_token: str, name: str, categories: list = ["LEAD_GENERATION"]) -> str:
        """Create a WhatsApp Flow container and return its ID."""
        endpoint = f"{waba_id}/flows"
        data = {
            "name": name,
            "categories": categories
        }
        res = await self._robust_request("POST", endpoint, access_token, data=data)
        return res.get("id")

    async def upload_flow_assets(self, flow_id: str, access_token: str, flow_json: str) -> Dict[str, Any]:
        """Upload the flow.json asset to a Flow using multipart/form-data."""
        endpoint = f"{flow_id}/assets"
        
        # Meta requires multipart upload for the asset
        files = {
            "file": ("flow.json", io.BytesIO(flow_json.encode('utf-8')), "application/json")
        }
        data = {
            "access_token": access_token,
            "name": "flow.json",
            "asset_type": "FLOW_JSON"
        }
        
        response = await self.client.post(
            f"{BASE_URL}/{API_VERSION}/{endpoint}",
            data=data,
            files=files
        )
        if response.status_code >= 400:
            raise parse_meta_error(response)
            
        return response.json()

    async def publish_flow(self, flow_id: str, access_token: str) -> Dict[str, Any]:
        """Publish the WhatsApp Flow so it can be used in Ad Creatives."""
        endpoint = f"{flow_id}/publish"
        return await self._robust_request("POST", endpoint, access_token)
