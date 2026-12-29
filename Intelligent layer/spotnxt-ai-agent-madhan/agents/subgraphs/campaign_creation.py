# agents/subgraphs/campaign_creation.py
"""
Campaign Creation Agent Subgraph — Full Funnel Edition

Multi-step conversational flow to gather campaign parameters:

  START
    ↓
  detect_intent   — product URL or business goal?
    ↓
  gather_params   — audience → budget → location → creative pref → pixel_id
    ↓
  build_audiences — if pixel_id provided, create Warm + Hot Meta custom audiences
    ↓
  generate_brief  — call campaign_generator → full Cold/Warm/Hot funnel
    ↓
  show_preview    — show funnel breakdown in chat; sidebar handles publish

State steps:
  ask_product_or_goal → ask_audience → ask_budget → ask_duration
  → ask_location → ask_creative → ask_pixel → generating → ready
"""

import logging
from typing import Any, Dict

from agents.state import AgentState
from agents.utils import get_currency_symbol
from services.meta.campaign_generator import (
    generate_campaign_from_goal,
    generate_campaign_from_url,
    generate_campaign_from_document,
)

log = logging.getLogger("agent.campaign_creation")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user_message(state: AgentState) -> str:
    messages = state.get("messages", [])
    if not messages:
        return ""
    last = messages[-1]
    return (last.content if hasattr(last, "content") else str(last)).strip()


def _extract_url(text: str) -> str:
    import re
    match = re.search(r"https?://\S+", text)
    return match.group(0) if match else ""


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

