# agents/tools/analysis/signals/signal_aggregator.py
"""
Signal Aggregator for Spotnxt AI Agent.

This module collects structured signals from each analysis module's output
stored in AgentState, filters null/empty signals, and detects cross-module
correlations for enhanced LLM context.

Usage:
    from agents.tools.analysis.signals import SignalAggregator
    
    aggregated = SignalAggregator.aggregate(state)
    llm_context = aggregated.to_llm_context()
"""

import logging
from typing import Dict, Any, List, Optional

from .signal_schemas import (
    AggregatedSignals,
    PerformanceSignal,
    PixelSignal,
    SentimentSignal,
    CreativeSignal,
    DiagnosticSignal,
    DemographicSignal,
    CompetitorSignal,
    TrendSignal,
    DocumentSignal,
)

logger = logging.getLogger(__name__)


class SignalAggregator:
    """
    Collects and aggregates signals from AgentState.
    
    Each extract_* method safely extracts structured signals from the
    corresponding module's output in state. Returns None if data is
    missing or invalid (nulls are filtered in LLM context).
    """
    
    # =========================================================================
    # PERFORMANCE SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_performance_signal(state: Dict[str, Any]) -> Optional[PerformanceSignal]:
        """
        Extract performance signal from ai_generated_report.
        
        Source: insights_generator.py output
        """
        report = state.get("ai_generated_report") or {}
        summary = report.get("summary", {})
        issues = report.get("issues", [])
        data_table = report.get("data_table", [])
        
        if not summary or not data_table:
            logger.debug("📊 [SIGNALS] No performance summary or data_table in state")
            return None
        
        # Count issues by severity
        critical = len([i for i in issues if i.get("severity", "").lower() == "critical"])
        warnings = len([i for i in issues if i.get("severity", "").lower() == "warning"])
        
        # Extract metrics from data table
        primary_metric = {}
        total_spend = 0.0
        total_impressions = 0
        total_clicks = 0
        total_conversions = 0
        avg_frequency = None
        avg_ctr = None
        avg_roas = None
        avg_cpc = None
        avg_cpm = None
        
        if data_table:
            first = data_table[0]
            primary_metric = {
                "label": first.get("primary_label", "CTR"),
                "value": first.get("primary_value", "N/A"),
            }
            
            # Aggregate metrics across campaigns
            frequencies = []
            ctrs = []
            roas_values = []
            cpc_values = []
            cpm_values = []
            
            for row in data_table:
                # Spend
                spend_str = row.get("spend", "$0")
                try:
                    total_spend += float(spend_str.replace("$", "").replace(",", ""))
                except (ValueError, AttributeError):
                    pass
                
                # Impressions
                total_impressions += int(row.get("impressions") or 0)
                
                # Conversions
                total_conversions += int(row.get("conversions") or 0)
                
                # Frequency (average)
                freq_str = row.get("frequency", "0")
                try:
                    freq = float(freq_str)
                    if freq > 0:
                        frequencies.append(freq)
                except (ValueError, TypeError):
                    pass
                
                # CTR
                ctr_str = row.get("ctr", "0%")
                try:
                    ctr = float(str(ctr_str).replace("%", ""))
                    ctrs.append(ctr)
                except (ValueError, TypeError):
                    pass
                
                # ROAS
                roas_str = row.get("roas", "0x")
                try:
                    roas = float(str(roas_str).replace("x", ""))
                    roas_values.append(roas)
                except (ValueError, TypeError):
                    pass
                
                # CPC
                cpc_str = row.get("cpc", "$0")
                try:
                    cpc = float(str(cpc_str).replace("$", "").replace(",", ""))
                    cpc_values.append(cpc)
                except (ValueError, TypeError):
                    pass
                
                # CPM
                cpm_str = row.get("cpm", "$0")
                try:
                    cpm = float(str(cpm_str).replace("$", "").replace(",", ""))
                    cpm_values.append(cpm)
                except (ValueError, TypeError):
                    pass
            
            # Calculate averages
            if frequencies:
                avg_frequency = sum(frequencies) / len(frequencies)
            if ctrs:
                avg_ctr = sum(ctrs) / len(ctrs)
            if roas_values:
                avg_roas = sum(roas_values) / len(roas_values)
            if cpc_values:
                avg_cpc = sum(cpc_values) / len(cpc_values)
            if cpm_values:
                avg_cpm = sum(cpm_values) / len(cpm_values)
            
            # Calculate clicks from impressions and CTR
            if avg_ctr and total_impressions > 0:
                total_clicks = int(total_impressions * avg_ctr / 100)
        
        return PerformanceSignal(
            health_score=summary.get("health_score", 0),
            health_grade=summary.get("health_grade", "F"),
            critical_issues_count=critical,
            warning_issues_count=warnings,
            primary_metric=primary_metric,
            spend_total=total_spend,
            campaigns_count=len(data_table),
            ctr=avg_ctr,
            frequency=avg_frequency,
            conversions=total_conversions,
            impressions=total_impressions,
            clicks=total_clicks,
            roas=avg_roas,
            cpc=avg_cpc,
            cpm=avg_cpm,
        )
    
    # =========================================================================
    # PIXEL SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_pixel_signal(state: Dict[str, Any]) -> Optional[PixelSignal]:
        """
        Extract pixel signal from pixel_data or meta_pixel_data.
        """
        pixel = state.get("pixel_data") or state.get("meta_pixel_data") or {}
        
        if not pixel:
            logger.debug("🔌 [SIGNALS] No pixel data in state")
            return None
        
        # Support both flat pixel dict and nested pixel_data dict
        if "pixels" in pixel and isinstance(pixel["pixels"], list) and len(pixel["pixels"]) > 0:
            first_pixel = pixel["pixels"][0]
            health = first_pixel.get("health_analysis", {})
            events_firing = health.get("events_firing", [])
            missing_events = health.get("missing_essential_events", [])
            is_healthy = health.get("is_healthy", True)
            last_fired = health.get("days_since_last_fire")
            funnel_data = None
            drop_off_rate = None
        else:
            events_firing = pixel.get("events_firing", [])
            missing_events = pixel.get("missing_events", [])
            is_healthy = pixel.get("is_healthy", True)
            last_fired = pixel.get("last_fired_days_ago")
            funnel_data = pixel.get("funnel_data") or pixel.get("conversion_funnel")
            drop_off_rate = pixel.get("drop_off_rate", 30.0 if missing_events else 0.0)

        return PixelSignal(
            is_healthy=is_healthy,
            events_firing=events_firing,
            missing_events=missing_events,
            conversion_funnel=funnel_data,
            drop_off_rate=drop_off_rate,
            last_fired_days_ago=last_fired
        )
    
    # =========================================================================
    # SENTIMENT SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_sentiment_signal(state: Dict[str, Any]) -> Optional[SentimentSignal]:
        """
        Extract sentiment signal from sentiment_data.
        """
        sentiment = state.get("sentiment_data") or {}
        
        if not sentiment or sentiment.get("message"):
            logger.debug("💬 [SIGNALS] No sentiment data or skipped")
            return None
        
        stats = sentiment.get("stats", {})
        comments_analyzed = stats.get("comments_analyzed") or sentiment.get("total_comments") or sentiment.get("comments_analyzed", 0)
        
        if comments_analyzed == 0:
            logger.debug("💬 [SIGNALS] No comments analyzed")
            return None
        
        top_issues = sentiment.get("top_issues", [])
        top_category = sentiment.get("top_issue")
        if not top_category and top_issues and len(top_issues) > 0:
            top_category = top_issues[0].get("category")
        
        return SentimentSignal(
            has_data=True,
            health_score=sentiment.get("health_score") or sentiment.get("ad_health_score", 100),
            dominant_emotion=sentiment.get("dominant_emotion", "neutral"),
            dominant_zone=sentiment.get("emotion_zone") or sentiment.get("dominant_zone", "neutral"),
            top_issue_category=top_category,
            urgent_actions_count=sentiment.get("urgent_actions_needed") or len(sentiment.get("urgent_actions", [])),
            comments_analyzed=comments_analyzed,
            controversy_index=sentiment.get("controversy_index", 0.0),
        )
    
    # =========================================================================
    # CREATIVE SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_creative_signal(state: Dict[str, Any]) -> Optional[CreativeSignal]:
        """
        Extract creative signal from creatives list or creative_data object.
        """
        creatives = state.get("creatives")
        creative_data = state.get("creative_data")
        
        if not creatives and not creative_data:
            logger.debug("🎨 [SIGNALS] No creatives in state")
            return None
            
        if not creatives and isinstance(creative_data, dict):
            return CreativeSignal(
                total_creatives=creative_data.get("total_creatives", 0),
                issues_found=creative_data.get("issues_detected") or creative_data.get("issues_found", 0),
                weak_hooks_count=creative_data.get("weak_hooks", 0),
                dominant_framework=creative_data.get("dominant_framework"),
                ugc_ratio=creative_data.get("ugc_ratio", 0.0),
                frameworks_distribution=creative_data.get("framework_usage", {})
            )
        
        if not creatives:
            return None
        
        issues_count = 0
        weak_hooks = 0
        frameworks: Dict[str, int] = {}
        
        for c in creatives:
            audit = c.get("audit", {})
            if audit and audit.get("issue"):
                issues_count += 1
            
            ctr = c.get("ctr", 0)
            if ctr is not None:
                try:
                    ctr_float = float(ctr) if isinstance(ctr, (int, float)) else 0
                    if ctr_float < 0.8:
                        weak_hooks += 1
                except (ValueError, TypeError):
                    pass
            
            framework = c.get("framework", "Unknown")
            frameworks[framework] = frameworks.get(framework, 0) + 1
        
        dominant_framework = max(frameworks, key=frameworks.get) if frameworks else None
        ugc_count = frameworks.get("UGC", 0)
        ugc_ratio = (ugc_count / len(creatives) * 100) if creatives else 0
        
        return CreativeSignal(
            total_creatives=len(creatives),
            issues_found=issues_count,
            weak_hooks_count=weak_hooks,
            dominant_framework=dominant_framework,
            ugc_ratio=round(ugc_ratio, 1),
            frameworks_distribution=frameworks,
        )
    
    # =========================================================================
    # DIAGNOSTIC SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_diagnostic_signal(state: Dict[str, Any]) -> Optional[DiagnosticSignal]:
        """
        Extract diagnostic signal from deep_diagnosis (preferred) or objective_aware_issues (legacy).
        """
        deep = state.get("deep_diagnosis", {})
        legacy_issues = state.get("objective_aware_issues", [])
        
        issues = []
        overall_assessment = None
        
        if isinstance(deep, dict) and (deep.get("diagnosed_issues") or deep.get("overall_assessment")):
            issues = deep.get("diagnosed_issues", [])
            overall_assessment = deep.get("overall_assessment")
        else:
            issues = legacy_issues
        
        if not issues and not overall_assessment:
            logger.debug("🔍 [SIGNALS] No diagnostic issues in state - System Healthy")
            return DiagnosticSignal(
                total_issues=0,
                critical_issues=[],
                warning_issues=[],
                overall_assessment=None
            )
        
        # Separate by severity, limit to top 3 each for token efficiency
        critical = [
            {"issue": i.get("issue", ""), "fix": i.get("fix", "")}
            for i in issues
            if str(i.get("severity", "")).lower() == "critical"
        ][:3]
        
        warnings = [
            {"issue": i.get("issue", ""), "fix": i.get("fix", "")}
            for i in issues
            if str(i.get("severity", "")).lower() == "warning"
        ][:3]
        
        return DiagnosticSignal(
            total_issues=len(issues),
            critical_issues=critical,
            warning_issues=warnings,
            overall_assessment=overall_assessment
        )
    
    # =========================================================================
    # DEMOGRAPHIC SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_demographic_signal(state: Dict[str, Any]) -> Optional[DemographicSignal]:
        """
        Extract demographic signal from audience_demographics.
        
        Source: meta_ads_audit.py (from DB/API)
        """
        demo_data = state.get("audience_demographics_list") or []
        
        if not demo_data:
            logger.debug("👥 [SIGNALS] No demographics data in state")
            return DemographicSignal(
                has_data=False,
                top_age_group=None,
                top_gender=None,
                top_country=None,
                top_platform=None,
                most_efficient_segment=None,
                least_efficient_segment=None,
                total_records=0
            )
        
        # Breakdown buckets
        spend_by_type = {} # {type: {value: spend}}
        efficiency_by_segment = [] # list of (label, ctr)
        
        for record in demo_data:
            # Handle both object and dict (SQLAlchemy results vs mock dicts)
            is_dict = isinstance(record, dict)
            bd_type = record.get("breakdown_type") if is_dict else getattr(record, "breakdown_type", None)
            bd_value = record.get("breakdown_value") if is_dict else getattr(record, "breakdown_value", None)
            spend = float(record.get("spend") or 0) if is_dict else float(getattr(record, "spend", 0) or 0)
            ctr = float(record.get("ctr") or 0) if is_dict else float(getattr(record, "ctr", 0) or 0)
            
            if not bd_type or not bd_value:
                # Try to infer from common keys (DB format often has type as key itself)
                for possible_type in ["age", "gender", "publisher_platform", "platform", "device_platform", "country", "region"]:
                    val = record.get(possible_type) if is_dict else getattr(record, possible_type, None)
                    if val:
                        bd_type = possible_type
                        bd_value = val
                        break
            
            if not bd_type or not bd_value:
                continue
                
            # Aggregate spend by breakdown type
            if bd_type not in spend_by_type:
                spend_by_type[bd_type] = {}
            spend_by_type[bd_type][bd_value] = spend_by_type[bd_type].get(bd_value, 0) + spend
            
            # Collect efficiency metrics (only for meaningful segments)
            if spend > 10: # Minimum spend filter to avoid noise
                efficiency_by_segment.append((f"{bd_type}: {bd_value}", ctr))
        
        # Find top segments by spend for each type
        top_age = None
        top_gender = None
        top_country = None
        top_platform = None
        
        if "age" in spend_by_type:
            top_age = max(spend_by_type["age"], key=spend_by_type["age"].get)
        if "gender" in spend_by_type:
            top_gender = max(spend_by_type["gender"], key=spend_by_type["gender"].get)
        if "country" in spend_by_type:
            top_country = max(spend_by_type["country"], key=spend_by_type["country"].get)
        if "publisher_platform" in spend_by_type:
            top_platform = max(spend_by_type["publisher_platform"], key=spend_by_type["publisher_platform"].get)
            
        # Find efficiency outliers
        best_segment = None
        worst_segment = None
        
        if efficiency_by_segment:
            efficiency_by_segment.sort(key=lambda x: x[1], reverse=True)
            best_segment = efficiency_by_segment[0][0]
            worst_segment = efficiency_by_segment[-1][0]
            
        return DemographicSignal(
            has_data=True,
            top_age_group=top_age,
            top_gender=top_gender,
            top_country=top_country,
            top_platform=top_platform,
            most_efficient_segment=best_segment,
            least_efficient_segment=worst_segment,
            total_records=len(demo_data)
        )
    
    # =========================================================================
    # COMPETITOR SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_competitor_signal(state: Dict[str, Any]) -> Optional[CompetitorSignal]:
        recommendations = state.get("competitor_recommendations")
        search_term = state.get("competitor_search_term")
        
        if not recommendations:
            return CompetitorSignal(has_data=False)
            
        # Ignore error messages masquerading as recommendations
        if "encountered an error" in str(recommendations).lower() or "missing meta_access_token" in str(recommendations).lower():
            return CompetitorSignal(has_data=False)
            
        return CompetitorSignal(
            has_data=True,
            search_term=search_term,
            recommendations=recommendations
        )

    # =========================================================================
    # TREND SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_trend_signal(state: Dict[str, Any]) -> Optional[TrendSignal]:
        trends = state.get("trend_analysis_results")
        if not trends or not isinstance(trends, dict):
            return TrendSignal(has_data=False)
            
        campaigns_analyzed = len(trends)
        
        trend_summary = []
        overall_ctr_change = 0.0
        overall_cpc_change = 0.0
        
        for c_id, metrics in trends.items():
            if 'ctr' in metrics and isinstance(metrics['ctr'], dict):
                overall_ctr_change += metrics['ctr'].get('change_percent', 0.0)
            if 'cpc' in metrics and isinstance(metrics['cpc'], dict):
                overall_cpc_change += metrics['cpc'].get('change_percent', 0.0)
                
        if campaigns_analyzed > 0:
            avg_ctr = overall_ctr_change / campaigns_analyzed
            avg_cpc = overall_cpc_change / campaigns_analyzed
            trend_summary.append(f"Avg CTR change: {avg_ctr:.1f}%")
            trend_summary.append(f"Avg CPC change: {avg_cpc:.1f}%")
            
        return TrendSignal(
            has_data=True,
            campaigns_analyzed=campaigns_analyzed,
            trend_summary=", ".join(trend_summary)
        )

    # =========================================================================
    # DOCUMENT SIGNAL EXTRACTION
    # =========================================================================
    
    @staticmethod
    def extract_document_signal(state: Dict[str, Any]) -> Optional[DocumentSignal]:
        doc = state.get("document_understanding")
        if not doc or not isinstance(doc, dict):
            return DocumentSignal(has_data=False)
            
        return DocumentSignal(
            has_data=True,
            document_type=doc.get("document_type"),
            intents=doc.get("detected_intents", [])
        )

    # =========================================================================
    # CORRELATION DETECTION
    # =========================================================================
    
    @staticmethod
    def detect_correlations(signals: AggregatedSignals) -> List[str]:
        """
        Detect cross-module correlations for deeper insights.
        
        These correlations help the LLM understand relationships between
        different performance aspects, enabling more actionable advice.
        """
        correlations = []
        
        # -----------------------------------------------------------------
        # Correlation 1: Negative sentiment + specific complaint category
        # -----------------------------------------------------------------
        if signals.sentiment and signals.sentiment.has_data:
            if signals.sentiment.dominant_zone == "red":
                category = signals.sentiment.top_issue_category
                if category:
                    if category in ["Price", "Scam"]:
                        correlations.append(
                            f"Negative sentiment about {category.lower()} - "
                            f"review pricing and value proposition"
                        )
                    elif category == "Quality":
                        correlations.append(
                            f"Quality complaints detected - "
                            f"address product/service expectations"
                        )
                    elif category == "Shipping":
                        correlations.append(
                            f"Shipping/delivery frustrations - "
                            f"update delivery estimates or logistics"
                        )
        
        # -----------------------------------------------------------------
        # Correlation 2: Creative issues + low CTR (Banner Blindness)
        # -----------------------------------------------------------------
        if signals.creative and signals.performance:
            # Check if there are creative issues
            has_creative_issues = signals.creative.issues_found > 0 or signals.creative.weak_hooks_count > 0
            
            if has_creative_issues:
                # Get CTR from primary metric or check for banner blindness in diagnostics
                ctr_value = None
                primary = signals.performance.primary_metric
                
                # Check if CTR is the primary metric
                if primary.get("label") == "CTR":
                    ctr_str = primary.get("value", "")
                    if "%" in str(ctr_str):
                        try:
                            ctr_value = float(str(ctr_str).replace("%", ""))
                        except (ValueError, TypeError):
                            pass
                
                # Check diagnostics for banner blindness or low CTR issues
                if signals.diagnostics:
                    has_banner_blindness = any(
                        "banner blindness" in str(i.get("issue", "")).lower() or
                        "low ctr" in str(i.get("issue", "")).lower() or
                        "weak hook" in str(i.get("issue", "")).lower()
                        for i in signals.diagnostics.critical_issues
                    )
                    
                    if has_banner_blindness:
                        correlations.append(
                            f"Banner blindness detected with {signals.creative.issues_found} creative issues - "
                            f"switch to UGC style 'ugly ads' to break scroll pattern"
                        )
                    elif ctr_value is not None and ctr_value < 1.0:
                        correlations.append(
                            f"Low CTR ({ctr_value}%) with {signals.creative.issues_found} creative issues - "
                            f"improve first 3 seconds of creatives"
                        )
        
        # -----------------------------------------------------------------
        # Correlation 3: Pixel funnel drop-off + ROAS issues
        # -----------------------------------------------------------------
        if signals.pixel and signals.pixel.drop_off_rate:
            if signals.pixel.drop_off_rate > 30:
                # Check if ROAS is an issue
                if signals.diagnostics:
                    roas_issue = any(
                        "roas" in str(i.get("issue", "")).lower()
                        for i in signals.diagnostics.critical_issues
                    )
                    if roas_issue:
                        correlations.append(
                            f"High cart-to-purchase drop-off ({signals.pixel.drop_off_rate}%) "
                            f"explains low ROAS - optimize checkout flow"
                        )
        
        # -----------------------------------------------------------------
        # Correlation 4: Missing pixel events + conversion tracking
        # -----------------------------------------------------------------
        if signals.pixel and signals.pixel.missing_events:
            missing = signals.pixel.missing_events
            if "Purchase" in missing or "Lead" in missing:
                correlations.append(
                    f"Missing {', '.join(missing[:2])} pixel events - "
                    f"conversion tracking incomplete"
                )
        
        # -----------------------------------------------------------------
        # Correlation 5: High CPC + creative fatigue
        # -----------------------------------------------------------------
        if signals.diagnostics and signals.creative:
            cpc_issue = any(
                "cpc" in str(i.get("issue", "")).lower()
                for i in signals.diagnostics.critical_issues
            )
            if cpc_issue and signals.creative.issues_found > 0:
                correlations.append(
                    f"High CPC with creative issues - "
                    f"refresh creatives to improve relevance score"
                )
        
        # -----------------------------------------------------------------
        # Correlation 6: Sentiment controversy + engagement
        # -----------------------------------------------------------------
        if signals.sentiment and signals.sentiment.has_data:
            if signals.sentiment.controversy_index > 0.5:
                correlations.append(
                    f"High controversy index ({signals.sentiment.controversy_index:.1f}) - "
                    f"ad is polarizing, consider moderating comments"
                )
        
        # -----------------------------------------------------------------
        # Correlation 7: High Frequency + Low CTR (Audience Fatigue)
        # -----------------------------------------------------------------
        if signals.performance:
            freq = signals.performance.frequency
            ctr = signals.performance.ctr
            
            if freq is not None and ctr is not None:
                if freq > 3.0 and ctr < 1.0:
                    correlations.append(
                        f"High frequency ({freq:.1f}) with low CTR ({ctr:.2f}%) - "
                        f"audience fatigued, expand targeting or refresh creatives"
                    )
        
        # -----------------------------------------------------------------
        # Correlation 8: Good CTR + Low Conversions (Landing Page Issue)
        # -----------------------------------------------------------------
        if signals.performance:
            ctr = signals.performance.ctr
            conversions = signals.performance.conversions
            clicks = signals.performance.clicks
            
            if ctr is not None and clicks > 0 and conversions == 0:
                if ctr >= 1.0:
                    correlations.append(
                        f"Good CTR ({ctr:.2f}%) but 0 conversions - "
                        f"landing page issue, check offer/LP alignment"
                    )
            elif ctr is not None and clicks > 50 and conversions > 0:
                conversion_rate = (conversions / clicks) * 100
                if ctr >= 1.0 and conversion_rate < 1.0:
                    correlations.append(
                        f"Good CTR ({ctr:.2f}%) but low conversion rate ({conversion_rate:.1f}%) - "
                        f"landing page may not match ad promise"
                    )
        
        # -----------------------------------------------------------------
        # Correlation 9: High Spend + Low Results (Budget Waste)
        # -----------------------------------------------------------------
        if signals.performance:
            spend = signals.performance.spend_total
            conversions = signals.performance.conversions
            ctr = signals.performance.ctr
            
            if spend > 100 and conversions == 0 and ctr is not None and ctr < 0.5:
                correlations.append(
                    f"${spend:.0f} spent with 0 conversions and {ctr:.2f}% CTR - "
                    f"pause underperforming ads, budget being wasted"
                )
        
        # -----------------------------------------------------------------
        # Correlation 10: Low ROAS + High Spend (Investment Not Returning)
        # -----------------------------------------------------------------
        if signals.performance:
            roas = signals.performance.roas
            spend = signals.performance.spend_total
            
            if roas is not None and spend > 50:
                if roas == 0:
                    correlations.append(
                        f"${spend:.0f} spent with 0x ROAS - "
                        f"no revenue generated, review conversion tracking or offer"
                    )
                elif roas < 1.0:
                    correlations.append(
                        f"ROAS {roas:.2f}x on ${spend:.0f} spend - "
                        f"losing money on ads, improve targeting or creative"
                    )
        
        # -----------------------------------------------------------------
        # Correlation 11: Competitor + Performance
        # -----------------------------------------------------------------
        if signals.competitor and signals.competitor.has_data and signals.performance:
            spend = signals.performance.spend_total
            if spend > 0 and signals.performance.roas is not None and signals.performance.roas < 1.0:
                term = signals.competitor.search_term or "your industry"
                correlations.append(
                    f"Low ROAS ({signals.performance.roas:.2f}x) while competitors are active on '{term}' - "
                    f"review competitor ad copy to regain market share"
                )
                
        # -----------------------------------------------------------------
        # Correlation 12: Trend + Creative (Creative Fatigue)
        # -----------------------------------------------------------------
        if signals.trends and signals.trends.has_data and signals.creative:
            if signals.creative.issues_found > 0 or signals.creative.weak_hooks_count > 0:
                if signals.trends.trend_summary and "CTR change: -" in signals.trends.trend_summary:
                    correlations.append(
                        f"CTR trending downward with {signals.creative.issues_found} creative issues - "
                        f"strong indicator of creative fatigue, urgent refresh needed"
                    )
                    
        # -----------------------------------------------------------------
        # Correlation 13: Document + Diagnosis (Brand/Rule Violation)
        # -----------------------------------------------------------------
        if signals.document and signals.document.has_data and signals.diagnostics:
            if signals.diagnostics.critical_issues:
                doc_type = signals.document.document_type or "uploaded guidelines"
                correlations.append(
                    f"Critical structural issues detected while '{doc_type}' context is active - "
                    f"ensure fixes comply with provided constraints"
                )
                
        # -----------------------------------------------------------------
        # Correlation 14: Deep Diagnosis + Performance
        # -----------------------------------------------------------------
        if signals.diagnostics and signals.diagnostics.overall_assessment and signals.performance:
            if signals.performance.health_score < 70:
                correlations.append(
                    f"Poor health score ({signals.performance.health_score}) aligned with LLM Root Cause: "
                    f"prioritize addressing structural issues over bid adjustments"
                )
                
        return correlations
    
    # =========================================================================
    # MAIN AGGREGATION METHOD
    # =========================================================================
    
    @classmethod
    def aggregate(cls, state: Dict[str, Any]) -> AggregatedSignals:
        """
        Main entry point: aggregate all signals from AgentState.
        
        Collects signals from each module, detects cross-module correlations,
        and returns a structured AggregatedSignals object.
        
        Args:
            state: The AgentState dictionary containing all module outputs
            
        Returns:
            AggregatedSignals with all non-null signals and correlations
        """
        logger.info("📊 [SIGNALS] Starting signal aggregation...")
        
        # Extract signals from each module
        performance = cls.extract_performance_signal(state)
        pixel = cls.extract_pixel_signal(state)
        sentiment = cls.extract_sentiment_signal(state)
        creative = cls.extract_creative_signal(state)
        diagnostics = cls.extract_diagnostic_signal(state)
        demographics = cls.extract_demographic_signal(state)
        competitor = cls.extract_competitor_signal(state)
        trends = cls.extract_trend_signal(state)
        document = cls.extract_document_signal(state)
        
        # Log individual signal status
        logger.info(f"📊 [SIGNALS] Performance: {'✅ Active' if performance else '❌ Null'}"
                   f"{f' (score: {performance.health_score}, CTR: {performance.ctr}%, ROAS: {performance.roas}x)' if performance else ''}")
        logger.info(f"📊 [SIGNALS] Demographics: {'✅ Active' if (demographics and demographics.has_data) else '❌ Null'}"
                   f"{f' (top: {demographics.top_age_group}, {demographics.top_gender}, {demographics.top_platform})' if (demographics and demographics.has_data) else ''}")
        logger.info(f"📊 [SIGNALS] Pixel: {'✅ Active' if pixel else '❌ Null'}"
                   f"{f' (healthy: {pixel.is_healthy}, missing: {len(pixel.missing_events)})' if pixel else ''}")
        logger.info(f"📊 [SIGNALS] Sentiment: {'✅ Active' if (sentiment and sentiment.has_data) else '❌ Null'}"
                   f"{f' (emotion: {sentiment.dominant_emotion}, zone: {sentiment.dominant_zone})' if (sentiment and sentiment.has_data) else ''}")
        logger.info(f"📊 [SIGNALS] Creative: {'✅ Active' if (creative and creative.total_creatives > 0) else '❌ Null'}"
                   f"{f' (creatives: {creative.total_creatives}, issues: {creative.issues_found})' if (creative and creative.total_creatives > 0) else ''}")
        logger.info(f"📊 [SIGNALS] Diagnostics: {'✅ Active' if (diagnostics and (diagnostics.total_issues > 0 or diagnostics.overall_assessment)) else '❌ Null'}"
                   f"{f' (issues: {diagnostics.total_issues}, critical: {len(diagnostics.critical_issues)})' if (diagnostics and diagnostics.total_issues > 0) else ''}")
        logger.info(f"📊 [SIGNALS] Competitor: {'✅ Active' if (competitor and competitor.has_data) else '❌ Null'}")
        logger.info(f"📊 [SIGNALS] Trends: {'✅ Active' if (trends and trends.has_data) else '❌ Null'}")
        logger.info(f"📊 [SIGNALS] Document: {'✅ Active' if (document and document.has_data) else '❌ Null'}")
        
        # Build initial signals object
        signals = AggregatedSignals(
            performance=performance,
            pixel=pixel,
            sentiment=sentiment,
            creative=creative,
            diagnostics=diagnostics,
            demographics=demographics,
            competitor=competitor,
            trends=trends,
            document=document,
        )
        
        # Detect cross-module correlations
        signals.correlations = cls.detect_correlations(signals)
        
        # Log correlations
        if signals.correlations:
            logger.info(f"🔗 [CORRELATIONS] Detected {len(signals.correlations)} correlations:")
            for i, corr in enumerate(signals.correlations, 1):
                logger.info(f"🔗 [CORRELATION {i}] {corr}")
        else:
            logger.info("🔗 [CORRELATIONS] No cross-module correlations detected")
        
        # Log summary
        active_count = signals.get_active_signal_count()
        logger.info(
            f"📊 [SIGNALS] Aggregation complete: {active_count}/9 signals active, "
            f"{len(signals.correlations)} correlations detected"
        )
        
        return signals

