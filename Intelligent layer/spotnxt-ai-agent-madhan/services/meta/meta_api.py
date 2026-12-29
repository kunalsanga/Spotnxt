import asyncio
import json
from typing import Dict, Any, List, Optional
import logging
import httpx
from httpx import AsyncClient, HTTPStatusError, RequestError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type, RetryCallState

from .demo_data import get_demo_response

# --- CONFIGURATION & CONSTANTS ---
BASE_URL = "https://graph.facebook.com"
API_VERSION = "v22.0"
log = logging.getLogger("meta_api_client")


# --- CUSTOM EXCEPTIONS ---
class MetaAPIError(Exception):
    def __init__(self, status_code: int, meta_code: Optional[int], message: str):
        self.status_code = status_code
        self.meta_code = meta_code
        self.message = message
        super().__init__(f"Meta API Error ({status_code}, Code {meta_code}): {message}")

def parse_meta_error(response: httpx.Response) -> MetaAPIError:
    status_code = response.status_code
    meta_code = None
    message = response.text
    try:
        error_data = response.json().get('error', {})
        meta_code = error_data.get('code')
        message = error_data.get('message', message)
        # Include sub-details for debugging
        sub_code = error_data.get('error_subcode')
        user_msg = error_data.get('error_user_msg', '')
        user_title = error_data.get('error_user_title', '')
        log.error(f"[META ERROR] code={meta_code} sub={sub_code} msg={message} user_msg={user_msg} title={user_title}")
        log.error(f"[META ERROR] Full response: {response.text[:1000]}")
    except json.JSONDecodeError:
        pass
    return MetaAPIError(status_code, meta_code, message)

# --- RETRY LOGIC HOOKS ---
def is_retryable_http_status(exception: BaseException) -> bool:
    if isinstance(exception, HTTPStatusError):
        return exception.response.status_code in (429, 500, 503, 504)
    return isinstance(exception, RequestError)

def log_retry_attempt(retry_state: RetryCallState):
    if retry_state.outcome.failed:
        exc = retry_state.outcome.exception()
        log.warning(
            f"RETRY ATTEMPT {retry_state.attempt_number}: "
            f"Call failed with {type(exc).__name__}. "
            f"Retrying in {retry_state.next_action.sleep:.2f} seconds."
        )

