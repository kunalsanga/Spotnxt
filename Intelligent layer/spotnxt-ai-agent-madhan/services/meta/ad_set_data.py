from models.meta.ad_set_daily_summary import AdSetDailySummary
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy import select
from datetime import datetime
from .meta_api import MetaAdsService

# --- Models ---
from models.meta.ad_accounts import MetaAdAccount
from models.meta.ad_set import MetaAdSet
from models.meta.campaign import MetaCampaign
from models.meta.ad_set_daily_summary import AdSetDailySummary

# --- Helpers reused from campaign sync ---
from services.meta.campaign_data import (
    _parse_conversion_from_actions,
    _parse_revenue_from_actions,
)


async def _sync_ad_set_daily_summary_to_db(db: AsyncSession, ad_account_id: int):
    """
    Fetches ad set daily insights from Meta API and upserts into DB
    """
    ad_account = await db.get(MetaAdAccount, ad_account_id)
    if not ad_account or not ad_account.access_token:
        return

    # 1️⃣ Load ad sets from DB
    result = await db.execute(
        select(MetaAdSet).join(MetaCampaign).where(
            MetaCampaign.ad_account_id == ad_account_id
        )
    )
    ad_sets = result.scalars().all()
    if not ad_sets:
        return

    adset_map = {a.fb_ad_set_id: a.id for a in ad_sets}

    # 2️⃣ Fetch daily insights from Meta API
    insights_map = await MetaAdsService.get_adset_daily_insights(
        ad_account.fb_account_id.replace("act_", ""),
        ad_account.access_token,
        list(adset_map.keys())
    )

    rows = []

    for fb_adset_id, insights in insights_map.items():
        internal_adset_id = adset_map.get(fb_adset_id)
        if not internal_adset_id:
            continue

        for insight in insights:
            date_str = insight.get("date_start")
            if not date_str:
                continue

            date_val = datetime.strptime(date_str, "%Y-%m-%d").date()

            conversions = _parse_conversion_from_actions(
                insight.get("actions", [])
            )
            revenue = _parse_revenue_from_actions(
                insight.get("actions", [])
            )

            spend = float(insight.get("spend", 0))
            roas = revenue / spend if spend > 0 else 0.0

            rows.append({
                "ad_set_id": internal_adset_id,
                "date": date_val,
                "spend": spend,
                "impressions": int(insight.get("impressions", 0)),
                "clicks": int(insight.get("clicks", 0)),
                "reach": int(insight.get("reach", 0)),
                "conversions": conversions,
                "revenue": revenue,
                "ctr": float(insight.get("ctr", 0)),
                "cpc": float(insight.get("cpc", 0)),
                "cpm": float(insight.get("cpm", 0)),
                "frequency": float(insight.get("frequency", 0)),
                "roas": roas,
            })

    # 3️⃣ Upsert
    if rows:
        stmt = insert(AdSetDailySummary).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["ad_set_id", "date"],
            set_={k: stmt.excluded[k] for k in rows[0].keys()}
        )
        await db.execute(stmt)
