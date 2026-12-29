# api/routes/user.py

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

# Database and model imports
from db.session import get_db
from models.user import User
from models.meta.ad_accounts import MetaAdAccount 
from schemas.user import UserResponse, UserSetDefaultAccount 

# Centralized Authentication Dependency
from api.routes.auth import get_current_user


router = APIRouter()


@router.get("/me", response_model=UserResponse, tags=["User"])
async def get_user_profile(current_user: User = Depends(get_current_user)):
    """
    Retrieves the complete profile for the currently authenticated user.
    """
    return current_user



@router.put("/me/user-preference", response_model=UserResponse, tags=["User Preference"])
async def set_default_ad_account( 
    account_data: UserSetDefaultAccount,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Sets the default (last selected) ad account for the user.
    """
    
    # --- Validation Logic ---
    account_to_set = db.query(MetaAdAccount).filter(
        MetaAdAccount.user_id == current_user.id,
        MetaAdAccount.fb_account_id == account_data.account_id
    ).first()

    if not account_to_set:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ad account not found or does not belong to this user."
        )
            
    # --- Save Preference ---
    current_user.default_ad_account_id = account_data.account_id
    
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    
    return current_user

# --- END: RENAMED ENDPOINT ---

from sqlalchemy.sql import text

@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, tags=["User"])
async def delete_user_account(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Deletes the currently authenticated user and all their associated data across all tables.
    """
    user_id = current_user.id
    
    try:
        # Delete dependent data in topological order to satisfy foreign key constraints
        db.execute(text("DELETE FROM campaign_breakdown_insights WHERE campaign_id IN (SELECT id FROM meta_campaigns WHERE ad_account_id IN (SELECT id FROM meta_ad_accounts WHERE user_id = :user_id))"), {'user_id': user_id})
        db.execute(text("DELETE FROM credit_transactions WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM ad_daily_summary WHERE ad_id IN (SELECT id FROM meta_ads WHERE ad_set_id IN (SELECT id FROM meta_ad_sets WHERE campaign_id IN (SELECT id FROM meta_campaigns WHERE ad_account_id IN (SELECT id FROM meta_ad_accounts WHERE user_id = :user_id))))"), {'user_id': user_id})
        db.execute(text("DELETE FROM brand_profiles WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM usage_logs WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM image_upload_registry WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM async_jobs WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM google_campaign_daily WHERE campaign_id IN (SELECT id FROM google_campaigns WHERE ad_account_id IN (SELECT id FROM google_ad_accounts WHERE user_id = :user_id))"), {'user_id': user_id})
        db.execute(text("DELETE FROM conversation_messages WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id = :user_id)"), {'user_id': user_id})
        db.execute(text("DELETE FROM payment_logs WHERE payment_id IN (SELECT id FROM payments WHERE user_id = :user_id)"), {'user_id': user_id})
        db.execute(text("DELETE FROM ad_scores WHERE fb_account_id IN (SELECT fb_account_id FROM meta_ad_accounts WHERE user_id = :user_id)"), {'user_id': user_id})
        db.execute(text("DELETE FROM meta_audiences WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM agent_outcomes WHERE recommendation_id IN (SELECT id FROM recommendations WHERE user_id = :user_id)"), {'user_id': user_id})
        db.execute(text("DELETE FROM google_ads WHERE ad_group_id IN (SELECT id FROM google_ad_groups WHERE campaign_id IN (SELECT id FROM google_campaigns WHERE ad_account_id IN (SELECT id FROM google_ad_accounts WHERE user_id = :user_id)))"), {'user_id': user_id})
        db.execute(text("DELETE FROM creative_asset_analysis WHERE task_id IN (SELECT id FROM agent_tasks WHERE user_id = :user_id)"), {'user_id': user_id})
        db.execute(text("DELETE FROM ad_set_daily_summary WHERE ad_set_id IN (SELECT id FROM meta_ad_sets WHERE campaign_id IN (SELECT id FROM meta_campaigns WHERE ad_account_id IN (SELECT id FROM meta_ad_accounts WHERE user_id = :user_id)))"), {'user_id': user_id})
        db.execute(text("DELETE FROM document_uploads WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM partner_commissions WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM campaign_edit_log WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM campaign_daily_summary WHERE campaign_id IN (SELECT id FROM meta_campaigns WHERE ad_account_id IN (SELECT id FROM meta_ad_accounts WHERE user_id = :user_id))"), {'user_id': user_id})
        db.execute(text("DELETE FROM meta_ads WHERE ad_set_id IN (SELECT id FROM meta_ad_sets WHERE campaign_id IN (SELECT id FROM meta_campaigns WHERE ad_account_id IN (SELECT id FROM meta_ad_accounts WHERE user_id = :user_id)))"), {'user_id': user_id})
        db.execute(text("DELETE FROM campaign_publish_log WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM recommendations WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM google_ad_groups WHERE campaign_id IN (SELECT id FROM google_campaigns WHERE ad_account_id IN (SELECT id FROM google_ad_accounts WHERE user_id = :user_id))"), {'user_id': user_id})
        db.execute(text("DELETE FROM payments WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM meta_ad_sets WHERE campaign_id IN (SELECT id FROM meta_campaigns WHERE ad_account_id IN (SELECT id FROM meta_ad_accounts WHERE user_id = :user_id))"), {'user_id': user_id})
        db.execute(text("DELETE FROM policy_violation_log WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM google_campaigns WHERE ad_account_id IN (SELECT id FROM google_ad_accounts WHERE user_id = :user_id)"), {'user_id': user_id})
        db.execute(text("DELETE FROM meta_campaigns WHERE ad_account_id IN (SELECT id FROM meta_ad_accounts WHERE user_id = :user_id)"), {'user_id': user_id})
        db.execute(text("DELETE FROM google_ad_accounts WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM meta_ad_accounts WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM meta_oauth_accounts WHERE user_id = :user_id"), {'user_id': user_id})
        
        # Self-referencing tables, deleted after their non-self-referencing children
        db.execute(text("DELETE FROM agent_tasks WHERE user_id = :user_id"), {'user_id': user_id})
        db.execute(text("DELETE FROM conversations WHERE user_id = :user_id"), {'user_id': user_id})
        
        # Finally, delete the user
        db.execute(text("DELETE FROM users WHERE id = :user_id"), {'user_id': user_id})
        
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete user account: {str(e)}"
        )