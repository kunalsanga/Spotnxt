

Scenario C — Multi-Platform Architecture
## !
## What Is Scenario C?
Right now our AI agent only works with Meta (Facebook) Ads. Scenario C adds Google Ads
support by creating a "translator layer" — so our existing analysis tools work with data from
any ad platform without being rewritten.
The big idea: Meta and Google send data in different formats. We build a "normalizer" that
translates both into one universal format. Our rules engine, insights generator, and trend analysis
don't care where the data came from — they just work.
New file (build from scratch)Existing file (move to new location)
Existing file (small update needed)
## 1
## Abstraction Layer — The Foundation
These 4 files are the core idea of Scenario C. They define a contract that every ad platform must
follow, and a translator that converts platform-specific data into one universal format.
services/platforms/__init__.py NEW
Package initializer — makes Python treat this folder as an importable module.
~5 lines
services/platforms/base.py NEW
The abstract interface. Defines every method that a platform adapter must implement. Think of it
as a checklist — if you can fill in these methods for any ad platform, it will work with our system.
~150 lines
What's inside base.py: Methods like
fetch_campaigns()
## ,
fetch_ads()
## ,
fetch_insights()
## ,
fetch_creatives()
## ,
create_campaign()
## ,
get_tracking_status()
. Every platform adapter (Meta, Google,
Complete list of every file needed to add Google Ads support
SpotNxt AI Agent • Architecture Plan • March 2026 • Confidential
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html1/11

future TikTok) must implement all of these.
services/platforms/normalizer.py NEW
The data translator. Takes raw data from any platform and converts it into our universal format that
all analysis tools understand.
~300 lines
Example of what the normalizer does:
Meta sends:
{"ad_set_name": "Retargeting", "daily_budget": 500}
Google sends:
{"ad_group_name": "Retargeting", "campaign_budget": 500}
Normalizer outputs:
{"group_name": "Retargeting", "budget": 500, "platform": "google"}
Our analysis tools only ever see the normalized version — they never deal with platform
differences.
services/platforms/factory.py NEW
Platform selector. Given a platform name like "meta" or "google", returns the correct adapter
object. Simple routing logic.
~30 lines
## 2
## Meta Adapter — Move Existing Code
We are not rewriting any Meta code. We're just moving existing files into a cleaner folder structure
and adding a thin wrapper so they follow the interface defined in
base.py
## .
services/platforms/meta/__init__.py
## MOVE
Package initializer for the Meta adapter folder.
~5 lines
services/platforms/meta/api.py MOVE
This is the existing
services/meta_api.py
— our Meta Graph API client. No code changes, just
moved to a new folder.
~1,100 lines (existing)
services/platforms/meta/data_sync.py MOVE
This is the existing
services/campaign_data.py
— fetches Meta campaign data and saves to our
database. No code changes.
~729 lines (existing)
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html2/11

services/platforms/meta/publisher.py
## MOVE
This is the existing
services/campaign_publisher.py
— creates campaigns on Meta. No code
changes.
~544 lines (existing)
services/platforms/meta/auth.py MOVE
Meta-specific OAuth logic extracted from
services/auth.py
— token exchange, long-lived tokens.
~150 lines (extracted from existing)
services/platforms/meta/adapter.py
## NEW
Thin wrapper that makes the existing Meta code conform to the
AdsPlatformService
interface. It
simply calls the existing functions — no new logic.
~100 lines
Key point: The Meta adapter doesn't rewrite anything. It just wraps existing functions. Example:
adapter.fetch_campaigns()
internally calls the existing
meta_service.get_ad_campaigns()
— same code,
new uniform name.
## 3
## Google Adapter — Brand New Code
This is the main development work. These files are 100% new and handle all communication with
## Google Ads.
services/platforms/google/__init__.py
## NEW
Package initializer for the Google adapter folder.
~5 lines
services/platforms/google/api.py
## NEW
Google Ads API client. Communicates with Google's servers using their official
google-ads
## Python
SDK. Handles fetching campaigns, ad groups, ads, performance metrics, Quality Score, Impression
Share, and Search Terms reports.
~800 lines
Why this is different from Meta: Meta uses simple REST/HTTP requests. Google uses a more
complex protocol called gRPC, plus their own Python SDK. The data structure is also different —
Google has "Ad Groups" instead of Meta's "Ad Sets", and budgets are set at the Campaign level, not
the Ad Set level.
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html3/11