async def campaign_creation_node(state: AgentState) -> Dict[str, Any]:
    """
    Main node for the campaign creation flow.
    Reads current step and advances the conversation.
    """
    user_text = _user_message(state)
    step       = state.get("campaign_creation_step") or "ask_product_or_goal"
    params     = dict(state.get("pending_campaign_params") or {})

    # --- NEW: Document-Seeded Campaign Flow ---
    # If we have a document ID and intelligence, we skip the Q&A loop.
    doc_id = state.get("uploaded_document_id")
    # Only jump if we are in ask_product_or_goal step (entry point)
    if doc_id and step == "ask_product_or_goal" and state.get("document_verified_by_user"):
        log.info(f"[CAMPAIGN CREATION] Jumping to generation for document {doc_id}")
        # We'll reuse the logic in 'ask_pixel' but tailored for documents
        # For documents, we prefer to just start the generation directly if params are enough
        # or we can set step to 'ask_pixel' to allow one final step.
        # But let's check if we have enough info.
        
        # Start the generation flow directly
        return await _handle_document_generation(state, params, doc_id)

    # -------------------------------------------------------------------
    # Step 0 — Product URL or Business Goal
    # -------------------------------------------------------------------
    platform = state.get("platform", "meta")
    platform_name = "Meta" if platform == "meta" else "Google"
    
    if step == "ask_product_or_goal":
        url = _extract_url(user_text)
        if url:
            params["product_url"] = url
            next_step = "ask_audience"
            reply = (
                f"✅ Got your product link: `{url}`\n\n"
                f"Who is your **target audience** on {platform_name}? *(e.g. women 25–40 interested in fitness)*"
            )
        elif len(user_text) > 10:
            params["business_goal"] = user_text
            next_step = "ask_audience"
            reply = (
                f"✅ Got it: *\"{user_text}\"*\n\n"
                f"Who is your **target audience** on {platform_name}? *(e.g. startup founders in India)*"
            )
        else:
            next_step = "ask_product_or_goal"
            reply = (
                f"🚀 **Campaign Creation Mode** — I'll build a full-funnel {platform_name} Ads campaign!\n\n"
                "To get started, share one of:\n"
                "- 🔗 **Product link** — I'll scrape it and build audience segments\n"
                "- 🎯 **Business goal** — e.g. *'Get more leads for my gym in Chennai'*"
            )
        return {
            "campaign_creation_mode":  True,
            "campaign_creation_step":  next_step,
            "pending_campaign_params": params,
            "messages": [{"role": "assistant", "content": reply}],
        }

    # -------------------------------------------------------------------
    # Step 1 — Target audience hint
    # -------------------------------------------------------------------
    if step == "ask_audience":
        params["target_audience"] = user_text or "general audience"
        currency_code = state.get("ad_account_currency", "USD")
        symbol = get_currency_symbol(currency_code)
        
        return {
            "campaign_creation_step":  "ask_budget",
            "pending_campaign_params": params,
            "messages": [{
                "role": "assistant",
                "content": (
                    f"✅ Audience: *{params['target_audience']}*\n\n"
                    f"What is your **overall budget** for this campaign in {currency_code}? *(e.g. `200` for {symbol}200 total)*\n"
                    "I will automatically calculate the best duration and split this across COLD / WARM / HOT ad sets."
                ),
            }],
        }

    # -------------------------------------------------------------------
    # Step 2 — Budget
    # -------------------------------------------------------------------
    if step == "ask_budget":
        import re
        budget_match = re.search(r"\d+(\.\d+)?", user_text)
        params["total_budget"] = float(budget_match.group()) if budget_match else 20.0
        
        currency_code = state.get("ad_account_currency", "USD")
        symbol = get_currency_symbol(currency_code)
        return {
            "campaign_creation_step":  "ask_duration",
            "pending_campaign_params": params,
            "messages": [{
                "role": "assistant",
                "content": (
                    f"✅ Overall Budget: **{symbol}{params['total_budget']}**\n\n"
                    "How many **days** should the campaign run? *(e.g. `14` days)*\n"
                    "Type **`skip`** to let the AI suggest an optimal duration."
                ),
            }],
        }

    # -------------------------------------------------------------------
    # Step 2.1 — Duration (Optional)
    # -------------------------------------------------------------------
    if step == "ask_duration":
        import re
        duration_text = user_text.lower().strip()
        duration_match = re.search(r"\d+", user_text)
        
        if duration_match and "skip" not in duration_text:
            params["campaign_duration"] = int(duration_match.group())
            feedback = f"✅ Duration: **{params['campaign_duration']} days**"
        else:
            params["campaign_duration"] = None
            feedback = "✅ Duration: **AI Suggested (Default)**"

        return {
            "campaign_creation_step":  "ask_location",
            "pending_campaign_params": params,
            "messages": [{
                "role": "assistant",
                "content": (
                    f"{feedback}\n\n"
                    "Where should the ad run?\n"
                    "*(e.g. `India`, `US`, `UK` — or type `All` for global)*"
                ),
            }],
        }

    # -------------------------------------------------------------------
    # Step 3 — Location
    # -------------------------------------------------------------------
    if step == "ask_location":
        COUNTRY_CODES = {
            "india": "IN", "us": "US", "usa": "US", "uk": "GB",
            "australia": "AU", "canada": "CA", "singapore": "SG",
            "uae": "AE", "germany": "DE", "france": "FR", "all": "ALL",
        }
        loc_raw  = user_text.lower().strip()
        loc_code = COUNTRY_CODES.get(loc_raw, loc_raw.upper()[:2] if len(loc_raw) >= 2 else "IN")
        params["location"] = loc_code
        return {
            "campaign_creation_step":  "ask_creative",
            "pending_campaign_params": params,
            "messages": [{
                "role": "assistant",
                "content": (
                    f"✅ Location: **{loc_code}**\n\n"
                    "What type of creative do you prefer?\n"
                    "- 🖼️ Image ad\n- 🎬 Video ad\n- 🎠 Carousel ad"
                ),
            }],
        }

    # -------------------------------------------------------------------
    # Step 4 — Creative preference
    # -------------------------------------------------------------------
    if step == "ask_creative":
        params["creative_preference"] = user_text or "image ad"
        
        if platform == "meta":
            pixel_text = (
                "Do you have a **Meta Pixel ID**? *(found in Meta Events Manager → Pixels)*\n\n"
                "With a Pixel I can build:\n"
                "- 🌡️ **WARM** — Website visitors & engagement retargeting\n"
                "- 🔥 **HOT** — Add-to-cart & checkout abandoners\n\n"
                "Share your Pixel ID, or type **`skip`** to use Cold audiences only."
            )
        else:
            pixel_text = (
                "Do you have a **Google Tag ID** (AW-XXXX)? *(found in Google Ads → Tools & Settings → Google Tag)*\n\n"
                "With a Tag I can build:\n"
                "- 🌡️ **Retargeting** — Website visitors & abandoners\n\n"
                "Share your Tag ID, or type **`skip`** to use cold targeting only."
            )
            
        return {
            "campaign_creation_step":  "ask_pixel",
            "pending_campaign_params": params,
            "messages": [{
                "role": "assistant",
                "content": (
                    f"✅ Creative: **{params['creative_preference']}**\n\n"
                    "🔥 **Optional — unlock advanced audiences:**\n\n"
                    f"{pixel_text}"
                ),
            }],
        }

    # -------------------------------------------------------------------
    # Step 5 — Pixel ID (optional) → Generate
    # -------------------------------------------------------------------
    if step == "ask_pixel":
        pixel_raw = user_text.strip()
        if pixel_raw.lower() not in ("skip", "no", "none", ""):
            params["pixel_id"] = pixel_raw
        else:
            params["pixel_id"] = ""

        has_pixel = bool(params.get("pixel_id"))
        log.info(f"[CAMPAIGN CREATION] Generating full-funnel campaign | pixel={bool(has_pixel)}")

        try:
            # Build custom audiences if pixel is provided
            warm_audiences: Dict[str, Any] = {}
            hot_audiences:  Dict[str, Any] = {}

            if has_pixel and platform == "meta":
                try:
                    from services.meta.audience_builder import AudienceBuilder
                    from services.meta.meta_api import MetaAdsService

                    meta    = MetaAdsService()
                    builder = AudienceBuilder(meta)
                    ad_account_id = params.get("ad_account_id", "")
                    access_token  = params.get("access_token", "")
                    page_id       = params.get("page_id", "")

                    if ad_account_id and access_token:
                        audience_result = await builder.build_funnel_audiences(
                            ad_account_id=ad_account_id,
                            access_token=access_token,
                            pixel_id=params["pixel_id"],
                            page_id=page_id,
                        )
                        warm_audiences = {
                            "website_visitors": audience_result.get("website_visitors", {}),
                            "engagement":       audience_result.get("engagement", {}),
                        }
                        hot_audiences = {
                            "add_to_cart": audience_result.get("add_to_cart", {}),
                            "checkout":    audience_result.get("checkout", {}),
                        }
                        log.info(f"[CAMPAIGN CREATION] Custom audiences built: {list(audience_result.keys())}")
                    else:
                        log.warning("[CAMPAIGN CREATION] No ad_account_id/access_token in params — skipping audience build")
                except Exception as e:
                    log.warning(f"[CAMPAIGN CREATION] Audience build failed (non-blocking): {e}")
            elif has_pixel and platform == "google":
                log.info("[CAMPAIGN CREATION] Google Tag provided. Retargeting audience segments will be added to the payload.")
                # We can mock warm/hot audiences for Google
                warm_audiences = {"website_visitors": {"id": "google_retargeting_list_placeholder"}}
                hot_audiences = {}

            # Generate campaign
            duration = params.get("campaign_duration")
            if params.get("product_url"):
                generated = await generate_campaign_from_url(
                    product_url=params["product_url"],
                    audience=params.get("target_audience", "general audience"),
                    total_budget=float(params.get("total_budget", 20.0)),
                    location=params.get("location", "IN"),
                    creative_preference=params.get("creative_preference", "image ad"),
                    pixel_id=params.get("pixel_id", ""),
                    warm_audiences=warm_audiences,
                    hot_audiences=hot_audiences,
                    currency_code=state.get("ad_account_currency", "USD"),
                    duration_days=duration,
                )
            else:
                generated = await generate_campaign_from_goal(
                    business_goal=params.get("business_goal", "grow my business"),
                    audience=params.get("target_audience", "general audience"),
                    total_budget=float(params.get("total_budget", 20.0)),
                    location=params.get("location", "IN"),
                    creative_preference=params.get("creative_preference", "image ad"),
                    pixel_id=params.get("pixel_id", ""),
                    warm_audiences=warm_audiences,
                    hot_audiences=hot_audiences,
                    currency_code=state.get("ad_account_currency", "USD"),
                    duration_days=duration,
                )

            # Build chat preview with funnel breakdown
            ad_sets    = generated.get("ad_sets", [])
            funnel_avail = generated.get("funnel_available", {})
            ai_rec     = generated.get("ai_recommendation", {})
            rec_index  = ai_rec.get("best_adset_index", 0)
            rec_reason = ai_rec.get("reason", "")

            stage_summary = []
            for s in ad_sets:
                emoji = stage_emoji.get(s.get("funnel_stage", "COLD"), "📌")
                stage = s.get("funnel_stage", "COLD")
                label = s.get("strategy_label", s.get("adset_name", ""))
                budget = f"{symbol}{s.get('daily_budget', 0) / 100:.2f}/day"
                
                ads_info = []
                for a in s.get("ads", [])[:2]: # Show first 2 ads as examples
                    headline = a.get("ad_copy", {}).get("headline", "N/A")
                    angle = a.get("copy_angle", "General")
                    ads_info.append(f"    - ✍️ **{angle}**: \"{headline}\"")
                
                ad_list_str = "\n".join(ads_info)
                stage_summary.append(
                    f"{emoji} **[{stage}]** {label} — {budget}\n{ad_list_str}"
                )

            adset_lines = "\n\n".join(stage_summary)

            reply = (
                f"✅ **Full-Funnel Campaign Generated!**\n\n"
                f"📌 **{generated.get('campaign_name', 'N/A')}**\n"
                f"🎯 Objective: `{generated.get('objective', 'N/A')}`\n"
                f"⏳ Duration: **{generated.get('suggested_duration_days', 10)} days**\n"
                f"💰 Total Budget: **{symbol}{params.get('total_budget', 0):.2f}**\n"
                f"{funnel_note}\n\n"
                f"**{len(ad_sets)} Ad Sets created:**\n\n"
                f"{adset_lines}\n\n"
                f"🤖 **AI Best Bet:** *{rec_adset.get('strategy_label', f'Ad Set {rec_index+1}')}* — {rec_reason}\n\n"
                f"Review all variants in the **right sidebar** — edit any field before publishing.\n"
                f"When ready, click **Accept & Publish** 🚀"
            )

            return {
                "campaign_creation_step":  "ready",
                "pending_campaign_params": params,
                "generated_campaign":      generated,
                "campaign_creation_mode":  False,
                "messages": [{"role": "assistant", "content": reply}],
            }

        except Exception as e:
            log.error(f"[CAMPAIGN CREATION] Generation failed: {e}")
            return {
                "campaign_creation_step":  "ask_pixel",
                "pending_campaign_params": params,
                "messages": [{
                    "role": "assistant",
                    "content": (
                        "❌ Oops, I ran into an issue generating the campaign. "
                        "Please try again or check your product URL."
                    ),
                }],
            }

    # Fallback
    return {
        "messages": [{
            "role": "assistant",
            "content": "Type **'Create Campaign'** to start a new Meta Ads campaign.",
        }],
    }
