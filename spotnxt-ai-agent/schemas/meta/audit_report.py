# schemas/audit_report.py
from pydantic import BaseModel, Field, HttpUrl
from typing import List, Optional, Literal, Dict, Any

# --- MVP Point 7: Root Cause Analysis Schema ---
class RootCauseIssue(BaseModel):
    """
    Represents a specific deterministic issue identified by the Rules Engine.
    Matches MVP Point 7 format strictly.
    """
    campaign_name: str = Field(..., description="Name of the campaign having the issue.")
    issue_type: str = Field(..., description="The high-level category, e.g., 'Audience Fatigue'.")
    status: Literal["Critical", "Warning", "Info"] = Field(..., description="Severity of the issue.")
    evidence_metric: str = Field(..., description="The metric triggering the rule, e.g., 'Frequency'.")
    evidence_value: str = Field(..., description="The value found, e.g., '4.2'.")
    explanation: str = Field(..., description="Human-readable explanation of why this is bad.")
    recommendation: str = Field(..., description="The immediate fix.")

# --- Performance & Benchmarking ---
class ReportBenchmarkItem(BaseModel):
    """A single item in the 'Performance Insights' section."""
    metric: str = Field(..., description="e.g., 'CTR', 'ROAS'")
    value: str = Field(..., description="The current value, e.g., '1.2%'")
    trend: Optional[str] = Field(
        None, 
        description="Day-over-day trend, e.g., '+3.5%' or '-1.2%'"
    )
    benchmark: Optional[str] = Field(
        None,
        description="The industry benchmark, if applicable (e.g., '1.5-2%')."
    )
    recommendation: Optional[str] = Field(
        None, 
        description="The AI's recommendation for this metric, if any."
    )

# --- Top-Level Report Structure ---
class PillarScore(BaseModel):
    """A score for a single audit pillar."""
    pillar: Literal["Creative Quality", "Targeting Accuracy", "Technical & Data", "Spend Efficiency"]
    score: int = Field(..., description="A score from 0 to 100 for this pillar.")
    status: Literal["Critical", "Weak", "Average", "Good", "Excellent"]
    
class AiReportSummary(BaseModel):
    """A structured summary of the entire audit."""
    ai_verdict: str = Field(
        ...,
        description="A punchy, one-sentence AI headline. e.g., 'Good growth foundation, but missing tracking is hiding your true ROI.'"
    )
    health_score: Optional[int] = Field(
        None,
        description="A weighted AI-generated score from 0 to 100."
    )
    health_grade: Literal["Excellent", "Good", "Average", "Poor", "Failing", "N/A"] = Field(
        ...,
        description="A simple letter grade for the campaign."
    )
    key_win: str = Field(
        ...,
        description="The single biggest strength or 'win' of this campaign."
    )
    key_issue: str = Field(
        ...,
        description="The single most critical issue or opportunity to fix."
    )
    ai_projection: Optional[str] = Field(
        None,
        description="A forecast of potential gains, e.g., '+25% CTR possible with creative refresh.'"
    )
    quick_summary: str = Field(
        ...,
        description="A 2-3 sentence AI-generated summary of the report."
    )

class ActionPlanItem(BaseModel):
    """A single, actionable task for the (original) 30-day plan."""
    priority: Literal["🔥 High", "🚀 High", "⚡ Medium", "🧩 Medium", "⏱ Low"]
    action: str
    category: Literal["Technical", "Creative", "Media", "Targeting", "Strategy"]
    impact: str
    effort: Literal["Low", "Medium", "High"]

class SmartFixItem(BaseModel):
    """A 2-column action item for the Smart Fix Summary (from PDF demo)."""
    issue: str = Field(..., description="The high-level issue identified (e.g., 'High spend, low results').")
    fix: str = Field(..., description="The corresponding fix (e.g., 'Move budget to top-performing audiences').")


# === SCHEMAS FOR GRANULAR BREAKDOWN TABLES ===

class AudiencePerformanceBreakdown(BaseModel):
    segment: str = Field(..., description="e.g., 'Men (25-34)' or 'Female (18-24)'")
    reach_pct: float = Field(..., description="Percentage of total reach, e.g., 38.0")
    ctr: float = Field(..., description="Click-Through Rate for this segment.")
    conversions: int = Field(..., description="Total conversions for this segment.")
    verdict: Literal["Performing Best", "Strong", "Moderate", "Weak", "Poor", "Low Volume"]

class LocationPerformanceBreakdown(BaseModel):
    location: str = Field(..., description="e.g., 'Bangalore' or 'Delhi NCR'")
    reach_pct: float = Field(..., description="Percentage of total reach, e.g., 22.0")
    ctr: float = Field(..., description="Click-Through Rate for this location.")
    conversions: int = Field(..., description="Total conversions for this location.")
    verdict: Literal["Performing Best", "Strong", "Moderate", "Weak", "Poor", "Low Volume"]