# --- META API SERVICE CLASS ---
class MetaAdsService:
    
    async def log_request(self, request: httpx.Request):
        log.info(f"--- [META API REQUEST] ---")
        log.info(f"Method: {request.method} URL: {request.url}")

    async def log_response(self, response: httpx.Response):
        await response.aread()
        log.info(f"--- [META API RESPONSE] ---")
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
        log.error(f"Meta API request failed after {retry_state.attempt_number} attempts.")
        if isinstance(exc, HTTPStatusError):
            raise parse_meta_error(exc.response)
        raise Exception(f"Failed to complete Meta API request after multiple retries: {exc}")

    async def _make_request(self, method: str, endpoint: str, access_token: str, **kwargs) -> Dict[str, Any]:
        if access_token == "DEMO_MODE_TOKEN":
            log.info(f"[DEMO MODE] Intercepting {method} {endpoint}")
            await asyncio.sleep(0.5) # Simulate network delay
            return get_demo_response(method, endpoint, **kwargs)

        if method == "GET":
            params = kwargs.pop('params', {})
            params['access_token'] = access_token
            kwargs['params'] = params
        else: # POST
            data = dict(kwargs.pop('data', {}))   # copy to avoid mutating caller's dict
            data['access_token'] = access_token
            # Meta API requires list/dict values to be JSON-serialized strings
            for key, val in data.items():
                if isinstance(val, (list, dict)):
                    data[key] = json.dumps(val)
            kwargs['data'] = data

        log.info(f"[META REQUEST DATA] {method} {endpoint} data_keys={list(kwargs.get('data', {}).keys())}")
        response = await self.client.request(method, endpoint, **kwargs)
        
        if response.status_code >= 400 and response.status_code not in (429, 500, 503, 504):
            raise parse_meta_error(response)
            
        response.raise_for_status() 
        return response.json()

    # -----------------------------------------------------------------------
    # CAMPAIGN CREATION — 5-Step Publish Flow
    # -----------------------------------------------------------------------

    async def upload_image(
        self,
        ad_account_id: str,
        access_token: str,
        image_bytes: bytes,
        filename: str,
    ) -> Dict[str, Any]:
        """
        Step 1 — Upload a raw image to the Meta Ad Account media library.
        Returns a dict containing 'image_hash' and 'url'.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/adimages"
        # Meta expects multipart/form-data for image upload;
        # httpx handles this automatically when 'files' is set.
        files = {"filename": (filename, image_bytes)}
        response = await self.client.post(
            endpoint,
            data={"access_token": access_token},
            files=files,
            timeout=120.0,  # longer timeout for large image uploads
        )
        if response.status_code >= 400:
            raise parse_meta_error(response)
        result = response.json()
        # Meta returns: { "images": { "<filename>": { "hash": "...", "url": "..." } } }
        images = result.get("images", {})
        if images:
            first_key = next(iter(images))
            img_data = images[first_key]
            return {
                "image_hash": img_data.get("hash"),
                "image_url": img_data.get("url"),
            }
        return result

    async def create_campaign(
        self,
        ad_account_id: str,
        access_token: str,
        campaign_params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Step 2 — Create the top-level Campaign container on Meta.
        Campaigns are created as PAUSED so the user can review before spending.
        Returns {"id": "<campaign_id>"}.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/campaigns"
        special_cats = campaign_params.get("special_ad_categories", ["NONE"])
        # Meta rejects ["NONE"] — it must be an empty list when there are no categories
        if special_cats == ["NONE"] or special_cats == ["none"]:
            special_cats = []
        data = {
            "name":                            campaign_params["campaign_name"],
            "objective":                       campaign_params["objective"],
            "status":                          "PAUSED",   # safe default; user activates after review
            "special_ad_categories":           special_cats,
            "is_adset_budget_sharing_enabled": False,      # satisfy Meta v22.0 requirement for ad-set budgets
        }
        log.info(f"[PUBLISH] Creating campaign: {data['name']} (objective={data['objective']})")
        return await self._robust_request("POST", endpoint, access_token, data=data)

    async def create_ad_set(
        self,
        ad_account_id: str,
        access_token: str,
        adset_params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Step 3 — Create an Ad Set (budget, audience, schedule) linked to campaign.
        AdSets are created as PAUSED for safe review.
        Returns {"id": "<adset_id>"}.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/adsets"
        targeting = adset_params.get("targeting", {}) or {}

        # Ensure daily_budget is at least 100 cents (1 INR / $1) — Meta minimum
        raw_budget = int(adset_params.get("daily_budget", 100))
        daily_budget = max(raw_budget, 100)

        data = {
            "name":              adset_params.get("adset_name", f"{adset_params.get('campaign_name', 'Ad')} - Ad Set"),
            "campaign_id":       adset_params["fb_campaign_id"],
            "daily_budget":      str(daily_budget),
            "billing_event":     adset_params.get("billing_event", "IMPRESSIONS"),
            "optimization_goal": adset_params.get("optimization_goal", "LINK_CLICKS"),
            "bid_strategy":      adset_params.get("bid_strategy", "LOWEST_COST_WITHOUT_CAP"),
            "targeting":         targeting,
            "status":            "PAUSED",   # safe default
        }
        if adset_params.get("promoted_object"):
            data["promoted_object"] = adset_params["promoted_object"]
        if adset_params.get("start_time"):
            data["start_time"] = adset_params["start_time"]

        # Strip any None values — Meta rejects null fields
        data = {k: v for k, v in data.items() if v is not None}

        log.info(
            f"[PUBLISH] Creating ad set: {data['name']} "
            f"(optimization={data['optimization_goal']}, budget={daily_budget}cents)"
        )
        return await self._robust_request("POST", endpoint, access_token, data=data)

    # Valid Meta CTA types per objective (safe subset — covers all common use cases)
    _OBJECTIVE_CTAS: Dict[str, set] = {
        "OUTCOME_TRAFFIC":       {"LEARN_MORE", "SHOP_NOW", "BOOK_TRAVEL", "CONTACT_US", "GET_DIRECTIONS", "WATCH_MORE"},
        "OUTCOME_LEADS":         {"SIGN_UP", "LEARN_MORE", "CONTACT_US", "GET_QUOTE", "SUBSCRIBE", "APPLY_NOW"},
        "OUTCOME_SALES":         {"SHOP_NOW", "LEARN_MORE", "ORDER_NOW", "GET_OFFER", "BUY_TICKETS"},
        "OUTCOME_AWARENESS":     {"LEARN_MORE", "WATCH_MORE", "WATCH_VIDEO", "CONTACT_US"},
        "OUTCOME_ENGAGEMENT":    {"LIKE_PAGE", "LEARN_MORE", "SEND_MESSAGE", "WATCH_VIDEO", "FOLLOW_PAGE"},
        "OUTCOME_APP_PROMOTION": {"DOWNLOAD", "INSTALL_APP", "USE_APP", "OPEN_LINK", "LEARN_MORE"},
    }
    _DEFAULT_CTA = "LEARN_MORE"

    def _sanitize_cta(self, cta: str, objective: str) -> str:
        """Return cta if valid for objective, otherwise fall back to LEARN_MORE."""
        cta_upper = (cta or "").upper()
        allowed = self._OBJECTIVE_CTAS.get(objective, set())
        if cta_upper in allowed:
            return cta_upper
        fallback = self._DEFAULT_CTA
        if allowed:
            fallback = next(iter(allowed))  # first item from allowed set
        log.warning(
            f"[CREATIVE] CTA '{cta_upper}' is not valid for objective '{objective}'. "
            f"Falling back to '{fallback}'."
        )
        return fallback

    async def create_ad_creative(
        self,
        ad_account_id: str,
        access_token: str,
        creative_params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Step 4 — Create an immutable Ad Creative (visual + copy payload).
        Returns {"id": "<creative_id>"}.
        Note: Ad Creatives cannot be edited once created; create a new one instead.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/adcreatives"
        ad_copy   = creative_params.get("ad_copy") or {}
        creative  = creative_params.get("creative") or {}
        page_id   = creative_params.get("page_id", "") or ""
        objective = creative_params.get("objective", "OUTCOME_TRAFFIC")

        # Validate and sanitize CTA per objective
        raw_cta = creative.get("call_to_action", self._DEFAULT_CTA)
        valid_cta = self._sanitize_cta(raw_cta, objective)

        # Build link_data — strip None/empty values so Meta doesn't reject
        link_data: Dict[str, Any] = {
            "link":        creative.get("destination_url"),
            "message":     ad_copy.get("primary_text") or "",
            "name":        ad_copy.get("headline") or "",
            "description": ad_copy.get("description") or "",
            "call_to_action": {
                "type":  valid_cta,
                "value": {"link": creative.get("destination_url")},
            },
        }
        # Only include image_hash if one was actually uploaded
        image_hash = creative.get("image_hash") or ""
        if image_hash:
            link_data["image_hash"] = image_hash
        # Strip None/empty string values from link_data
        link_data = {k: v for k, v in link_data.items() if v not in (None, "")}
        # Always keep call_to_action even if destination_url is empty
        link_data["call_to_action"] = {
            "type":  valid_cta,
            "value": {"link": creative.get("destination_url") or ""},
        }

        object_story_spec: Dict[str, Any] = {
            "page_id":   page_id,
            "link_data": link_data,
        }

        data = {
            "name":               creative_params.get("creative_name", "AI Generated Creative"),
            "object_story_spec":  object_story_spec,
        }
        log.info(f"[PUBLISH] Creating ad creative: {data['name']} (cta={valid_cta}, has_image={bool(image_hash)})")
        return await self._robust_request("POST", endpoint, access_token, data=data)

    async def create_ad(
        self,
        ad_account_id: str,
        access_token: str,
        ad_params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Step 5 — Create the Ad container: link Ad Set to Creative and publish.
        Once this call succeeds, the ad enters Meta's review queue.
        Returns {"id": "<ad_id>"}.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/ads"
        data = {
            "name": ad_params.get("ad_name", "AI Generated Ad"),
            "adset_id": ad_params["fb_adset_id"],
            "creative": {"creative_id": ad_params["fb_creative_id"]},
            "status": "ACTIVE",
        }
        log.info(f"[PUBLISH] Creating ad: {data['name']}")
        return await self._robust_request("POST", endpoint, access_token, data=data)

    # -----------------------------------------------------------------------
    # CAMPAIGN EDITING — Post-Audit Modification
    # -----------------------------------------------------------------------

    async def update_campaign(
        self,
        campaign_fb_id: str,
        access_token: str,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Edit an existing Campaign (name, status, daily_budget, etc.).
        Uses POST /{campaign_id} per Meta Graph API conventions.
        """
        log.info(f"[EDIT] Updating campaign {campaign_fb_id}: {list(updates.keys())}")
        return await self._robust_request("POST", campaign_fb_id, access_token, data=updates)

    async def update_ad_set(
        self,
        adset_fb_id: str,
        access_token: str,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Edit an existing Ad Set (budget, targeting, status, etc.).
        """
        log.info(f"[EDIT] Updating ad set {adset_fb_id}: {list(updates.keys())}")
        return await self._robust_request("POST", adset_fb_id, access_token, data=updates)

    async def get_entity_details(
        self,
        entity_id: str,
        access_token: str,
        fields: str = "id,name,status",
    ) -> Dict[str, Any]:
        """
        Fetch current details of any Meta entity (campaign, adset, ad)
        by its ID.  Pass 'fields' as a comma-separated string.
        """
        log.info(f"[FETCH] Getting details for {entity_id}, fields={fields}")
        return await self._robust_request(
            "GET", entity_id, access_token, params={"fields": fields}
        )

    async def update_ad(
        self,
        ad_fb_id: str,
        access_token: str,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Edit an existing Ad (status, name, etc.).
        Note: To change ad copy or creative, create a new AdCreative instead.
        """
        log.info(f"[EDIT] Updating ad {ad_fb_id}: {list(updates.keys())}")
        return await self._robust_request("POST", ad_fb_id, access_token, data=updates)

    # -----------------------------------------------------------------------
    # CUSTOM AUDIENCES — Warm + Hot Funnel
    # -----------------------------------------------------------------------

    async def create_custom_audience(
        self,
        ad_account_id: str,
        access_token:  str,
        params:        Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Create a Meta Custom Audience (Website, Engagement, or Event-based).
        Returns {"id": "<audience_id>"}.
        """
        acct     = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/customaudiences"
        log.info(f"[AUDIENCE] Creating custom audience: {params.get('name')} (subtype={params.get('subtype')})")
        return await self._robust_request("POST", endpoint, access_token, data=params)

    async def get_pixel_events(
        self,
        pixel_id:     str,
        access_token: str,
    ) -> List[str]:
        """
        Fetch the list of event names that have fired on a Meta Pixel.
        Returns a list of strings like ["PageView", "AddToCart", "Purchase"].
        """
        endpoint = f"{pixel_id}/stats"
        resp = await self._robust_request(
            "GET", endpoint, access_token,
            params={"fields": "data_use_setting,last_fired_time", "aggregation": "event"}
        )
        # stats endpoint returns {"data": [{"event": "PageView", ...}, ...]}
        events = [item.get("event", "") for item in resp.get("data", []) if item.get("event")]
        log.info(f"[AUDIENCE] Pixel {pixel_id} fired events: {events}")
        return events

    async def get_custom_audience_map(
        self,
        ad_account_id: str,
        access_token:  str,
    ) -> Dict[str, str]:
        """
        Return a name → id map of all existing custom audiences in the ad account.
        Used to avoid creating duplicate audiences.
        """
        acct     = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/customaudiences"
        resp = await self._robust_request(
            "GET", endpoint, access_token,
            params={"fields": "id,name", "limit": "200"}
        )
        return {item["name"]: item["id"] for item in resp.get("data", []) if item.get("name")}

    async def search_city_key(self, city_name: str, country_code: str, access_token: str) -> Optional[str]:
        """
        Search for a city key on Meta Graph API using type=adgeolocation.
        """
        try:
            endpoint = "search"
            params = {
                "type": "adgeolocation",
                "q": city_name,
                "location_types": "['city']",
            }
            res = await self._robust_request("GET", endpoint, access_token, params=params)
            data = res.get("data", [])
            for item in data:
                # Match country if provided to avoid wrong country matches
                if country_code and item.get("country_code", "").upper() != country_code.upper():
                    continue
                if item.get("key"):
                    log.info(f"[GEOTARGETING] Resolved city '{city_name}' ({country_code}) to key {item['key']}")
                    return item["key"]
            # If no country-specific match, return first key found
            if data and data[0].get("key"):
                log.info(f"[GEOTARGETING] Resolved city '{city_name}' to key {data[0]['key']} (no country match)")
                return data[0]["key"]
        except Exception as e:
            log.warning(f"[GEOTARGETING] Failed to resolve city key for '{city_name}': {e}")
        return None

    async def search_interest_id(self, interest_name: str, access_token: str) -> Optional[str]:
        """
        Search for an interest ID on Meta Graph API using type=adinterest.
        """
        try:
            endpoint = "search"
            params = {
                "type": "adinterest",
                "q": interest_name,
            }
            res = await self._robust_request("GET", endpoint, access_token, params=params)
            data = res.get("data", [])
            if data and data[0].get("id"):
                log.info(f"[INTEREST] Resolved interest '{interest_name}' to ID {data[0]['id']}")
                return data[0]["id"]
        except Exception as e:
            log.warning(f"[INTEREST] Failed to resolve interest ID for '{interest_name}': {e}")
        return None


    # -----------------------------------------------------------------------
    # CUSTOMER LIST AUDIENCES — Upload hashed PII to Meta
    # Per: meta_ads_audience_api_guide.pdf
    # -----------------------------------------------------------------------

    # Normalization rules per Meta spec:
    # EMAIL  → lowercase, strip whitespace
    # PHONE  → digits only (no +, -, spaces), must include country code
    # FN/LN  → lowercase, remove punctuation
    # GEN    → "m" or "f" only
    # EXTID  → no hashing needed (passed as-is)
    # MADID  → no hashing needed (passed as-is)
    _NO_HASH_KEYS = {"EXTID", "MADID"}

    def _normalize_and_hash(self, key: str, value: str) -> str:
        """
        Normalize a PII value per Meta's rules and return its SHA256 hex digest.
        Keys in _NO_HASH_KEYS are returned as-is without hashing.
        """
        import hashlib, re, string

        if key in self._NO_HASH_KEYS:
            return value

        v = (value or "").strip()

        if key == "EMAIL":
            v = v.lower()
        elif key == "PHONE":
            # Remove everything except digits — country code must already be included
            v = re.sub(r"\D", "", v)
        elif key in ("FN", "LN"):
            v = v.lower()
            v = v.translate(str.maketrans("", "", string.punctuation))
        elif key == "GEN":
            v = v.lower()[0] if v else ""   # "m" or "f"
        # DOB, DOBM, DOBD, DOBY, CT, ST, ZP, COUNTRY — lowercase + strip only
        else:
            v = v.lower()

        return hashlib.sha256(v.encode("utf-8")).hexdigest()

    async def create_customer_list_audience(
        self,
        ad_account_id:        str,
        access_token:         str,
        name:                 str,
        description:          str = "",
        customer_file_source: str = "USER_PROVIDED_ONLY",
    ) -> Dict[str, Any]:
        """
        Step 1 of customer-list upload flow.
        Creates an empty CUSTOM audience container on Meta.

        Args:
            customer_file_source: "USER_PROVIDED_ONLY" | "PARTNER_PROVIDED_ONLY" |
                                  "BOTH_USER_AND_PARTNER_PROVIDED"
        Returns: {"id": "<audience_id>"}
        """
        acct     = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/customaudiences"
        data = {
            "name":                 name,
            "subtype":              "CUSTOM",
            "customer_file_source": customer_file_source,
            "description":          description,
        }
        log.info(f"[AUDIENCE] Creating customer-list audience: '{name}'")
        return await self._robust_request("POST", endpoint, access_token, data=data)

    async def upload_users_to_audience(
        self,
        audience_id:  str,
        access_token: str,
        schema:       List[str],
        records:      List[Dict[str, str]],
        session_id:   int,
        batch_seq:    int = 1,
        last_batch:   bool = True,
    ) -> Dict[str, Any]:
        """
        Step 2 — Upload one batch (≤ 10,000 records) of hashed user data to an audience.

        Args:
            schema:     Field names, e.g. ["EMAIL", "PHONE", "FN", "LN"]
            records:    List of dicts matching the schema keys (raw/unhashed values)
            session_id: Unique integer for this upload session
            batch_seq:  Sequence number of this batch (1-indexed)
            last_batch: True if this is the final batch in the session

        Returns: Meta API response (num_received, num_invalid_entries, etc.)
        """
        if len(records) > 10_000:
            raise ValueError("Meta allows max 10,000 records per API call. Split into smaller batches.")

        # Normalize + hash each record according to schema order
        hashed_data = []
        for rec in records:
            row = []
            for key in schema:
                raw_val = str(rec.get(key, ""))
                row.append(self._normalize_and_hash(key, raw_val))
            hashed_data.append(row)

        payload_obj = {
            "schema":  schema,
            "data":    hashed_data,
        }
        session_obj = {
            "session_id":      session_id,
            "batch_seq":       batch_seq,
            "last_batch_flag": last_batch,
            "estimated_num_total": len(hashed_data),
        }

        endpoint = f"{audience_id}/users"
        log.info(
            f"[AUDIENCE] Uploading batch {batch_seq} "
            f"({len(records)} records) to audience {audience_id} "
            f"(last={last_batch})"
        )
        return await self._robust_request(
            "POST", endpoint, access_token,
            data={"payload": payload_obj, "session": session_obj},
        )

    async def replace_audience_users(
        self,
        audience_id:  str,
        access_token: str,
        schema:       List[str],
        records:      List[Dict[str, str]],
        session_id:   int,
    ) -> Dict[str, Any]:
        """
        Replace ALL users in an existing custom audience in one call.
        Deletes existing members and replaces with the new hashed list.

        Audience 'operation_status' must be 'Normal' before calling this.
        Max 10,000 records per call (same batching rules as upload_users_to_audience).
        """
        if len(records) > 10_000:
            raise ValueError("Meta allows max 10,000 records per replace call. Split larger lists.")

        hashed_data = []
        for rec in records:
            row = [self._normalize_and_hash(key, str(rec.get(key, ""))) for key in schema]
            hashed_data.append(row)

        payload_obj = {"schema": schema, "data": hashed_data}
        session_obj = {
            "session_id":      session_id,
            "batch_seq":       1,
            "last_batch_flag": True,
            "estimated_num_total": len(hashed_data),
        }

        endpoint = f"{audience_id}/usersreplace"
        log.info(f"[AUDIENCE] Replacing all users in audience {audience_id} ({len(records)} records)")
        return await self._robust_request(
            "POST", endpoint, access_token,
            data={"payload": payload_obj, "session": session_obj},
        )

    async def list_custom_audiences(
        self,
        ad_account_id: str,
        access_token:  str,
    ) -> List[Dict[str, Any]]:
        """
        Fetch all custom audiences for an ad account with full metadata.
        Returns a list of audience objects with id, name, subtype,
        approximate_count, operation_status, etc.
        """
        acct     = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/customaudiences"
        fields   = "id,name,subtype,approximate_count,operation_status,description,customer_file_source,time_created,time_updated"
        resp = await self._robust_request(
            "GET", endpoint, access_token,
            params={"fields": fields, "limit": "200"},
        )
        return resp.get("data", [])

    # --- DETAIL FETCHERS (for Recommendation Engine) ---



    async def get_campaign_details(
        self,
        campaign_fb_id: str,
        access_token: str,
    ) -> Dict[str, Any]:
        """
        Fetch current live settings for a campaign.
        Returns name, status, objective, special_ad_categories, daily_budget, etc.
        """
        fields = "id,name,status,objective,special_ad_categories,daily_budget,lifetime_budget,buying_type,bid_strategy"
        return await self._robust_request(
            "GET", campaign_fb_id, access_token,
            params={"fields": fields}
        )

    async def get_adset_details(
        self,
        adset_fb_id: str,
        access_token: str,
    ) -> Dict[str, Any]:
        """
        Fetch current live settings for an ad set.
        Returns targeting, budget, optimization_goal, billing_event, bid_strategy, etc.
        """
        fields = (
            "id,name,status,daily_budget,lifetime_budget,targeting,"
            "optimization_goal,billing_event,bid_strategy,bid_amount,"
            "start_time,end_time,campaign_id,promoted_object"
        )
        return await self._robust_request(
            "GET", adset_fb_id, access_token,
            params={"fields": fields}
        )

    async def get_ad_details(
        self,
        ad_fb_id: str,
        access_token: str,
    ) -> Dict[str, Any]:
        """
        Fetch current live settings for an ad.
        Returns name, status, creative linkage, adset_id.
        """
        fields = "id,name,status,adset_id,creative{id,name,title,body,image_hash,image_url,object_story_spec}"
        return await self._robust_request(
            "GET", ad_fb_id, access_token,
            params={"fields": fields}
        )

    async def get_adsets_for_campaign(
        self,
        campaign_fb_id: str,
        access_token: str,
    ) -> List[Dict[str, Any]]:
        """
        Fetch all ad sets under a campaign with their full details.
        """
        fields = (
            "id,name,status,daily_budget,lifetime_budget,targeting,"
            "optimization_goal,billing_event,bid_strategy,bid_amount,"
            "start_time,end_time,promoted_object"
        )
        result = await self._robust_request(
            "GET", f"{campaign_fb_id}/adsets", access_token,
            params={"fields": fields, "limit": 100}
        )
        return result.get("data", [])

    async def get_ads_for_campaign(
        self,
        campaign_fb_id: str,
        access_token: str,
    ) -> List[Dict[str, Any]]:
        """
        Fetch all ads under a campaign with their full details.
        """
        fields = "id,name,status,adset_id,creative{id,name,title,body,image_hash,image_url}"
        result = await self._robust_request(
            "GET", f"{campaign_fb_id}/ads", access_token,
            params={"fields": fields, "limit": 100}
        )
        return result.get("data", [])

    async def get_facebook_pages(
        self,
        access_token: str,
    ) -> List[Dict[str, Any]]:
        """
        Fetch Facebook Pages associated with the access token.
        Returns a list of {id, name, access_token} dicts.
        Required to resolve the page_id needed for create_ad_creative.
        """
        response = await self._robust_request(
            "GET", "/me/accounts", access_token,
            params={"fields": "id,name,access_token,picture", "limit": 50}
        )
        return response.get("data", [])

    async def get_account_details(
        self,
        ad_account_id: str,
        access_token: str,
    ) -> Dict[str, Any]:
        """
        Fetch currency and timezone for an ad account from Meta.
        Returns e.g. {"currency": "INR", "timezone_name": "Asia/Kolkata"}.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        try:
            result = await self._robust_request(
                "GET", acct, access_token,
                params={"fields": "currency,timezone_name"}
            )
            log.info(
                f"[ACCOUNT] {acct} → currency={result.get('currency')} "
                f"timezone={result.get('timezone_name')}"
            )
            return result
        except Exception as e:
            log.warning(f"[ACCOUNT] Could not fetch account details for {acct}: {e}")
            return {}


    # --- META BATCH API (for syncing multiple accounts in 1 HTTP call) ---
    async def batch_request(
        self,
        requests_list: List[Dict[str, str]],
        access_token: str,
    ) -> List[Dict[str, Any]]:
        """
        Sends multiple Meta API calls in a single HTTP request using the Batch API.
        Meta allows up to 50 sub-requests per batch.
        
        Args:
            requests_list: List of {"method": "GET", "relative_url": "act_xxx/campaigns?fields=..."} dicts
            access_token:  The shared Meta access token

        Returns:
            List of parsed response bodies, in the same order as requests_list.
            Failed sub-requests return {"error": <error_body>}.
        """
        if not requests_list:
            return []

        # Meta Batch API endpoint is the root URL (no version prefix needed for batch)
        batch_url = f"{BASE_URL}/"
        results = []

        # Meta allows max 50 requests per batch — chunk if needed
        chunk_size = 50
        for i in range(0, len(requests_list), chunk_size):
            chunk = requests_list[i : i + chunk_size]
            try:
                response = await self.client.post(
                    batch_url,
                    data={
                        "access_token": access_token,
                        "batch": json.dumps(chunk),
                        "include_headers": "false",  # saves bandwidth
                    },
                    timeout=60.0,
                )
                response.raise_for_status()
                batch_results = response.json()  # List of {code, body} objects

                for item in batch_results:
                    if item is None:
                        results.append({})
                        continue
                    body_str = item.get("body", "{}")
                    try:
                        body = json.loads(body_str)
                    except (json.JSONDecodeError, TypeError):
                        body = {}

                    if item.get("code", 200) >= 400:
                        log.warning(f"[BATCH] Sub-request failed: code={item.get('code')} body={body_str[:200]}")
                        results.append({"error": body})
                    else:
                        results.append(body)

            except Exception as e:
                log.error(f"[BATCH] Batch request failed: {e}")
                # Return empty results for this whole chunk rather than crashing
                results.extend([{"error": str(e)}] * len(chunk))

        return results

    async def batch_fetch_campaigns_for_accounts(
        self,
        accounts: List[Dict[str, str]],  # [{"fb_account_id": "act_xxx", "access_token": "..."}]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetch campaigns for multiple ad accounts in a SINGLE Meta Batch API call.
        
        Returns:
            { "act_xxx": [campaign, ...], "act_yyy": [campaign, ...], ... }
        """
        if not accounts:
            return {}

        # All accounts share the same token (from the same OAuth)
        access_token = accounts[0]["access_token"]

        # Build one sub-request per account
        requests_list = [
            {
                "method": "GET",
                "relative_url": (
                    f"{acc['fb_account_id']}/campaigns"
                    f"?fields=id,name,status,objective&limit=100"
                )
            }
            for acc in accounts
        ]

        batch_results = await self.batch_request(requests_list, access_token)

        result_map: Dict[str, List[Dict[str, Any]]] = {}
        for acc, result in zip(accounts, batch_results):
            if "error" in result:
                log.warning(f"[BATCH] Campaign fetch failed for {acc['fb_account_id']}: {result['error']}")
                result_map[acc["fb_account_id"]] = []
            else:
                result_map[acc["fb_account_id"]] = result.get("data", [])

        log.info(
            f"[BATCH] Fetched campaigns for {len(accounts)} accounts in 1 HTTP call. "
            f"Total campaigns: {sum(len(v) for v in result_map.values())}"
        )
        return result_map

    # --- DATA FETCHING (AUDIT) ---
    async def get_ad_campaigns(self, ad_account_id: str, access_token: str, campaign_ids: List[str] = None) -> List[Dict[str, Any]]:
        # Ensure it starts with act_ for the Meta API, but don't double up
        clean_id = str(ad_account_id).replace("act_", "")
        endpoint = f"act_{clean_id}/campaigns"
        params = {
            "fields": (
                "id,name,status,objective,created_time,campaign_budget_optimization,"
                "daily_budget,lifetime_budget,spend_cap,bid_strategy,start_time,stop_time,"
                "configured_status,effective_status,issues_info,special_ad_categories,"
                "buying_type,budget_remaining"
            ),
            "limit": 100
        }
        if campaign_ids:
            params["filtering"] = f"[{{\"field\":\"id\",\"operator\":\"IN\",\"value\":{json.dumps(campaign_ids)}}}]"

        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    async def get_ad_sets_for_campaigns(self, ad_account_id: str, access_token: str, campaign_ids: List[str]) -> List[Dict[str, Any]]:
        if not campaign_ids: return []
        clean_id = str(ad_account_id).replace("act_", "")
        endpoint = f"act_{clean_id}/adsets"
        params = {
            "fields": (
                "id,name,campaign_id,status,daily_budget,lifetime_budget,start_time,end_time,"
                "targeting,bid_amount,bid_strategy,optimization_goal,billing_event,adset_schedule,"
                "destination_type,promoted_object,configured_status,effective_status,"
                "learning_stage_info,issues_info,attribution_spec"
            ),
            "filtering": f"[{{\"field\":\"campaign.id\",\"operator\":\"IN\",\"value\":{json.dumps(campaign_ids)}}}]",
            "limit": 500
        }
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    async def get_ads_for_ad_sets(self, ad_account_id: str, access_token: str, ad_set_ids: List[str]) -> List[Dict[str, Any]]:
        if not ad_set_ids: return []
        endpoint = f"act_{ad_account_id}/ads"
        params = {
            "fields": (
                "id,name,adset_id,status,effective_status,configured_status,"
                "creative{id,name,object_story_spec,call_to_action_type,link_url},"
                "tracking_specs,conversion_specs"
            ),
            "filtering": f"[{{\"field\":\"adset.id\",\"operator\":\"IN\",\"value\":{json.dumps(ad_set_ids)}}}]",
            "limit": 500
        }
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    # --- LIGHTWEIGHT FETCHERS (used by fast sync only) ---
    # Fetch ALL ad sets / ads for an account with minimal fields and NO filters.
    # Avoids Meta's "reduce the amount of data" error on large accounts.

    async def get_all_ad_sets_light(self, ad_account_id: str, access_token: str) -> List[Dict[str, Any]]:
        """Fetch all ad sets for an account with minimal fields. No campaign filter."""
        endpoint = f"act_{ad_account_id}/adsets"
        params = {"fields": "id,name,campaign_id,status", "limit": 500}
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    async def get_all_ads_light(self, ad_account_id: str, access_token: str) -> List[Dict[str, Any]]:
        """Fetch all ads for an account with minimal fields. No adset filter."""
        endpoint = f"act_{ad_account_id}/ads"
        params = {"fields": "id,name,adset_id,status", "limit": 500}
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    async def get_campaign_insights_bulk(self, ad_account_id: str, access_token: str) -> List[Dict[str, Any]]:
        """
        Fetch aggregated insights for ALL campaigns in 1 API call.
        Returns spend, impressions, clicks, conversions, reach per campaign (last 30 days).
        Used by fast sync for instant metrics display.
        """
        endpoint = f"act_{ad_account_id}/insights"
        params = {
            "fields": "campaign_id,campaign_name,spend,impressions,clicks,reach,actions,ctr,cpc,cpm",
            "level": "campaign",
            "date_preset": "last_30d",
            "time_increment": 1,
            "limit": 500
        }
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    async def get_creatives_for_ads(self, access_token: str, creative_ids: List[str]) -> List[Dict[str, Any]]:
        if not creative_ids: return []
        
        # Meta allows max 50 IDs per call. Chunk the creative_ids.
        chunk_size = 50
        all_creatives = []
        
        for i in range(0, len(creative_ids), chunk_size):
            chunk = creative_ids[i : i + chunk_size]
            endpoint = "/" 
            params = {
                "ids": ",".join(chunk),
                "fields": "id,name,status,image_url,thumbnail_url,video_id,object_story_spec,asset_feed_spec,call_to_action_type,link_url", 
                "limit": 500
            }
            try:
                response = await self._robust_request("GET", endpoint, access_token, params=params)
                if response:
                    all_creatives.extend(list(response.values()))
            except Exception as e:
                log.warning(f"Failed to fetch chunk of creatives: {e}")
                continue

        creatives = all_creatives

        # --- VIDEO URL ENRICHMENT START ---
        video_ids = [c.get("video_id") for c in creatives if c.get("video_id")]
        
        if video_ids:
            log.info(f"🎬 [VIDEO ENRICHMENT] Resolving source URLs for {len(video_ids)} video(s): {video_ids}")
            try:
                # Step 1: Try with User Access Token + expanded fields
                video_params = {
                    "ids": ",".join(video_ids),
                    "fields": "source,permalink_url,picture",
                    "limit": 500
                }
                video_response = await self._robust_request("GET", "/", access_token, params=video_params)
                
                # Map video_id -> source_url (only if source is truthy)
                video_map = {}
                unresolved_ids = []
                if video_response:
                    for vid, data in video_response.items():
                        source_url = data.get("source")
                        if source_url:
                            video_map[vid] = source_url
                            log.info(f"🎬 [VIDEO ENRICHMENT] ✅ Video {vid}: source URL resolved via User Token")
                        else:
                            log.warning(f"🎬 [VIDEO ENRICHMENT] ⚠️ Video {vid}: source=null with User Token "
                                       f"(permalink_url={data.get('permalink_url', 'N/A')[:60]})")
                            unresolved_ids.append(vid)
                
                # Step 2: For unresolved videos, retry with Page Access Token
                # (Page-owned videos require a Page token to expose the 'source' field)
                if unresolved_ids:
                    log.info(f"🎬 [VIDEO ENRICHMENT] Retrying {len(unresolved_ids)} video(s) with Page Access Token...")
                    try:
                        page_response = await self._robust_request(
                            "GET", "/me/accounts", access_token,
                            params={"fields": "name,id,access_token", "limit": 100}
                        )
                        pages = page_response.get("data", [])
                        if pages:
                            page_token = pages[0].get("access_token")
                            page_name = pages[0].get("name", "Unknown")
                            log.info(f"🎬 [VIDEO ENRICHMENT] Using Page Token from '{page_name}'")
                            
                            retry_params = {
                                "ids": ",".join(unresolved_ids),
                                "fields": "source,permalink_url",
                                "limit": 500
                            }
                            retry_response = await self._robust_request("GET", "/", page_token, params=retry_params)
                            
                            if retry_response:
                                for vid, data in retry_response.items():
                                    source_url = data.get("source")
                                    if source_url:
                                        video_map[vid] = source_url
                                        log.info(f"🎬 [VIDEO ENRICHMENT] ✅ Video {vid}: source URL resolved via Page Token!")
                                    else:
                                        log.warning(f"🎬 [VIDEO ENRICHMENT] ❌ Video {vid}: source still null even with Page Token")
                        else:
                            log.warning(f"🎬 [VIDEO ENRICHMENT] No Facebook Pages found - cannot retry with Page Token")
                    except Exception as page_err:
                        log.warning(f"🎬 [VIDEO ENRICHMENT] Page Token retry failed: {page_err}")
                
                # Step 3: Enrich creatives with resolved URLs
                for creative in creatives:
                    vid = creative.get("video_id")
                    if vid and vid in video_map:
                        creative["video_url"] = video_map[vid]
                        log.info(f"🎬 [VIDEO ENRICHMENT] ✅ Creative {creative.get('id')}: video_url SET ({video_map[vid][:80]}...)")
                    elif vid:
                        log.warning(f"🎬 [VIDEO ENRICHMENT] ❌ Creative {creative.get('id')}: video_url NOT resolved (video_id={vid})")
                        
            except Exception as e:
                log.warning(f"Failed to fetch video sources: {e}")
                # Continue without video url, don't crash
        # --- VIDEO URL ENRICHMENT END ---

        return creatives

    # --- INSIGHTS FETCHING ---
    async def get_campaign_daily_insights(self, campaign_id: str, access_token: str) -> List[Dict[str, Any]]:
        endpoint = f"{campaign_id}/insights"
        params = {
            # "last_90d" may miss today's data for new campaigns. "maximum" is safest.
            "date_preset": "maximum", 
            # === END OF FIX ===
            "fields": "cpc,cpm,ctr,spend,impressions,clicks,actions,cost_per_action_type,reach,frequency,date_start,date_stop",
            "level": "campaign",
            "time_increment": 1  
        }
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        
        # Add date to each summary, as API puts it in date_start
        data = response.get("data", [])
        for summary in data:
            summary['date'] = summary.get('date_start')
        return data

    async def get_campaign_breakdown_insights(self, campaign_id: str, access_token: str, breakdowns: List[str]) -> List[Dict[str, Any]]:
        endpoint = f"{campaign_id}/insights"
        params = {
            "date_preset": "maximum", # Fixed
            "fields": "cpc,cpm,ctr,spend,impressions,clicks,actions,cost_per_action_type,reach",
            "level": "campaign",
            "breakdowns": ",".join(breakdowns)
        }
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    async def get_ad_level_insights(self, ad_account_id: str, access_token: str, campaign_ids: List[str]) -> List[Dict[str, Any]]:
        if not campaign_ids: return []
        endpoint = f"act_{ad_account_id}/insights"
        params = {
            "date_preset": "maximum", # Fixed
            "fields": "ad_id,ad_name,cpc,cpm,ctr,spend,impressions,clicks,actions,cost_per_action_type",
            "level": "ad",
            "filtering": f"[{{\"field\":\"campaign.id\",\"operator\":\"IN\",\"value\":{json.dumps(campaign_ids)}}}]",
            "limit": 500
        }
        response = await self._robust_request("GET", endpoint, access_token, params=params)
        return response.get("data", [])

    # --- META PIXEL ENDPOINTS ---
    async def get_ad_account_pixels(self, ad_account_id: str, access_token: str) -> List[Dict[str, Any]]:
        """Fetch all pixels associated with the ad account."""
        endpoint = f"act_{ad_account_id}/adspixels"
        params = {
            "fields": "id,name,owner_ad_account,is_unavailable,last_fired_time,creation_time",
            "limit": 50
        }
        try:
            response = await self._robust_request("GET", endpoint, access_token, params=params)
            return response.get("data", [])
        except MetaAPIError as e:
            log.warning(f"Failed to fetch pixels for account {ad_account_id}: {e.message}")
            return []

    async def get_pixel_details(self, pixel_id: str, access_token: str) -> Dict[str, Any]:
        """Fetch detailed configuration for a specific pixel."""
        endpoint = f"{pixel_id}"
        params = {
            "fields": "id,name,code,is_unavailable,last_fired_time,data_use_setting,owner_ad_account,creation_time"
        }
        try:
            response = await self._robust_request("GET", endpoint, access_token, params=params)
            return response
        except MetaAPIError as e:
            log.warning(f"Failed to fetch pixel details for {pixel_id}: {e.message}")
            return {}

    async def get_pixel_event_stats(self, pixel_id: str, access_token: str, aggregation: str = "event_total_counts") -> List[Dict[str, Any]]:
        """
        Fetch event statistics for a pixel (last 7 days).
        
        Aggregation options:
        - 'event': Top 100 events broken down by hour
        - 'event_total_counts': Active events with total counts
        - 'browser_type': Fires per browser type
        - 'device_type': Fires per device type
        """
        endpoint = f"{pixel_id}/stats"
        params = {
            "aggregation": aggregation
        }
        try:
            response = await self._robust_request("GET", endpoint, access_token, params=params)
            return response.get("data", [])
        except MetaAPIError as e:
            log.warning(f"Failed to fetch pixel stats for {pixel_id}: {e.message}")
            return []
        
    #newly added
    async def get_adset_daily_insights(
        self,
        ad_account_id: str,
        access_token: str,
        ad_set_ids: List[str]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetch day-wise insights for each Ad Set.
        """
        if not ad_set_ids:
            return {}

        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/insights"
        params = {
            "date_preset": "maximum",
            "fields": (
                "adset_id,spend,impressions,clicks,ctr,cpc,cpm,"
                "actions,reach,frequency,date_start,date_stop"
            ),
            "level": "adset",
            "time_increment": 1,
            "filtering": json.dumps([
                {
                    "field": "adset.id",
                    "operator": "IN",
                    "value": ad_set_ids
                }
            ]),
            "limit": 500
        }

        response = await self._robust_request(
            "GET",
            endpoint,
            access_token,
            params=params
        )

        data = response.get("data", [])

        # Group by adset_id
        adset_insights_map: Dict[str, List[Dict[str, Any]]] = {}
        for row in data:
            adset_id = row.get("adset_id")
            if not adset_id:
                continue
            adset_insights_map.setdefault(adset_id, []).append(row)

        return adset_insights_map

    async def get_ad_daily_insights(
        self,
        ad_account_id: str,
        access_token: str,
        ad_ids: List[str]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetch day-wise insights for each Ad.
        """
        if not ad_ids:
            return {}

        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        endpoint = f"{acct}/insights"
        params = {
            "date_preset": "maximum",
            "fields": (
                "ad_id,spend,impressions,clicks,ctr,cpc,cpm,"
                "actions,reach,frequency,date_start,date_stop"
            ),
            "level": "ad",
            "time_increment": 1,
            "filtering": json.dumps([
                {
                    "field": "ad.id",
                    "operator": "IN",
                    "value": ad_ids
                }
            ]),
            "limit": 500
        }

        response = await self._robust_request(
            "GET",
            endpoint,
            access_token,
            params=params
        )

        data = response.get("data", [])

        ad_insights_map: Dict[str, List[Dict[str, Any]]] = {}
        for row in data:
            ad_id = row.get("ad_id")
            if not ad_id:
                continue
            ad_insights_map.setdefault(ad_id, []).append(row)

        return ad_insights_map


    async def get_audience_breakdown_insights(
        self,
        ad_account_id: str,
        access_token: str,
        entity_ids: List[str],
        level: str,  # "campaign" | "adset" | "ad"
        breakdown: str,  # "age", "gender", "country", "device_platform", "publisher_platform"
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetch insights broken down by a single dimension for a set of entities.
        Returns: { entity_id: [ { breakdown_key: value, impressions: ..., clicks: ..., spend: ..., ctr: ... }, ... ] }
        """
        if not entity_ids:
            return {}

        # Map level to the correct filter field and ID key in response
        level_config = {
            "campaign": {"filter_field": "campaign.id", "id_key": "campaign_id"},
            "adset":    {"filter_field": "adset.id",    "id_key": "adset_id"},
            "ad":       {"filter_field": "ad.id",       "id_key": "ad_id"},
        }
        cfg = level_config.get(level)
        if not cfg:
            log.warning(f"[DEMOGRAPHICS] Unknown level '{level}'. Skipping breakdown '{breakdown}'.")
            return {}

        endpoint = f"act_{ad_account_id}/insights"
        id_key = cfg["id_key"]
        
        # Meta has URL length limits. Batch entity_ids into chunks of 25.
        chunk_size = 25
        all_data = []
        
        log.info(f"[DEMOGRAPHICS] Fetching breakdown '{breakdown}' at level '{level}' for {len(entity_ids)} entities (batched in chunks of {chunk_size})...")
        
        for i in range(0, len(entity_ids), chunk_size):
            chunk = entity_ids[i : i + chunk_size]
            params = {
                "date_preset": "maximum",
                "fields": f"{id_key},impressions,clicks,spend,reach,ctr,date_start",
                "level": level,
                "breakdowns": breakdown,
                "filtering": json.dumps([{
                    "field": cfg["filter_field"],
                    "operator": "IN",
                    "value": chunk,
                }]),
                "limit": 1000,
            }

            try:
                response = await self._robust_request("GET", endpoint, access_token, params=params)
                chunk_data = response.get("data", [])
                all_data.extend(chunk_data)
                log.info(f"[DEMOGRAPHICS]   • Chunk {i//chunk_size + 1}: Received {len(chunk_data)} rows.")
            except Exception as e:
                log.warning(f"[DEMOGRAPHICS] ❌ Chunk {i//chunk_size + 1} failed for '{breakdown}' at level '{level}': {e}")
                # We continue with other chunks instead of failing the whole breakdown
                continue

        # Group by entity ID
        result: Dict[str, List[Dict[str, Any]]] = {}
        for row in all_data:
            entity_id = str(row.get(id_key, ""))
            if not entity_id:
                continue
            entry = {
                breakdown: row.get(breakdown, "unknown"),
                "impressions": int(row.get("impressions", 0)),
                "clicks": int(row.get("clicks", 0)),
                "spend": float(row.get("spend", 0)),
                "reach": int(row.get("reach", 0)),
                "ctr": round(float(row.get("ctr", 0)), 4),
                "date_start": row.get("date_start"),
            }
            result.setdefault(entity_id, []).append(entry)

        if not result:
            log.info(f"[DEMOGRAPHICS] ℹ️ Breakdown '{breakdown}' at level '{level}' returned 0 rows across all chunks.")
        else:
            log.info(f"[DEMOGRAPHICS] ✅ Finished. Collected data for {len(result)} unique entities.")

        return result

    async def fetch_audience_demographics(
        self,
        ad_account_id: str,
        access_token: str,
        campaign_ids: List[str],
        adset_ids: List[str],
        ad_ids: List[str],
    ) -> Dict[str, Any]:
        """
        Fetch all 6 demographic breakdowns (age, gender, country, region, device_platform, publisher_platform)
        for campaign, adset, and ad levels in parallel.
        Returns a nested dict:
            {
              "campaign": { campaign_id: { "age": [...], "gender": [...], "country": [...], "region": [...], ... } },
              "adset":    { adset_id:    { ... } },
              "ad":       { ad_id:       { ... } },
            }
        """
        breakdowns = ["age", "gender", "country", "region", "device_platform", "publisher_platform"]
        levels = [
            ("campaign", campaign_ids),
            ("adset",    adset_ids),
            ("ad",       ad_ids),
        ]

        # Build all tasks
        tasks = []
        task_meta = []  # (level, breakdown)
        for level, ids in levels:
            for bd in breakdowns:
                tasks.append(
                    self.get_audience_breakdown_insights(ad_account_id, access_token, ids, level, bd)
                )
                task_meta.append((level, bd))

        log.info(f"[DEMOGRAPHICS] Orchestrating {len(tasks)} parallel breakdown tasks...")
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Organise into output structure
        # output[level][entity_id][breakdown] = [rows]
        output: Dict[str, Dict[str, Dict[str, List]]] = {
            "campaign": {}, "adset": {}, "ad": {}
        }
        for (level, bd), result in zip(task_meta, results):
            if isinstance(result, Exception):
                log.warning(f"[DEMOGRAPHICS] gather error level={level} bd={bd}: {result}")
                continue
            for entity_id, rows in result.items():
                output[level].setdefault(entity_id, {})
                output[level][entity_id][bd] = rows

        log.info(f"[DEMOGRAPHICS] Finished orchestrating demographics. Categories: {list(output.keys())}")
        return output

    async def fetch_ads_with_creatives(
        self,
        fb_account_id: str,
        token: str,
        campaign_ids: List[str]
    ) -> List[Dict[str, Any]]:
        """
        Orchestrator to get Ads + Creative Details for specific campaigns.
        Used by 'fetch_creatives' node.
        """
        if not campaign_ids:
            return []

        # 1. Get Ad Sets
        # (We need ad sets to get ads, as get_ads_for_ad_sets requires ad_set_ids)
        ad_sets = await self.get_ad_sets_for_campaigns(fb_account_id, token, campaign_ids)
        ad_set_ids = [a['id'] for a in ad_sets]
        
        if not ad_set_ids:
            return []

        # 2. Get Ads
        ads = await self.get_ads_for_ad_sets(fb_account_id, token, ad_set_ids)
        if not ads:
            return []

        # 3. Get Creatives
        creative_ids = list(set([ad['creative']['id'] for ad in ads if 'creative' in ad]))
        creatives_list = await self.get_creatives_for_ads(token, creative_ids)
        
        # 4. Dictionary Map for joining
        creatives_map = {c['id']: c for c in creatives_list}

        # 5. Join Code
        enriched_ads = []
        for ad in ads:
            # Copy ad to avoid mutating original if used elsewhere (though list is fresh here)
            ad_obj = ad.copy()
            
            # Embed full creative details
            if 'creative' in ad and 'id' in ad['creative']:
                cid = ad['creative']['id']
                if cid in creatives_map:
                    creative_data = creatives_map[cid].copy()
                    # Rename creative name and ID to avoid overwriting ad details
                    if 'name' in creative_data:
                        creative_data['creative_name'] = creative_data.pop('name')
                    if 'id' in creative_data:
                        creative_data['creative_id'] = creative_data.pop('id')
                    ad_obj.update(creative_data) # Flatten/Mixin creative details into ad
            
            enriched_ads.append(ad_obj)
            
        return enriched_ads

    async def get_ad_account_details(self, ad_account_id: str, access_token: str) -> Dict[str, Any]:
        """Fetch high-level account details like currency and timezone."""
        clean_id = str(ad_account_id).replace("act_", "")
        endpoint = f"act_{clean_id}"
        params = {
            "fields": (
                "currency,timezone_name,name,account_status,spend_cap,amount_spent,"
                "balance,funding_source_details,is_prepay_account"
            )
        }
        try:
            return await self._robust_request("GET", endpoint, access_token, params=params)
        except MetaAPIError as e:
            log.warning(f"Failed to fetch account details for {ad_account_id}: {e.message}")
            return {"currency": "USD", "timezone_name": "UTC"} # Fallback

    async def fetch_full_account_data(self, ad_account_id: str, access_token: str, campaign_ids: List[str] = None) -> Dict[str, List[Dict[str, Any]]]:
        log.info(f"--- SERVICE: Starting full data sync for {ad_account_id} ---")

        # =========================================================================
        # 🟢 START: PASTE THIS BYPASS BLOCK HERE
        # =========================================================================
        if str(ad_account_id) in ["3", "act_graph_u3", "act_dummy_1234567890"]:
            print(f"⚡ [BYPASS] Dummy Account {ad_account_id} detected. Returning Mock IDs.")
            
            # These IDs (Campaign 3, AdSets 2 & 3) MUST match what is in your SQL Database.
            # This tells the backend: "Don't call Meta. Use these existing DB rows."
            return {
                "account_details": {"currency": "USD", "timezone_name": "UTC"},
                "campaigns": [
                    {"id": 3, "name": "Dummy Awareness Campaign - U3", "status": "ACTIVE"}
                ],
                "ad_sets": [  # Note: Key matches your return dict below ("ad_sets")
                    {"id": 2, "campaign_id": 3, "name": "U3 Awareness Ad Set - 1", "status": "ACTIVE"},
                    {"id": 3, "campaign_id": 3, "name": "U3 Awareness Ad Set - 2", "status": "ACTIVE"}
                ],
                "ads": [], 
                "creatives": [], 
                "insights": {},      # Campaign Graph Data (Will read from DB)
                "adset_insights": {}, # Ad Set Graph Data (Will read from DB)
                "ad_insights": {}     # Ad Graph Data (Will read from DB)
            }
        # =========================================================================
        # 🔴 END: BYPASS BLOCK
        # =========================================================================

        try:
            # 0. Get Account Details (Currency/Timezone)
            account_details = await self.get_ad_account_details(ad_account_id, access_token)

            # 1. Get Campaigns
            campaigns = await self.get_ad_campaigns(ad_account_id, access_token, campaign_ids=campaign_ids)
            # ... rest of your existing code ...
            if not campaigns:
                log.warning(f"No campaigns found for {ad_account_id}.")
                return {"campaigns": [], "ad_sets": [], "ads": [], "creatives": [], "insights": {}}
            
            campaign_ids = [c['id'] for c in campaigns]
            
            # 2. Get Ad Sets
            ad_sets = await self.get_ad_sets_for_campaigns(ad_account_id, access_token, campaign_ids)
            ad_set_ids = [a['id'] for a in ad_sets]
            if not ad_sets:
                log.warning(f"No ad sets found for {ad_account_id}.")
                return {"campaigns": campaigns, "ad_sets": [], "ads": [], "creatives": [], "insights": {}}

            # 3. Get Ads
            ads = await self.get_ads_for_ad_sets(ad_account_id, access_token, ad_set_ids)
            creative_ids = list(set([ad['creative']['id'] for ad in ads if 'creative' in ad]))
            # ✅ FIX: Extract ad IDs for ad-level insights
            ad_ids = [ad["id"] for ad in ads if "id" in ad]
            log.info(f"Total ads found: {len(ad_ids)}")


            if not ads:
                log.warning(f"No ads found for {ad_account_id}.")
                return {"campaigns": campaigns, "ad_sets": ad_sets, "ads": [], "creatives": [], "insights": {}}

            # 4. Get Creatives
            creatives = await self.get_creatives_for_ads(access_token, creative_ids)
            
            # === THIS IS THE FIX ===
            # 5. Get Daily Insights (in parallel)
            log.info(f"Fetching daily insights for {len(campaign_ids)} campaigns...")
            # --------------------------------------------------
            # 6. Get Ad Set Daily Insights (NEW)
            # --------------------------------------------------
            log.info(f"Fetching daily insights for {len(ad_set_ids)} ad sets...")

            adset_insights = await self.get_adset_daily_insights(
                ad_account_id,
                access_token,
                ad_set_ids
            )
            
            # --------------------------------------------------
            # 7. Get Ad Daily Insights (NEW)
            # --------------------------------------------------
            log.info(f"Fetching daily insights for {len(ad_ids)} ads...")

            ad_insights = await self.get_ad_daily_insights(
                ad_account_id,
                access_token,
                ad_ids
            )

            insight_tasks = [
                self.get_campaign_daily_insights(cid, access_token) 
                for cid in campaign_ids
            ]
            insights_results = await asyncio.gather(*insight_tasks, return_exceptions=True)

            insights_map = {}
            for i, result in enumerate(insights_results):
                campaign_id = campaign_ids[i]
                if isinstance(result, list):
                    insights_map[campaign_id] = result
                else:
                    log.warning(f"Failed to get insights for {campaign_id}: {result}")
                    insights_map[campaign_id] = []
            # === END OF FIX ===

            # --------------------------------------------------
            # 8. Get Audience Demographics (age, gender, geo, device, platform)
            # --------------------------------------------------
            log.info(f"Fetching audience demographics for campaigns/adsets/ads...")
            try:
                audience_demographics = await self.fetch_audience_demographics(
                    ad_account_id,
                    access_token,
                    campaign_ids=[str(c) for c in campaign_ids],
                    adset_ids=[str(s) for s in ad_set_ids],
                    ad_ids=[str(a) for a in ad_ids],
                )
            except Exception as e:
                log.warning(f"[DEMOGRAPHICS] Failed to fetch demographics: {e}")
                audience_demographics = {"campaign": {}, "adset": {}, "ad": {}}
            
            log.info(f"Full sync complete for {ad_account_id}.")
            return {
                "account_details": account_details,
                "campaigns": campaigns,
                "ad_sets": ad_sets,
                "ads": ads,
                "creatives": creatives,
                "insights": insights_map, # <-- Return the insights map
                "adset_insights": adset_insights,
                "ad_insights": ad_insights, # ✅ NEW
                "audience_demographics": audience_demographics,  # ✅ NEW: demographics breakdown
            }

            
        except MetaAPIError as e:
            log.critical(f"CRITICAL API Failure during sync for account {ad_account_id}: {e}")
            raise e
        except Exception as e:
            log.error(f"UNEXPECTED Error during sync for account {ad_account_id}: {e}", exc_info=True)
            raise e
        
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # BUDGET TRACKING & ALERTS
    # ------------------------------------------------------------------

    # --- Meta account_status codes ---
    _ACCOUNT_STATUS_MAP = {
        1: "Active",
        2: "Disabled",
        3: "Unsettled",
        7: "Pending Review",
        8: "Pending Closure",
        9: "In Grace Period",
        100: "Pending Settlement",
        101: "Temporarily Unavailable",
        201: "Any Closed",
    }

    # --- Meta disable_reason codes ---
    _DISABLE_REASON_MAP = {
        0: "None",
        1: "Ads Policy Violation",
        2: "Suspicious Payment Activity",
        3: "Unused Reseller Account",
        4: "Gray Account",
        5: "Idle Account",
        6: "Duplicate Payment Account",
        7: "No Longer Working With Agent",
        8: "Unused Account with Zero Spend",
        9: "Unused China-Based Account",
    }

    # --- Currency offset map (smallest unit → main unit) ---
    # Most currencies: 100 (cents). Zero-decimal: 1. Three-decimal: 1000.
    _ZERO_DECIMAL_CURRENCIES = {
        "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW",
        "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF",
    }
    _THREE_DECIMAL_CURRENCIES = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}

    @classmethod
    def _get_currency_offset(cls, currency_code: str) -> int:
        """Return how many smallest units = 1 main unit for a given currency."""
        code = (currency_code or "USD").upper()
        if code in cls._ZERO_DECIMAL_CURRENCIES:
            return 1
        if code in cls._THREE_DECIMAL_CURRENCIES:
            return 1000
        return 100  # Default for USD, INR, EUR, GBP, etc.

    async def get_account_budget_info(
        self,
        ad_account_id: str,
        access_token: str,
    ) -> Dict[str, Any]:
        """
        Fetch account-level budget / spend / balance / currency from Meta.
        Meta returns monetary values in the currency's smallest unit.
        We use a currency offset lookup to convert to the main unit.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
        fields = (
            "name,currency,spend_cap,amount_spent,balance,"
            "account_status,disable_reason,funding_source_details"
        )
        try:
            raw = await self._robust_request(
                "GET", acct, access_token,
                params={"fields": fields}
            )
        except Exception as e:
            log.warning(f"[BUDGET] Failed to fetch budget info for {acct}: {e}")
            return {}

        currency = raw.get("currency", "USD")
        offset = self._get_currency_offset(currency)

        def _to_main_unit(val) -> Optional[float]:
            """Convert smallest-unit string to main currency float."""
            if val is None or val == "":
                return None
            try:
                return round(float(val) / offset, 2)
            except (ValueError, TypeError):
                return None

        spend_cap = _to_main_unit(raw.get("spend_cap"))
        amount_spent = _to_main_unit(raw.get("amount_spent")) or 0.0
        balance = _to_main_unit(raw.get("balance")) or 0.0

        # budget_remaining = spend_cap - amount_spent (None if no spend cap)
        budget_remaining = None
        if spend_cap is not None and spend_cap > 0:
            budget_remaining = round(spend_cap - amount_spent, 2)

        account_status_code = raw.get("account_status", 0)
        disable_reason_code = raw.get("disable_reason", 0)

        return {
            "account_name": raw.get("name", ""),
            "currency": currency,
            "currency_offset": offset,
            "spend_cap": spend_cap,
            "amount_spent": amount_spent,
            "budget_remaining": budget_remaining,
            "balance": balance,
            "account_status": self._ACCOUNT_STATUS_MAP.get(account_status_code, f"Unknown ({account_status_code})"),
            "account_status_code": account_status_code,
            "disable_reason": self._DISABLE_REASON_MAP.get(disable_reason_code, f"Unknown ({disable_reason_code})"),
            "funding_source_details": raw.get("funding_source_details"),
        }

    async def get_campaign_budget_info(
        self,
        ad_account_id: str,
        access_token: str,
        currency_offset: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Fetch all campaigns with their budget configuration and total spend,
        including nested Ad Set-level budget and spend data.
        """
        acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"

        # Step 1: Fetch campaigns with budget fields + nested adsets
        campaign_fields = (
            "id,name,status,daily_budget,lifetime_budget,budget_remaining,"
            "adsets{id,name,status,daily_budget,lifetime_budget,budget_remaining}"
        )
        try:
            campaigns_raw = await self._robust_request(
                "GET", f"{acct}/campaigns", access_token,
                params={"fields": campaign_fields, "limit": 200}
            )
        except Exception as e:
            log.warning(f"[BUDGET] Failed to fetch campaigns for {acct}: {e}")
            return []

        campaigns = campaigns_raw.get("data", [])
        if not campaigns:
            return []

        # Step 2: Fetch spend per adset using account-level insights endpoint
        try:
            insights_raw = await self._robust_request(
                "GET", f"{acct}/insights", access_token,
                params={
                    "fields": "campaign_id,adset_id,spend",
                    "level": "adset",
                    "date_preset": "maximum",
                    "limit": 1000,
                }
            )
            insights_data = insights_raw.get("data", [])
        except Exception as e:
            log.warning(f"[BUDGET] Failed to fetch campaign/adset insights for {acct}: {e}")
            insights_data = []

        # Map adset_id -> spend and campaign_id -> spend
        campaign_spend_map: Dict[str, float] = {}
        adset_spend_map: Dict[str, float] = {}
        
        for row in insights_data:
            cid = row.get("campaign_id")
            aid = row.get("adset_id")
            spend = float(row.get("spend", 0))
            
            if aid:
                adset_spend_map[aid] = spend
            if cid:
                campaign_spend_map[cid] = campaign_spend_map.get(cid, 0.0) + spend

        offset = currency_offset

        def _to_main_unit(val) -> Optional[float]:
            """Convert smallest-unit string to main currency float."""
            if val is None or val == "":
                return None
            try:
                return round(float(val) / offset, 2)
            except (ValueError, TypeError):
                return None

        result = []
        for c in campaigns:
            cid = c.get("id")
            daily_budget = _to_main_unit(c.get("daily_budget"))
            lifetime_budget = _to_main_unit(c.get("lifetime_budget"))
            budget_remaining = _to_main_unit(c.get("budget_remaining"))
            amount_spent = campaign_spend_map.get(cid, 0.0)

            adsets_data = c.get("adsets", {}).get("data", [])
            parsed_adsets = []
            for a in adsets_data:
                aid = a.get("id")
                parsed_adsets.append({
                    "fb_adset_id": aid,
                    "name": a.get("name", ""),
                    "status": a.get("status", "UNKNOWN"),
                    "daily_budget": _to_main_unit(a.get("daily_budget")),
                    "lifetime_budget": _to_main_unit(a.get("lifetime_budget")),
                    "budget_remaining": _to_main_unit(a.get("budget_remaining")),
                    "amount_spent": adset_spend_map.get(aid, 0.0),
                })

            result.append({
                "fb_campaign_id": cid,
                "name": c.get("name", ""),
                "status": c.get("status", "UNKNOWN"),
                "daily_budget": daily_budget,
                "lifetime_budget": lifetime_budget,
                "budget_remaining": budget_remaining,
                "amount_spent": amount_spent,
                "adsets": parsed_adsets,
            })

        return result

    def get_account_alerts(
        self,
        account_info: Dict[str, Any],
        campaigns: List[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        """
        Generate budget/payment/status alerts based on account and campaign data.
        This is a pure computation method (no API calls).
        """
        alerts: List[Dict[str, str]] = []

        # 1. Account disabled
        status_code = account_info.get("account_status_code", 1)
        if status_code != 1:
            status_label = account_info.get("account_status", "Unknown")
            disable_reason = account_info.get("disable_reason", "None")
            severity = "critical" if status_code == 2 else "warning"
            msg = f"Ad account is {status_label}."
            if disable_reason and disable_reason != "None":
                msg += f" Reason: {disable_reason}."
            alerts.append({
                "alert_type": "account_disabled",
                "severity": severity,
                "message": msg,
            })

        # 2. Empty budget — spend cap reached
        budget_remaining = account_info.get("budget_remaining")
        if budget_remaining is not None and budget_remaining <= 0:
            alerts.append({
                "alert_type": "empty_budget",
                "severity": "critical",
                "message": (
                    f"Account spend cap has been reached. "
                    f"Total spent: {account_info.get('currency', '')} "
                    f"{account_info.get('amount_spent', 0):,.2f}. "
                    f"Increase the spend cap to resume ads."
                ),
            })
        elif budget_remaining is not None and budget_remaining < (account_info.get("spend_cap", 0) or 1) * 0.1:
            alerts.append({
                "alert_type": "low_budget",
                "severity": "warning",
                "message": (
                    f"Account budget is running low. Only "
                    f"{account_info.get('currency', '')} {budget_remaining:,.2f} remaining."
                ),
            })

        # 3. Payment failure — negative or zero balance on postpaid accounts
        balance = account_info.get("balance", 0)
        if balance is not None and balance < 0:
            alerts.append({
                "alert_type": "payment_failure",
                "severity": "critical",
                "message": (
                    f"Account has an outstanding balance of "
                    f"{account_info.get('currency', '')} {abs(balance):,.2f}. "
                    f"Ads may be paused until payment is resolved."
                ),
            })

        # 4. Funding source issues
        funding = account_info.get("funding_source_details")
        if funding and isinstance(funding, dict):
            display_string = funding.get("display_string", "")
            if not display_string:
                alerts.append({
                    "alert_type": "payment_failure",
                    "severity": "warning",
                    "message": "No valid payment method found on the ad account.",
                })

        # 5. Active campaigns with exhausted budget
        for c in campaigns:
            if c.get("status") == "ACTIVE":
                c_remaining = c.get("budget_remaining")
                if c_remaining is not None and c_remaining <= 0:
                    alerts.append({
                        "alert_type": "campaign_budget_exhausted",
                        "severity": "warning",
                        "message": (
                            f"Campaign \"{c.get('name', c.get('fb_campaign_id'))}\" "
                            f"has exhausted its budget."
                        ),
                    })

        return alerts

    # In services/meta_api.py inside class MetaAdsService:

    async def get_realtime_campaign_insight(self, campaign_id: str, access_token: str) -> dict:
        """
        Fetches ONLY today's insights for a single campaign.
        Used for the 5-minute live refresh.
        """
        # If no specific token provided, use the default from env/config
        
        fields = "spend,impressions,clicks,reach,actions,action_values,cpc,ctr,frequency,cpm"
        
        # KEY PART: date_preset='today' ensures we only get the live daily stats
        url = f"{BASE_URL}/{API_VERSION}/{campaign_id}/insights"
        params = {
            "fields": fields,
            "date_preset": "today",
            "level": "campaign",
            "access_token": access_token
        }

        try:
            response = await self.client.get(url, params=params)
            response.raise_for_status()
            data = response.json().get("data", [])
            
            if not data:
                return {}
            
            # Return the first (and only) row
            return data[0]
            
        except Exception as e:
            log.error(f"Failed to fetch realtime insight for {campaign_id}: {str(e)}")
            return {}