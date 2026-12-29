# Landing Page Consistency Validator - Walkthrough

This document outlines the changes made to implement the Landing Page Consistency Validator and how to verify them.

## Changes Implemented

### 1. Data Fetching
- **Modified `services/meta_api.py`**: Updated to fetch `link_url`, `call_to_action_type`, `object_story_spec`.
    - *Note: `child_attachments` was removed from top-level fields to prevent API errors, but is accessed via `object_story_spec`.*
- **Modified `meta_ads_creative_fetch.py`**: Added logic to:
    - Extract the landing page URL from `link_url`, `object_story_spec`, and `video_data`.
    - **New**: Check `child_attachments` (carousel cards) for a valid URL if the main one is missing or is a generic `fb.me` link.
    - **New**: Check `caption` (Display Link) as a fallback if the main link is a generic `fb.me` tracking link. This ensures the visible domain (e.g., `spotnxt.com`) is used.
    - Added deep debug logging to trace URL extraction.

### 2. Core Logic
- **Created `agents/tools/analysis/webscrapping/landing_page_scraper.py`**: A safe and simple scraper that fetches text content from a given URL.
- **Created `agents/tools/analysis/creative_analysis/landing_page_consistency.py`**: The main logic node. It:
    - Takes `website_url` from the creative.
    - Scrapes the page.
    - Uses Azure OpenAI (LLM) to compare the ad's claims (headline, body, visual text) against the landing page text.
    - Output: `is_consistent` (boolean), `score` (0-100), `issue` (description), `recommendation`.
    - Fails safely if the URL cannot be scraped (e.g., 400/404 errors), preventing false alarms.

### 3. Integration
- **Updated `agents/subgraphs/audit.py`**: Inserted the new node into the audit workflow:
    `analyze_visuals` -> `landing_page_consistency` -> `score_creatives`.
- **Updated `agents/tools/analysis/general_analysis/insights_generator.py`**: detailed logic to check for consistency issues and flag them as "Critical Fix Needed" in the final report.

## How to Verify

### Manual Test Script
We created a standalone script to verify the logic without needing a full ad account audit.

**File**: `tests/test_landing_page_consistency_manual.py`

**To Run:**
```bash
python tests/test_landing_page_consistency_manual.py
```

**What it does:**
1. Creates a mock "Ad State" with two ads:
    - **Ad 1 (Mismatch)**: Claims "50% Off" but points to `example.com` (which likely doesn't have that offer).
    - **Ad 2 (Consistent)**: Claims "Python" and points to `python.org`.
2. Runs the consensus node.
3. Prints the audit results.

**Expected Output:**
- Ad 1 should show **❌ MISMATCH FOUND**.
- Ad 2 should show **✅ CONSISTENT**.

### Full System Test
1. Ensure your `.env` has valid Meta Ads credentials and Azure OpenAI keys.
2. Run the main agent and trigger an audit: "Audit my ads".
3. Check the logs for `🔍 [URL DEBUG]` to see how the system finds your `spotnxt.com` link.
