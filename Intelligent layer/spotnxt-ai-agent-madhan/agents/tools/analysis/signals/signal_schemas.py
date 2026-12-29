# agents/tools/analysis/signals/signal_schemas.py
"""
Pydantic schemas for structured signal outputs from each analysis module.

These schemas ensure consistent, typed signal outputs that can be:
1. Filtered for null/empty values
2. Serialized efficiently for LLM context
3. Used for cross-module correlation detection
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from enum import Enum


class Severity(str, Enum):
    """Severity levels for issues and alerts."""
    CRITICAL = "critical"
    WARNING = "warning"
    HEALTHY = "healthy"


# =============================================================================
# PERFORMANCE SIGNAL
# =============================================================================

class PerformanceSignal(BaseModel):
    """
    Structured signal from performance/metrics analysis.
    
    Contains: health score, issue counts, primary metrics, and key KPIs.
    """
    health_score: int = Field(..., ge=0, le=100, description="Overall health score 0-100")
    health_grade: str = Field(..., description="Letter grade A/B/C/F")
    critical_issues_count: int = Field(default=0, description="Number of critical issues")
    warning_issues_count: int = Field(default=0, description="Number of warning issues")
    primary_metric: Dict[str, Any] = Field(
        default_factory=dict, 
        description="Primary KPI e.g. {'label': 'CTR', 'value': '0.63%'}"
    )
    spend_total: float = Field(default=0.0, description="Total spend across campaigns")
    campaigns_count: int = Field(default=0, description="Number of campaigns analyzed")
    
    # Additional metrics for correlation detection
    ctr: Optional[float] = Field(default=None, description="Click-through rate as percentage")
    frequency: Optional[float] = Field(default=None, description="Average ad frequency")
    conversions: int = Field(default=0, description="Total conversions")
    impressions: int = Field(default=0, description="Total impressions")
    clicks: int = Field(default=0, description="Total clicks")
    roas: Optional[float] = Field(default=None, description="Return on ad spend")
    cpc: Optional[float] = Field(default=None, description="Cost per click")
    cpm: Optional[float] = Field(default=None, description="Cost per mille (1000 impressions)")



# =============================================================================
# PIXEL SIGNAL
# =============================================================================

class PixelSignal(BaseModel):
    """
    Structured signal from Meta Pixel audit.
    
    Contains: health status, events firing, conversion funnel data.
    """
    is_healthy: bool = Field(default=True, description="Whether pixel is healthy")
    events_firing: List[str] = Field(default_factory=list, description="Events that are firing")
    missing_events: List[str] = Field(default_factory=list, description="Missing essential events")
    conversion_funnel: Optional[Dict[str, float]] = Field(
        default=None, 
        description="Funnel data e.g. {'cart': 70, 'purchase': 20}"
    )
    drop_off_rate: Optional[float] = Field(
        default=None, 
        description="Drop-off percentage in funnel"
    )
    last_fired_days_ago: Optional[int] = Field(
        default=None,
        description="Days since pixel last fired"
    )


# =============================================================================
# SENTIMENT SIGNAL
# =============================================================================

class SentimentSignal(BaseModel):
    """
    Structured signal from sentiment analysis.
    
    Contains: emotion data, health score, top issues.
    """
    has_data: bool = Field(default=False, description="Whether sentiment data exists")
    health_score: int = Field(default=100, ge=0, le=100, description="Sentiment health 0-100")
    dominant_emotion: str = Field(default="neutral", description="Primary emotion detected")
    dominant_zone: str = Field(
        default="neutral", 
        description="Emotion zone: green (positive), yellow (neutral), red (negative)"
    )
    top_issue_category: Optional[str] = Field(
        default=None, 
        description="Top issue category: Price, Quality, Scam, Shipping, etc."
    )
    urgent_actions_count: int = Field(default=0, description="Number of urgent actions needed")
    comments_analyzed: int = Field(default=0, description="Total comments processed")
    controversy_index: float = Field(default=0.0, description="Controversy score 0-1")


# =============================================================================
# CREATIVE SIGNAL
# =============================================================================

class CreativeSignal(BaseModel):
    """
    Structured signal from creative analysis.
    
    Contains: creative counts, issue summary, framework distribution.
    """
    total_creatives: int = Field(default=0, description="Total creatives analyzed")
    issues_found: int = Field(default=0, description="Creatives with issues")
    weak_hooks_count: int = Field(default=0, description="Creatives with weak hooks (CTR < 0.8%)")
    dominant_framework: Optional[str] = Field(
        default=None, 
        description="Most used framework: PAS, AIDA, UGC, BEFORE_AFTER, etc."
    )
    ugc_ratio: float = Field(
        default=0.0, 
        ge=0, 
        le=100, 
        description="Percentage of UGC creatives"
    )
    frameworks_distribution: Dict[str, int] = Field(
        default_factory=dict,
        description="Framework usage counts"
    )


# =============================================================================
# DIAGNOSTIC SIGNAL
# =============================================================================

class DiagnosticSignal(BaseModel):
    """
    Structured signal from rules engine diagnostics and LLM deep diagnosis.
    
    Contains: issue counts, top issues with fixes, and overall assessment.
    """
    total_issues: int = Field(default=0, description="Total issues detected")
    critical_issues: List[Dict[str, str]] = Field(
        default_factory=list, 
        description="Top critical issues e.g. [{'issue': 'High CPC', 'fix': '...'}]"
    )
    warning_issues: List[Dict[str, str]] = Field(
        default_factory=list, 
        description="Top warning issues"
    )
    overall_assessment: Optional[str] = Field(
        default=None,
        description="LLM overall structural and diagnostic assessment"
    )


# =============================================================================
# DEMOGRAPHIC SIGNAL
# =============================================================================

class DemographicSignal(BaseModel):
    """
    Structured signal from audience demographics analysis.
    
    Contains: top segments by spend/reach and efficiency outliers.
    """
    has_data: bool = Field(default=False, description="Whether demographics data exists")
    top_age_group: Optional[str] = Field(default=None, description="Age group with most spend/reach")
    top_gender: Optional[str] = Field(default=None, description="Gender with most spend/reach")
    top_country: Optional[str] = Field(default=None, description="Country with most spend/reach")
    top_platform: Optional[str] = Field(default=None, description="Platform with most spend/reach")
    
    # Efficiency metrics
    most_efficient_segment: Optional[str] = Field(default=None, description="Segment with best CTR/ROAS")
    least_efficient_segment: Optional[str] = Field(default=None, description="Segment with worst CTR/ROAS")
    
    total_records: int = Field(default=0, description="Total demographic breakdown records")


# =============================================================================
# COMPETITOR SIGNAL
# =============================================================================

class CompetitorSignal(BaseModel):
    """
    Structured signal from competitor analysis.
    """
    has_data: bool = Field(default=False, description="Whether competitor data exists")
    search_term: Optional[str] = Field(default=None, description="Industry search term used")
    recommendations: Optional[str] = Field(default=None, description="LLM-generated competitor optimization recommendations")


# =============================================================================
# TREND SIGNAL
# =============================================================================

class TrendSignal(BaseModel):
    """
    Structured signal from historical trend analysis.
    """
    has_data: bool = Field(default=False, description="Whether trend data exists")
    campaigns_analyzed: int = Field(default=0, description="Number of campaigns with trend data")
    trend_summary: Optional[str] = Field(default=None, description="Summary of metric changes (e.g., CTR up, CPC down)")


# =============================================================================
# DOCUMENT SIGNAL
# =============================================================================

class DocumentSignal(BaseModel):
    """
    Structured signal from uploaded user documents.
    """
    has_data: bool = Field(default=False, description="Whether user provided document context exists")
    document_type: Optional[str] = Field(default=None, description="Type of document (e.g. brand guidelines, targeting)")
    intents: List[str] = Field(default_factory=list, description="Extracted intents from the document")

class DemographicSignal(BaseModel):
    """
    Structured signal from audience demographics analysis.
    
    Contains: top segments by spend/reach and efficiency outliers.
    """
    has_data: bool = Field(default=False, description="Whether demographics data exists")
    top_age_group: Optional[str] = Field(default=None, description="Age group with most spend/reach")
    top_gender: Optional[str] = Field(default=None, description="Gender with most spend/reach")
    top_country: Optional[str] = Field(default=None, description="Country with most spend/reach")
    top_platform: Optional[str] = Field(default=None, description="Platform with most spend/reach")
    
    # Efficiency metrics
    most_efficient_segment: Optional[str] = Field(default=None, description="Segment with best CTR/ROAS")
    least_efficient_segment: Optional[str] = Field(default=None, description="Segment with worst CTR/ROAS")
    
    total_records: int = Field(default=0, description="Total demographic breakdown records")


# =============================================================================
# AGGREGATED SIGNALS (Main Container)
# =============================================================================

class AggregatedSignals(BaseModel):
    """
    Container for all module signals with correlation detection.
    
    This is the main structure passed to the LLM for context-aware responses.
    Null signals are automatically excluded from LLM context.
    """
    performance: Optional[PerformanceSignal] = None
    pixel: Optional[PixelSignal] = None
    sentiment: Optional[SentimentSignal] = None
    creative: Optional[CreativeSignal] = None
    diagnostics: Optional[DiagnosticSignal] = None
    demographics: Optional[DemographicSignal] = None
    competitor: Optional[CompetitorSignal] = None
    trends: Optional[TrendSignal] = None
    document: Optional[DocumentSignal] = None
    correlations: List[str] = Field(
        default_factory=list, 
        description="Detected cross-module correlations"
    )
    
    def to_llm_context(self) -> str:
        """
        Convert aggregated signals to a concise, LLM-friendly string.
        
        Only includes non-null signals to save tokens.
        Returns a structured text block for LLM prompt injection.
        """
        sections = []
        
        # Performance section
        if self.performance:
            perf = self.performance
            primary = perf.primary_metric
            primary_str = f"{primary.get('label', 'N/A')}: {primary.get('value', 'N/A')}" if primary else ""
            sections.append(
                f"📊 PERFORMANCE: Score {perf.health_score}/100 ({perf.health_grade}), "
                f"{perf.critical_issues_count} critical + {perf.warning_issues_count} warnings. "
                f"{primary_str}"
            )
        
        # Demographics section
        if self.demographics and self.demographics.has_data:
            demo = self.demographics
            top_segments = []
            if demo.top_age_group: top_segments.append(f"Age: {demo.top_age_group}")
            if demo.top_gender: top_segments.append(f"Gender: {demo.top_gender}")
            if demo.top_platform: top_segments.append(f"Platform: {demo.top_platform}")
            
            sections.append(
                f"👥 DEMOGRAPHICS: Top segments: {', '.join(top_segments)}. "
                f"Efficiency: Best on {demo.most_efficient_segment or 'N/A'}, "
                f"Worst on {demo.least_efficient_segment or 'N/A'}."
            )

        # Pixel section
        if self.pixel:
            pix = self.pixel
            if pix.conversion_funnel:
                funnel = pix.conversion_funnel
                cart = funnel.get('cart', funnel.get('AddToCart', 0))
                purchase = funnel.get('purchase', funnel.get('Purchase', 0))
                sections.append(
                    f"🔌 PIXEL: {'Healthy' if pix.is_healthy else 'Issues detected'}. "
                    f"Funnel: Cart {cart}% → Purchase {purchase}%"
                    f"{f', drop-off {pix.drop_off_rate}%' if pix.drop_off_rate else ''}"
                )
            elif pix.missing_events:
                sections.append(
                    f"🔌 PIXEL: Missing events: {', '.join(pix.missing_events[:3])}"
                )
        
        # Sentiment section
        if self.sentiment and self.sentiment.has_data:
            sent = self.sentiment
            sections.append(
                f"💬 SENTIMENT: {sent.dominant_emotion} ({sent.dominant_zone} zone), "
                f"health {sent.health_score}/100, {sent.comments_analyzed} comments analyzed. "
                f"{f'Top issue: {sent.top_issue_category}' if sent.top_issue_category else ''}"
            )
        
        # Creative section
        if self.creative and self.creative.total_creatives > 0:
            cre = self.creative
            sections.append(
                f"🎨 CREATIVE: {cre.issues_found}/{cre.total_creatives} need attention, "
                f"{cre.weak_hooks_count} weak hooks. "
                f"{f'Dominant style: {cre.dominant_framework}' if cre.dominant_framework else ''}"
            )
            
        # Diagnostics (Deep Diagnosis) section
        if self.diagnostics and (self.diagnostics.total_issues > 0 or self.diagnostics.overall_assessment):
            diag = self.diagnostics
            diag_str = f"🩺 DIAGNOSTICS: {diag.total_issues} issues detected. "
            if diag.overall_assessment:
                diag_str += f"Assessment: {diag.overall_assessment[:150]}... "
            if diag.critical_issues:
                top_issue = diag.critical_issues[0].get('issue', '')
                diag_str += f"Top issue: {top_issue}"
            sections.append(diag_str)
            
        # Competitor section
        if self.competitor and self.competitor.has_data:
            comp = self.competitor
            term_str = f" for '{comp.search_term}'" if comp.search_term else ""
            rec_str = comp.recommendations[:150] + "..." if comp.recommendations and len(comp.recommendations) > 150 else (comp.recommendations or "")
            sections.append(
                f"⚔️ COMPETITORS{term_str}: {rec_str}"
            )
            
        # Trends section
        if self.trends and self.trends.has_data:
            trend = self.trends
            sections.append(
                f"📈 TRENDS: Evaluated {trend.campaigns_analyzed} campaigns. {trend.trend_summary or ''}"
            )
            
        # Document section
        if self.document and self.document.has_data:
            doc = self.document
            sections.append(
                f"📄 USER DOCUMENT context active. Type: {doc.document_type or 'Unknown'}. Intents: {', '.join(doc.intents[:3])}"
            )
        
        # Correlations section (most valuable for LLM)
        if self.correlations:
            sections.append(
                f"🔗 CORRELATIONS: {' | '.join(self.correlations)}"
            )
        
        return "\n".join(sections) if sections else "No significant signals detected."
    
    def get_active_signal_count(self) -> int:
        """Count how many signals have data."""
        count = 0
        if self.performance: count += 1
        if self.pixel: count += 1
        if self.sentiment and self.sentiment.has_data: count += 1
        if self.creative and self.creative.total_creatives > 0: count += 1
        if self.diagnostics and self.diagnostics.total_issues > 0: count += 1
        if self.demographics and self.demographics.has_data: count += 1
        if self.competitor and self.competitor.has_data: count += 1
        if self.trends and self.trends.has_data: count += 1
        if self.document and self.document.has_data: count += 1
        return count