class CreativePerformanceBreakdown(BaseModel):
    creative_name: str = Field(..., description="e.g., 'Ad 1 - Lifestyle video' or Ad ID.")
    creative_type: str = Field(..., description="e.g., 'Video' or 'Image'")
    ctr: float = Field(..., description="Click-Through Rate for this creative.")
    conversions: int = Field(..., description="Total conversions for this creative.")
    verdict: Literal["Best performing", "Moderate", "Low clicks", "Weak engagement", "Poor"]

class AdSetPerformanceBreakdown(BaseModel):
    ad_set_name: str = Field(..., description="Name of the Ad Set.")
    spend_pct: float = Field(..., description="Percentage of total spend, e.g., 45.0")
    result: str = Field(..., description="Key result, e.g., 'Best ROAS' or 'Low CTR'")
    verdict: Literal["Continue", "Monitor", "Reduce", "Pause"]


# --- Individual Analyzer Schemas (Text, Audience, Tech) ---
class AdContentReview(BaseModel):
    visuals_observation: str = Field(..., description="Observation on creative variety/fatigue.")
    visuals_recommendation: str = Field(..., description="Recommendation for creative testing.")
    copy_observation: str = Field(..., description="Observation on ad copy hooks/clarity.")
    copy_recommendation: str = Field(..., description="Recommendation for copy improvement.")
    cta_observation: str = Field(..., description="Observation on call-to-action strength.")
    cta_recommendation: str = Field(..., description="Recommendation for CTA testing.")
    ai_insight: str = Field(..., description="A single, summary sentence of the main finding.")
    score: int = Field(..., ge=0, le=100, description="Overall score for creative (0-100)")

class MetaDataAnalysis(BaseModel):
    targeting_observation: str = Field(..., description="Observation on audience setup and overlap.")
    targeting_recommendation: str = Field(..., description="Recommendation for audience refinement.")
    budget_observation: str = Field(..., description="Observation on budget allocation/pacing.")
    budget_recommendation: str = Field(..., description="Recommendation for budget optimization.")
    placements_observation: str = Field(..., description="Observation on placement effectiveness.")
    placements_recommendation: str = Field(..., description="Recommendation for placement strategy.")
    ai_insight: str = Field(..., description="A single, summary sentence of the main finding.")
    score: int = Field(..., ge=0, le=100, description="Overall score for audience/meta (0-100)")

class TechnicalReview(BaseModel):
    pixel_status: str = Field(..., description="Observation on pixel health and setup.")
    pixel_recommendation: str = Field(..., description="Recommendation for pixel configuration.")
    events_firing_status: str = Field(..., description="Observation on key event tracking (e.g., Purchase, Lead).")
    events_firing_recommendation: str = Field(..., description="Recommendation for event setup/deduplication.")
    capi_status: str = Field(..., description="Observation on Conversions API setup and match quality.")
    capi_recommendation: str = Field(..., description="Recommendation for CAPI improvement.")
    ai_action: str = Field(..., description="A single, high-priority technical action item.")
    score: int = Field(..., ge=0, le=100, description="Overall score for technicals (0-100)")


# --- Meta Pixel Audit Schemas ---
class PixelEventStat(BaseModel):
    """Statistics for a single pixel event."""
    event_name: str = Field(..., description="e.g., 'PageView', 'Purchase', 'Lead'")
    count: int = Field(..., description="Total event fires in the period")
    is_standard: bool = Field(default=True, description="Whether this is a standard event")

class MetaPixelAudit(BaseModel):
    """Complete audit result for a Meta Pixel."""
    pixel_id: str = Field(..., description="The Meta Pixel ID")
    pixel_name: str = Field(..., description="Human-readable pixel name")
    is_healthy: bool = Field(..., description="True if pixel is active and firing")
    last_fired_time: Optional[str] = Field(None, description="ISO timestamp of last fire")
    days_since_last_fire: Optional[int] = Field(None, description="Days since pixel last fired")
    event_stats: List[PixelEventStat] = Field(default_factory=list, description="Event statistics")
    standard_events_found: List[str] = Field(default_factory=list, description="e.g., ['PageView', 'Purchase']")
    missing_recommended_events: List[str] = Field(default_factory=list, description="Events that should be set up")
    capi_status: str = Field(default="Unknown", description="Browser-only, Partial CAPI, Full CAPI")
    health_score: int = Field(default=0, ge=0, le=100, description="Pixel health score 0-100")
    issues: List[str] = Field(default_factory=list, description="Detected issues")
    recommendations: List[str] = Field(default_factory=list, description="Improvement suggestions")


# --- Video Analysis (ABCD) ---
class VideoABCDReview(BaseModel):
    attention_observation: str = Field(..., description="Observation on the hook's effectiveness.")
    attention_recommendation: str = Field(..., description="How to improve the hook.")
    branding_observation: str = Field(..., description="Observation on brand introduction.")
    branding_recommendation: str = Field(..., description="How to improve brand integration.")
    connection_observation: str = Field(..., description="Observation on the story and pacing.")
    connection_recommendation: str = Field(..., description="How to improve the narrative.")
    direction_observation: str = Field(..., description="Observation on the clarity of the CTA.")
    direction_recommendation: str = Field(..., description="How to improve the CTA.")

