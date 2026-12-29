# scripts/sync_meta_data.py
import os
import requests
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import update

# Make sure to configure your project's path correctly if running from root
from db.session import get_db
from models.user import User
from models.meta.ad_accounts import MetaAdAccount
from models.meta.campaign import MetaCampaign, CampaignInsights, CampaignStatus, CampaignObjective

# --- CONFIGURATION ---
META_API_VERSION = "v18.0" # Use a recent, stable version
BASE_URL = f"https://graph.facebook.com/{META_API_VERSION}"

def get_yesterday_iso():
    """Returns yesterday's date in YYYY-MM-DD format."""
    yesterday = datetime.now() - timedelta(days=1)
    return yesterday.strftime('%Y-%m-%d')

def parse_conversions(actions: list, primary_action: str = 'purchase') -> int:
    """Helper to find the value of the primary conversion action."""
    if not actions:
        return 0
    for action in actions:
        if action.get('action_type') == primary_action:
            return int(action.get('value', 0))
    return 0

def run_sync():
    """
    Main function to sync data for all users and their ad accounts.
    This should be run daily by a scheduler (like cron or Celery Beat).
    """
    print("Starting daily Meta Ads data synchronization...")
    db: Session = next(get_db())
    
    try:
        # Get all ad accounts that have an access token
        ad_accounts = db.query(MetaAdAccount).filter(MetaAdAccount.access_token.isnot(None)).all()
        
        for account in ad_accounts:
            print(f"--- Syncing for Ad Account ID: {account.fb_ad_account_id} ---")
            access_token = account.access_token
            ad_account_id_str = f"act_{account.fb_ad_account_id}"
            
            # --- API Call to fetch campaign insights ---
            insights_url = f"{BASE_URL}/{ad_account_id_str}/insights"
            yesterday = get_yesterday_iso()
            
            params = {
                'access_token': access_token,
                'level': 'campaign',
                'time_range': f"{{'since':'{yesterday}','until':'{yesterday}'}}",
                'fields': (
                    'campaign_id,campaign_name,objective,status,'
                    'spend,impressions,clicks,reach,frequency,'
                    'actions,action_values,purchase_roas'
                )
            }
            
            response = requests.get(insights_url, params=params)
            response.raise_for_status() # Will raise an exception for HTTP errors
            data = response.json().get('data', [])

            if not data:
                print(f"No data returned for {yesterday}.")
                continue

            for campaign_data in data:
                fb_campaign_id = campaign_data['campaign_id']
                
                # 1. Upsert MetaCampaign table
                campaign_status = CampaignStatus(campaign_data.get('status', 'PAUSED').upper())
                campaign_objective = CampaignObjective(campaign_data.get('objective', 'LINK_CLICKS').upper())
                
                # Check if campaign exists
                db_campaign = db.query(MetaCampaign).filter(MetaCampaign.fb_campaign_id == fb_campaign_id).first()
                if not db_campaign:
                    db_campaign = MetaCampaign(
                        fb_campaign_id=fb_campaign_id,
                        ad_account_id=account.id,
                        name=campaign_data['campaign_name'],
                        status=campaign_status,
                        objective=campaign_objective
                    )
                    db.add(db_campaign)
                    db.flush() # Flush to get the new campaign's ID
                else:
                    # Update existing campaign if status or name changed
                    db_campaign.name = campaign_data['campaign_name']
                    db_campaign.status = campaign_status
                    db_campaign.objective = campaign_objective

                # 2. Upsert CampaignInsights table
                spend = float(campaign_data.get('spend', 0))
                impressions = int(campaign_data.get('impressions', 0))
                clicks = int(campaign_data.get('clicks', 0))
                conversions = parse_conversions(campaign_data.get('actions', []), 'purchase')
                revenue = float(campaign_data.get('action_values', [{'value': '0'}])[0].get('value', 0))

                # Calculate derived metrics
                ctr = (clicks / impressions) * 100 if impressions > 0 else 0
                cpc = spend / clicks if clicks > 0 else 0
                cpm = (spend / impressions) * 1000 if impressions > 0 else 0
                cpa = spend / conversions if conversions > 0 else 0
                
                insight_values = {
                    'campaign_id': db_campaign.id,
                    'date': yesterday,
                    'spend': spend,
                    'impressions': impressions,
                    'clicks': clicks,
                    'reach': int(campaign_data.get('reach', 0)),
                    'conversions': conversions,
                    'revenue': revenue,
                    'ctr': ctr,
                    'cpc': cpc,
                    'cpm': cpm,
                    'cpa': cpa,
                    'roas': float(campaign_data.get('purchase_roas', [{'value': '0'}])[0].get('value', 0)),
                    'frequency': float(campaign_data.get('frequency', 0))
                }
                
                # Use the unique constraint to check for existence
                existing_insight = db.query(CampaignInsights).filter_by(campaign_id=db_campaign.id, date=yesterday).first()
                if existing_insight:
                    # Update existing record for the day
                    stmt = update(CampaignInsights).where(CampaignInsights.id == existing_insight.id).values(insight_values)
                    db.execute(stmt)
                else:
                    # Insert new record
                    new_insight = CampaignInsights(**insight_values)
                    db.add(new_insight)

            db.commit()
            print(f"Successfully synced {len(data)} campaigns.")

    except requests.HTTPError as e:
        print(f"Meta API Error: {e.response.text}")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        db.rollback()
    finally:
        db.close()
        print("Synchronization process finished.")

if __name__ == "__main__":
    run_sync()