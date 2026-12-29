# 🚀 SpotNXT AI Agent: Frontend Implementation Guide

---

## 🗺️ The Big Picture: User Flow

From the user's perspective, the flow should feel like a doctor diagnosing a patient and prescribing medicine.

1. **The Checkup (Audit):** The user selects a campaign. The frontend fetches the `audit_report`. This report contains a `diagnosis` with a list of `auto_fixes`.
2. **The Prescription (Review):** The UI displays the suggested fixes to the user (e.g., "Pause this ad", "Increase budget", "Swap this creative"). The user selects which fixes they want to apply using checkboxes.
3. **The Pharmacy (Preview & Apply):** 
    - The frontend sends the user's selected fixes to the `/preview` API to get a grouped summary of changes.
    - When the user clicks "Apply", the frontend sends those same fixes to the `/apply` API, which executes the standard parameter changes (budgets, pausing) instantly on Meta.
4. **The Surgery (Autonomous Creative Swap):** If the user wants the AI to *completely handle* writing new ad copy, generating new images, and swapping out bad ads, they click the "Run Autonomous Agent" button, triggering the `/autonomous` API.

---

## 📡 Core API Endpoints

All endpoints are `POST` requests and accept JSON bodies.

### 1. Preview Selected Fixes
**Endpoint:** `POST /api/auto-fix/preview`

**When to use:** When the user selects a few checkboxes from the audit report and wants to see a summary of what will change *before* actually applying it.

**Request Body:**
```json
{
    "user_id": 11,
    "ad_account_id": "act_953718530909814",
    "campaign_id": "120243888644440705",
    "fix_ids": [0, 2], 
    "audit_report": { ... } // Pass the FULL audit report JSON you received earlier
}
```
*Note: Passing the `audit_report` is crucial. It allows the backend to work instantly (stateless caching) without re-fetching data from Meta.*

**Response (What the UI should render):**
```json
{
    "status": "success",
    "fix_plan": {
        "campaign_fixes": [],
        "adset_fixes": [],
        "ad_fixes": [
            {
                "entity_id": "120243888644430705",
                "entity_name": "vdm 360 video",
                "fix_type": "creative_swap",
                "updates": { "status": "PAUSED" },
                "reason": "Create new version with bold headline..."
            }
        ],
        "total_fixes": 1,
        "estimated_impact": "Fixing 1 critical issue(s) could significantly improve performance"
    }
}
```

---

### 2. Apply Selected Fixes
**Endpoint:** `POST /api/auto-fix/apply`

**When to use:** When the user clicks the final "Apply Fixes" button. This physically changes the parameters (budgets, targeting, ad status) on Facebook Meta.

**Request Body:** *(Identical to Preview)*
```json
{
    "user_id": 11,
    "ad_account_id": "act_953718530909814",
    "campaign_id": "120243888644440705",
    "fix_ids": [0, 2],
    "audit_report": { ... } 
}
```

**Response (What the UI should render):**
A success report indicating exactly what was changed on Meta.
```json
{
    "status": "success",
    "applied": {
        "status": "success",
        "total_applied": 1,
        "total_failed": 0,
        "results": [
            {
                "entity_type": "ad",
                "entity_name": "vdm 360 video",
                "status": "success",
                "applied": { "status": "PAUSED" },
                "reason": "Create new version with bold headline..."
            }
        ]
    }
}
```

---

### 3. The Autonomous "Magic Button" (Full Creative Swap)
**Endpoint:** `POST /api/auto-fix/autonomous`

**When to use:** This is the flagship AI feature. Use this when the user wants the AI Agent to completely take over. It pauses bad ads, writes new highly-optimized ad copy using LLMs, generates brand new images via Gemini, and publishes them as new replacement ads inside Meta.

*Unlike `/apply`, this endpoint fetches fresh data from Meta and does heavy AI lifting. It might take 10-30 seconds to respond. Show a cool loading animation (e.g., "AI is generating new creatives...").*

**Request Body:**
```json
{
    "user_id": 11,
    "ad_account_id": "act_953718530909814",
    "campaign_id": "120243888644440705",
    "audience_hint": "People looking for 32 inch television deals in India" 
}
```
*Note: Provide a simple `audience_hint` from a text box to help the AI write better ad copy.*

**Response (What the UI should render):**
This returns a massive payload. The most important part to show the user is the `creative_replacements` object. You should build a "Before & After" UI card showing the new ad.

```json
{
    "status": "success",
    "creative_replacements": {
        "status": "success",
        "successful_replacements": 1,
        "results": [
            {
                "status": "success",
                "old_ad_paused": true,
                "new_ad": {
                    "ad_name": "[AI-FIX] VDM360_Replacement_Engagement_Boost",
                    "ad_id": "1789982591987552"
                },
                "generated_copy": {
                    "primary_text": "Stop scrolling! Grab this exclusive 32-inch TV offer today.",
                    "headline": "Limited Stock: 32\" TV Offer",
                    "description": "Free Shipping Included",
                    "call_to_action": "LEARN_MORE"
                },
                "fix_explanation": "Added a scroll-stopping hook and clear CTA to improve CTR."
            }
        ]
    }
}
```

---

## 🎨 UI/UX Recommendations for Frontend

1. **The Fix List Checkboxes (`fix_ids`)**: 
   When rendering the `auto_fixes` array from the Audit report, map them to Checkboxes. The value of the checkbox should be the array index (`0`, `1`, `2`). Pass the selected indices into the `fix_ids` array for the Preview/Apply APIs.

2. **Handling "Manual Action Required"**:
   Some fixes in the audit report will have an empty payload (`"payload": {}`). This means the AI cannot programmatically fix it (e.g., "Change landing page loading speed"). You should render these as information-only warnings without checkboxes, or disable their checkboxes.

3. **Autonomous Loader**:
   The `/autonomous` endpoint involves chaining 5 different external API calls (Meta Fetch, LLM Copy, Gemini Image Gen, Meta Image Upload, Meta Ad Creation). **It will be slow.** Build a visually engaging loading screen (e.g., step-by-step progress text) to keep the user engaged while waiting.

4. **Creative Swap Distinctions**:
   If the user uses the standard `/apply` endpoint on a `creative_swap` fix, it will **only pause** the bad ad to save them money. It will *not* generate a replacement ad. To generate replacements, they must use the `/autonomous` endpoint. Make this distinction visually clear in the UI (e.g., "Apply Basic Fixes" vs "Run AI Creative Swap").