async def _handle_document_generation(state: AgentState, params: Dict[str, Any], doc_id: int) -> Dict[str, Any]:
    """Helper to handle the jump-start from a document."""
    # We essentially mock the 'ask_pixel' terminal step
    intelligence = state.get("document_understanding", {})
    raw_text = state.get("uploaded_document_text", "")
    
    # Extract duration if present in intelligence or params
    duration = params.get("campaign_duration") or intelligence.get("extracted_data", {}).get("duration_days")
    
    try:
        generated = await generate_campaign_from_document(
            doc_id=doc_id,
            intelligence=intelligence,
            raw_text=raw_text,
            audience=params.get("target_audience", "general audience"),
            total_budget=float(params.get("total_budget", 100.0)),
            location=params.get("location", "IN"),
            creative_preference=params.get("creative_preference", "image ad"),
            pixel_id=params.get("pixel_id", ""),
            currency_code=state.get("ad_account_currency", "USD"),
            duration_days=int(duration) if duration else None,
            # We can pass add-ons if needed
            warm_audiences={},
            hot_audiences={},
        )

        # Detailed preview UI response
        stage_summary = []
        for s in ad_sets:
            emoji = stage_emoji.get(s.get("funnel_stage", "COLD"), "📌")
            stage = s.get("funnel_stage", "COLD")
            label = s.get("strategy_label", s.get("adset_name", ""))
            budget = f"{symbol}{s.get('daily_budget', 0) / 100:.2f}/day"
            
            ads_info = []
            for a in s.get("ads", [])[:2]: # Show first 2 ads as examples
                headline = a.get("ad_copy", {}).get("headline", "N/A")
                angle = a.get("copy_angle", "General")
                ads_info.append(f"    - ✍️ **{angle}**: \"{headline}\"")
            
            ad_list_str = "\n".join(ads_info)
            stage_summary.append(
                f"{emoji} **[{stage}]** {label} — {budget}\n{ad_list_str}"
            )

        adset_lines = "\n\n".join(stage_summary)

        reply = (
            f"✅ **Campaign Generated from Document!**\n\n"
            f"📌 **{generated.get('campaign_name', 'N/A')}**\n"
            f"🎯 Objective: `{generated.get('objective', 'N/A')}`\n"
            f"⏳ Duration: **{generated.get('suggested_duration_days', 10)} days**\n"
            f"💰 Total Budget: **{symbol}{params.get('total_budget', 0):.2f}**\n\n"
            f"**{len(ad_sets)} Ad Sets created:**\n\n"
            f"{adset_lines}\n\n"
            f"Review all variants in the **right sidebar** — edit any field before publishing.\n"
            f"When ready, click **Accept & Publish** 🚀"
        )

        return {
            "campaign_creation_step":  "ready",
            "pending_campaign_params": params,
            "generated_campaign":      generated,
            "campaign_creation_mode":  False,
            "messages": [{"role": "assistant", "content": reply}],
        }
    except Exception as e:
        log.error(f"[CAMPAIGN CREATION] Document generation failed: {e}")
        return {
            "messages": [{"role": "assistant", "content": "❌ Sorry, I failed to generate a campaign from the document. Please try again or provide details manually."}],
        }
