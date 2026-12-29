# models/__init__.py
import logging

logger = logging.getLogger(__name__)

# --- 1. Import Base First ---
# This is the single source of truth for your declarative base
from db.base import Base

logger.info("Loading all models into Base.metadata...")

# --- 2. Import All Models ---
# This registers all models with Base.metadata in the correct order.
# We use relative imports (e.g., .user) because we are inside the 'models' package.
try:
    from .meta.ad_accounts import MetaAdAccount, MetaOAuthAccount, AdScore
    from .meta.ad_set import MetaAdSet
    from .meta.ads import MetaAd, CreativeLibrary, AdDailySummary
    from .agent_task import AgentTask
    from .meta.campaign import MetaCampaign, CampaignDailySummary, CampaignBreakdownInsights
    from .chat_history import Conversation, ConversationMessage
    from .checkpoint import Checkpoint
    from .coupon import Coupon
    from .coupon_usage import CouponUsage
    from .meta.creative_asset import CreativeAssetAnalysis
    from .credits import CreditTransaction
    from .payment import Payment
    from .recommendation import Recommendation
    from .subscription import SubscriptionPlan
    from .user import User
    from .logs.payment_log import PaymentLog
    from .learning import RuleDefinition, AgentOutcome, KnowledgeVector
    from .meta.ad_set_daily_summary import AdSetDailySummary
    from .meta.campaign_creation import (
        CampaignPublishLog,
        ImageUploadRegistry,
        PolicyViolationLog,
    )
    from .meta.audience import MetaAudience, AudienceType, AudienceSubtype, AudienceStatus
    from .meta.async_job import AsyncJob, JobType, JobStatus
    
    # Google Models
    from .google.google_ad_account import GoogleAdAccount
    from .google.google_campaign import GoogleCampaign
    from .google.google_ad_group import GoogleAdGroup
    from .google.google_ads import GoogleAd
    from .google.google_campaign_daily import GoogleCampaignDaily

    # Admin and Partner Models
    from .admin import AdminUser
    from .partner import Partner
    from .partner_commission import PartnerCommission
    from .partner_payout import PartnerPayout
    from .logs.activity import ActivityLog
    from .meta.document_upload import DocumentUpload
    from .meta.audience_demographics import AudienceDemographics
    
    # Brand Intelligence Models
    from .brand_profile import BrandProfile

    logger.info("✅ All models loaded into Base.metadata successfully.")

except ImportError as e:
    # This is critical for debugging if you add a new model with a new circular import
    logger.error(f"❌ Error importing a model in models/__init__.py: {e}")
except Exception as e:
    logger.error(f"❌ Unexpected error importing models: {e}")


# --- 3. Define __all__ ---
# This controls 'from models import *' and is good practice.
# It should list all the classes you want to be public.
__all__ = [
    "Base",
    "MetaAdAccount", "MetaOAuthAccount", "AdScore",
    "MetaAdSet",
    "MetaAd", "CreativeLibrary", "AdDailySummary",
    "AgentTask",
    "CreativeAssetAnalysis",
    "MetaCampaign", "CampaignDailySummary", "CampaignBreakdownInsights",
    "Conversation", "ConversationMessage",
    "Checkpoint",
    "Coupon",
    "CouponUsage",
    "CreditTransaction",
    "Payment",
    "Recommendation",
    "SubscriptionPlan",
    "User",
    "PaymentLog",
    "RuleDefinition",
    "AgentOutcome",
    "KnowledgeVector",
    "AdSetDailySummary",
    "CampaignPublishLog",
    "ImageUploadRegistry",
    "PolicyViolationLog",
    "MetaAudience", "AudienceType", "AudienceSubtype", "AudienceStatus",
    "AsyncJob", "JobType", "JobStatus",
    "GoogleAdAccount",
    "GoogleCampaign",
    "GoogleAdGroup",
    "GoogleAd",
    "GoogleCampaignDaily",
    "BrandProfile",
    "AdminUser",
    "Partner",
    "PartnerCommission",
    "PartnerPayout",
]