services/platforms/google/data_sync.py
## NEW
Google data sync service. Downloads campaign, ad group, and ad data from Google Ads API and
stores it in our database tables (
google_campaigns
## ,
google_ad_groups
## ,
google_ads
## ).
~600 lines
services/platforms/google/publisher.py NEW
Google campaign creation service. Creates new campaigns, ad groups, and ads on Google Ads.
The creation flow is different from Meta:
## Meta: Upload Image → Campaign → Ad Set → Creative → Ad
Google: Campaign → Ad Group → Responsive Ad (multiple headlines + descriptions)
~500 lines
services/platforms/google/auth.py
## NEW
Google Ads authentication. Handles OAuth2 login, developer token validation, refresh token
management, and Manager Account (MCC) linking. More complex than Meta's auth because
Google requires a developer token in addition to OAuth.
~300 lines
services/platforms/google/adapter.py NEW
Google adapter. Implements the
AdsPlatformService
interface for Google. Maps our universal
method names (like
fetch_campaigns
) to Google-specific API calls.
~100 lines
## 4
Google-Only Analysis Tools
These are features that only exist in Google Ads. Meta doesn't have equivalents, so these are
entirely new analysis modules.
agents/tools/analysis/general_analysis/quality_score_audit.py NEW
Quality Score analysis. Google gives each keyword a score from 1-10 based on three factors:
expected click-through rate, ad relevance, and landing page experience. This tool breaks down the
score, identifies weak areas, and suggests how to improve each keyword's quality.
~250 lines
Why this matters: Higher Quality Score = lower cost per click + better ad position. A keyword
scoring 3/10 might cost 3x more than one scoring 8/10 for the same position. This is one of the
most impactful areas to optimize in Google Ads.
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html4/11

agents/tools/analysis/general_analysis/search_term_audit.py
## NEW
Search Terms analysis. Shows the actual words people typed into Google that triggered your ads.
This tool finds wasted spend on irrelevant searches, discovers new keyword opportunities, and
suggests negative keywords to add. This is a Google Search Ads feature — Meta doesn't have
search queries.
~300 lines
## 5
## Google Database Models
New database tables to store Google Ads data. These are separate from the existing Meta tables
— both live in the same database but don't interfere with each other.
## Existing Meta Tables (untouched)
campaigns
ad_sets
ads
meta_ad_accounts
campaign_daily_summary
## New Google Tables
google_campaigns
google_ad_groups
google_ads
google_ad_accounts
google_campaign_daily
## The
users
## ,
chat_history
## ,
subscriptions
, and
agent_tasks
tables are shared — one user can have
both Meta and Google accounts.
google_models/__init__.py NEW
Package init.
~5 lines
google_models/google_campaign.py NEW
Stores Google campaign data: ID, name, campaign type (Search / Display / Video / Shopping),
bidding strategy, daily budget, status. Note: Google sets budget at the Campaign level, unlike Meta
which sets it at the Ad Set level.
~80 lines
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html5/11

google_models/google_ad_group.py
## NEW
Stores Google Ad Group data (Google's equivalent of Meta's "Ad Set"): ID, name, keywords,
targeting settings, bid amount, status.
~70 lines
google_models/google_ads.py NEW
Stores Google ad data: ID, ad type (Responsive Search Ad, Display Ad, Video Ad), multiple
headlines, multiple descriptions, final URL, status. Google ads can have up to 15 headlines that
Google automatically mixes and matches.
~80 lines
google_models/google_ad_account.py NEW
Stores Google Ads account info: Customer ID (10-digit number), linked user, OAuth tokens,
developer token, Manager Account (MCC) ID.
~60 lines
google_models/google_campaign_daily.py NEW
Stores daily performance metrics: date, impressions, clicks, cost, conversions, revenue, ROAS,
Quality Score average, Impression Share.
~50 lines
## 6
Google API Endpoints
New REST API endpoints for the frontend to interact with Google Ads features. These follow the
same patterns as existing Meta endpoints but under the
## /api/google/
prefix.
google_api/__init__.py
## NEW
Package init.
~5 lines
google_api/routes/google_auth_routes.py NEW
Authentication endpoints.
POST /api/google/auth/callback
— Handle OAuth redirect from Google
GET /api/google/auth/accounts
— List user's linked Google Ads accounts
POST /api/google/auth/disconnect
— Unlink a Google Ads account
~80 lines
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html6/11

google_api/routes/google_campaign_routes.py
## NEW
Campaign management endpoints.
GET /api/google/campaigns
— List all Google campaigns
GET /api/google/campaigns/{id}
— Get campaign details + metrics
POST /api/google/campaigns/sync
— Refresh data from Google API
~100 lines
google_api/routes/google_agent_routes.py
## NEW
AI agent chat endpoint.
POST /api/google/agent/chat
— Send a message to the AI agent about Google Ads. Uses the same
supervisor brain but with
platform="google"
## .
~60 lines
## 7
## Existing Files — Small Updates
These are files that already exist in the project. They need minor modifications (not rewrites) to
become platform-aware. Total changes across all files: approximately 400 lines.
agents/state.py UPDATE
Add 3 new fields to the AgentState:
platform
(which ad platform),
ads_data
(normalized universal
data), and
google_ads_data
(raw Google data).
+5 lines added to existing file
agents/main_graph.py UPDATE
Update the supervisor's routing logic to check the
platform
field and route to the correct specialist.
If platform is "google", route to Google audit/budget tools instead of Meta ones.
+20 lines added to existing file
agents/core/main_brain.py UPDATE
Update the supervisor's LLM prompt to detect which platform the user is asking about. For example,
"audit my Google Ads" → platform = google.
+10 lines added to existing file
agents/subgraphs/audit.py UPDATE
Make the audit pipeline platform-aware. If Google → use Google data fetch + Quality Score steps. If
Meta → use existing Meta pipeline. The shared analysis steps (metrics, trends, rules) work for both.
+30 lines added to existing file
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html7/11

agents/tools/analysis/general_analysis/meta_ads_audit.py
## RENAME + UPDATE
Rename to
ads_audit.py
. Instead of calling Meta API directly, call the platform adapter. The adapter
knows whether to talk to Meta or Google.
~50 lines modified
agents/tools/analysis/general_analysis/meta_ads_creative_fetch.py RENAME + UPDATE
Rename to
ads_creative_fetch.py
. Use the platform adapter to fetch creatives — Meta image/video
ads or Google Responsive Search/Display ads.
~40 lines modified
agents/tools/analysis/general_analysis/rules_engine.py UPDATE
Add Google-specific rules alongside existing Meta rules. New rules for Quality Score thresholds,
Impression Share benchmarks, and Search campaign best practices.
+100 lines added to existing file
agents/tools/analysis/general_analysis/insights_generator.py UPDATE
Add platform context to the LLM prompts so the AI knows whether it's generating advice for Meta
Ads or Google Ads (different terminology, different best practices).
+30 lines added to existing file
agents/tools/analysis/general_analysis/pixel_audit.py UPDATE
Make platform-aware: if Meta → audit Meta Pixel + Conversions API. If Google → audit Google Tag
+ Conversion Tracking. Different tracking systems, similar analysis logic.
~80 lines modified
main.py UPDATE
Register the new Google API routes alongside existing Meta routes. Add 3 lines:
app.include_router(google_auth_routes, ...)
etc.
+5 lines added to existing file
## ✓
## Summary
## Total Effort
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html8/11

CategoryFilesLines of CodeEffort
Abstraction layer (new)4 files~485 linesBuild new
Meta adapter (move + wrap)6 files~100 new, ~2,500 movedMove existing
Google adapter (new)6 files~2,305 lines
Build new
## (heaviest)
Google analysis tools (new)2 files~550 linesBuild new
Google database models
## (new)
6 files~345 linesBuild new
Google API routes (new)4 files~245 linesBuild new
Existing file updates10 files~370 lines changedModify existing
## TOTAL
## 38
files
~4,400 new + ~370
modified
3–4 weeks
Future benefit: When you want to add TikTok Ads or LinkedIn Ads, you only need to create ~6 new
files (adapter folder + models + routes). The abstraction layer, normalizer, and all analysis tools
already work. That's about 1 week instead of 4.
## ☐
## Progress Checklist
Print this page and check off each file as you complete it.
## Section 1 — Abstraction Layer
services/platforms/__init__.py
## ☐
services/platforms/base.py
## ☐
services/platforms/normalizer.py
## ☐
services/platforms/factory.py
## ☐
Section 2 — Meta Adapter (Move)
services/platforms/meta/__init__.py
## ☐
services/platforms/meta/api.py
— move from meta_api.py
## ☐
services/platforms/meta/data_sync.py
— move from campaign_data.py
## ☐
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html9/11

services/platforms/meta/publisher.py
— move from campaign_publisher.py
## ☐
services/platforms/meta/auth.py
— extract from auth.py
## ☐
services/platforms/meta/adapter.py
## ☐
Section 3 — Google Adapter (New)
services/platforms/google/__init__.py
## ☐
services/platforms/google/api.py
## ☐
services/platforms/google/data_sync.py
## ☐
services/platforms/google/publisher.py
## ☐
services/platforms/google/auth.py
## ☐
services/platforms/google/adapter.py
## ☐
## Section 4 — Google Analysis Tools
quality_score_audit.py
## ☐
search_term_audit.py
## ☐
## Section 5 — Google Database Models
google_models/__init__.py
## ☐
google_models/google_campaign.py
## ☐
google_models/google_ad_group.py
## ☐
google_models/google_ads.py
## ☐
google_models/google_ad_account.py
## ☐
google_models/google_campaign_daily.py
## ☐
Section 6 — Google API Routes
google_api/__init__.py
## ☐
google_api/routes/google_auth_routes.py
## ☐
google_api/routes/google_campaign_routes.py
## ☐
google_api/routes/google_agent_routes.py
## ☐
## Section 7 — Update Existing Files
agents/state.py
— add platform + google fields
## ☐
agents/main_graph.py
— platform-aware routing
## ☐
agents/core/main_brain.py
— update prompt
## ☐
agents/subgraphs/audit.py
— platform branching
## ☐
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html10/11

SpotNxt AI Agent — Scenario C Architecture Plan
## Generated March 2026 • Confidential
To save as PDF: Open this file in your browser → Press Ctrl+P → Select "Save as PDF"
meta_ads_audit.py → ads_audit.py
— rename + adapter
## ☐
meta_ads_creative_fetch.py → ads_creative_fetch.py
## ☐
rules_engine.py
— add Google rules
## ☐
insights_generator.py
— platform context
## ☐
pixel_audit.py
— Google Tag support
## ☐
main.py
— register Google routes
## ☐
3/5/26, 6:57 PMScenario C — Multi-Platform Architecture Plan | SpotNxt
file:///E:/INTERN/spotnxt-ai-agent-1/Scenario_C_Architecture_Plan.html11/11