class VideoAdReview(BaseModel):
    video_url: HttpUrl = Field(..., description="The URL of the video that was analyzed.")
    abcd_review: VideoABCDReview = Field(..., description="The ABCD framework analysis.")
    visual_hook_summary: str = Field(..., description="A 1-sentence summary of the first 3 seconds.")
    overall_score: int = Field(..., ge=0, le=100, description="Overall score (0-100) for the video.")
    ai_insight: str = Field(..., description="A single, summary sentence of the main finding.")


# --- Image Analysis (AIDA) ---
class ImageAIDAReview(BaseModel):
    attention_observation: str = Field(..., description="Observation on grabbing attention.")
    attention_recommendation: str = Field(..., description="How to improve attention.")
    interest_observation: str = Field(..., description="Observation on building interest.")
    interest_recommendation: str = Field(..., description="How to improve interest.")
    desire_observation: str = Field(..., description="Observation on creating desire.")
    desire_recommendation: str = Field(..., description="How to improve desire.")
    action_observation: str = Field(..., description="Observation on prompting action.")
    action_recommendation: str = Field(..., description="How to improve action.")

class ImageAdReview(BaseModel):
    image_url: HttpUrl = Field(..., description="The URL of the image that was analyzed.")
    aida_review: ImageAIDAReview = Field(..., description="The AIDA framework analysis.")
    key_visual_elements: List[str] = Field(..., description="Key objects, scenes, or text overlays.")
    overall_score: int = Field(..., ge=0, le=100, description="Overall score (0-100) for the image.")
    ai_insight: str = Field(..., description="A single, summary sentence of the main finding.")


# --- Final Report & Synthesis Schemas ---
class AiAuditSynthesis(BaseModel):
    """The synthesized output from the LLM. This is NOT the final report."""
    summary: AiReportSummary
    pillar_scores: List[PillarScore]
    performance_insights: List[ReportBenchmarkItem]
    smart_fix_summary: List[SmartFixItem] = Field(..., description="The 2-column 'Issue'/'Fix' action plan.")
    ai_closing_note: str

class AiAuditReport(BaseModel):
    """The V5 'Premium' structured model for the AI-powered audit report."""
    # --- From Synthesis ---
    summary: AiReportSummary
    pillar_scores: List[PillarScore]
    performance_insights: List[ReportBenchmarkItem]
    smart_fix_summary: List[SmartFixItem] = Field(..., description="The 2-column 'Issue'/'Fix' action plan.")
    ai_closing_note: str
    
    # --- Detailed Analyzer Reports (Made Optional) ---
    ad_content_review: Optional[AdContentReview] = None
    metadata_analysis: Optional[MetaDataAnalysis] = None
    technical_review: Optional[TechnicalReview] = None
    
    # --- Granular Tables ---
    campaign_overview_table: List[Dict[str, Any]] = Field(default_factory=list, description="V5 'Campaign Overview' table from metric_analyzer.")
    audience_performance_table: List[Dict[str, Any]] = Field(default_factory=list)
    location_performance_table: List[Dict[str, Any]] = Field(default_factory=list)
    creative_performance_table: List[Dict[str, Any]] = Field(default_factory=list)
    ad_set_performance_table: List[Dict[str, Any]] = Field(default_factory=list)
    
    # --- Recommendations ---
    audience_recommendations: Optional[List[str]] = Field(None, description="Bullet-point recs from generate_audience_recommendations_node.")
    location_recommendations: Optional[List[str]] = Field(None, description="Bullet-point recs from generate_location_recommendations_node.")
    creative_recommendations: Optional[List[str]] = Field(None, description="Bullet-point recs from generate_creative_recommendations_node.")
    ad_set_recommendations: Optional[List[str]] = Field(None, description="Bullet-point recs from generate_ad_set_recommendations_node.")

    # --- NEW: Root Cause Issues (Deterministic) ---
    root_cause_issues: List[RootCauseIssue] = Field(default_factory=list, description="Strict MVP issues found by Rules Engine.")
    
    # --- ADDED: Formatted Text for MVP Point 7 ---
    detailed_analysis: Optional[str] = Field(
        default=None, 
        description="Full text analysis of root causes matching MVP Section 7 requirements."
    )
    formatted_root_cause_text: Optional[str] = Field(
        None, 
        description="Legacy field (aliased) for pre-formatted text block."
    )

    # --- Multimodal Reports ---
    video_analysis_reports: List[VideoAdReview] = Field(default_factory=list)
    image_analysis_reports: List[ImageAdReview] = Field(default_factory=list)

    # --- Meta Pixel Audit ---
    meta_pixel_audit: Optional[MetaPixelAudit] = Field(None, description="Pixel health and event tracking audit.")

    class Config:
        populate_by_name = True