import logging
from typing import List, Dict, Any, Tuple
import json
from services.meta.meta_api import MetaAdsService
from services.llm_api import call_llm_for_json
from schemas.meta.comparison import ComparisonLevel, DiffObject, MetricComparison, AIRecommendation, ComparisonResponse

log = logging.getLogger("comparison_service")

class ComparisonService:
    def __init__(self, meta_api: MetaAdsService):
        self.meta_api = meta_api

    async def compare_entities(self, ad_account_id: str, access_token: str, level: ComparisonLevel, entity_id_a: str, entity_id_b: str):
        # 1. Fetch Configuration Details
        if level == ComparisonLevel.CAMPAIGN:
            config_a = await self.meta_api.get_campaign_details(entity_id_a, access_token)
            config_b = await self.meta_api.get_campaign_details(entity_id_b, access_token)
            metrics_a = await self.meta_api.get_campaign_daily_insights(entity_id_a, access_token)
            metrics_b = await self.meta_api.get_campaign_daily_insights(entity_id_b, access_token)
            
            # Reduce metrics
            agg_metrics_a = self._aggregate_metrics(metrics_a)
            agg_metrics_b = self._aggregate_metrics(metrics_b)
            
            config_diffs = self._diff_dicts(
                config_a, 
                config_b, 
                fields_to_compare=['objective', 'daily_budget', 'lifetime_budget', 'buying_type', 'bid_strategy']
            )

        elif level == ComparisonLevel.ADSET:
            config_a = await self.meta_api.get_adset_details(entity_id_a, access_token)
            config_b = await self.meta_api.get_adset_details(entity_id_b, access_token)
            
            metrics_a_map = await self.meta_api.get_adset_daily_insights(ad_account_id, access_token, [entity_id_a])
            metrics_b_map = await self.meta_api.get_adset_daily_insights(ad_account_id, access_token, [entity_id_b])
            
            agg_metrics_a = self._aggregate_metrics(metrics_a_map.get(entity_id_a, []))
            agg_metrics_b = self._aggregate_metrics(metrics_b_map.get(entity_id_b, []))
            
            config_diffs = self._diff_dicts(
                config_a, 
                config_b, 
                fields_to_compare=['daily_budget', 'lifetime_budget', 'targeting', 'optimization_goal', 'billing_event', 'bid_strategy', 'bid_amount', 'promoted_object']
            )

        else: # AD
            config_a = await self.meta_api.get_ad_details(entity_id_a, access_token)
            config_b = await self.meta_api.get_ad_details(entity_id_b, access_token)
            
            metrics_a_map = await self.meta_api.get_ad_daily_insights(ad_account_id, access_token, [entity_id_a])
            metrics_b_map = await self.meta_api.get_ad_daily_insights(ad_account_id, access_token, [entity_id_b])
            
            agg_metrics_a = self._aggregate_metrics(metrics_a_map.get(entity_id_a, []))
            agg_metrics_b = self._aggregate_metrics(metrics_b_map.get(entity_id_b, []))
            
            # Compare creatives specifically for ads
            creative_a = config_a.get('creative', {})
            creative_b = config_b.get('creative', {})
            
            config_diffs = self._diff_dicts(
                creative_a, 
                creative_b, 
                fields_to_compare=['title', 'body', 'image_hash', 'image_url', 'object_story_spec']
            )

        # 2. Compute Metric Differences
        metric_comparisons = self._compare_metrics(agg_metrics_a, agg_metrics_b)
        
        # 3. AI Analysis
        ai_payload = await self._generate_ai_analysis(level, config_diffs, metric_comparisons, entity_id_a, entity_id_b)
        
        return ComparisonResponse(
            level=level,
            entity_a_id=entity_id_a,
            entity_b_id=entity_id_b,
            configuration_diffs=config_diffs,
            metrics_comparison=metric_comparisons,
            ai_analysis=ai_payload.get("ai_analysis", "No analysis available."),
            recommendations=[AIRecommendation(**r) for r in ai_payload.get("recommendations", [])]
        )

    def _diff_dicts(self, dict_a: Dict[str, Any], dict_b: Dict[str, Any], fields_to_compare: List[str]) -> List[DiffObject]:
        diffs = []
        for field in fields_to_compare:
            val_a = dict_a.get(field)
            val_b = dict_b.get(field)
            if val_a != val_b:
                diffs.append(DiffObject(
                    field=field,
                    entity_a_value=val_a,
                    entity_b_value=val_b,
                    variance="Difference found"
                ))
        return diffs

    def _aggregate_metrics(self, daily_insights: List[Dict[str, Any]]) -> Dict[str, float]:
        agg = {
            "spend": 0.0,
            "impressions": 0.0,
            "reach": 0.0,
            "clicks": 0.0
        }
        for day in daily_insights:
            agg["spend"] += float(day.get("spend", 0))
            agg["impressions"] += float(day.get("impressions", 0))
            agg["reach"] += float(day.get("reach", 0)) # Reach doesn't sum perfectly across days, but approximation for demo
            agg["clicks"] += float(day.get("clicks", 0))
            
        # Calculate derived metrics
        agg["ctr"] = (agg["clicks"] / agg["impressions"]) * 100 if agg["impressions"] > 0 else 0
        agg["cpc"] = agg["spend"] / agg["clicks"] if agg["clicks"] > 0 else 0
        agg["cpm"] = (agg["spend"] / agg["impressions"]) * 1000 if agg["impressions"] > 0 else 0
        
        return agg

    def _compare_metrics(self, agg_a: Dict[str, float], agg_b: Dict[str, float]) -> List[MetricComparison]:
        comparisons = []
        for metric in ["spend", "impressions", "reach", "clicks", "ctr", "cpc", "cpm"]:
            val_a = agg_a.get(metric, 0.0)
            val_b = agg_b.get(metric, 0.0)
            
            diff = val_a - val_b
            perc_diff = (diff / val_b) * 100 if val_b > 0 else 0
            
            # Determine winner (lower is better for cost metrics)
            if metric in ["cpc", "cpm", "spend"]:
                winner = 'A' if val_a < val_b else ('B' if val_b < val_a else 'TIE')
            else:
                winner = 'A' if val_a > val_b else ('B' if val_b > val_a else 'TIE')
                
            comparisons.append(MetricComparison(
                metric_name=metric.upper(),
                entity_a_value=round(val_a, 2),
                entity_b_value=round(val_b, 2),
                percentage_difference=round(perc_diff, 2),
                winner=winner
            ))
            
        return comparisons

    async def _generate_ai_analysis(self, level: ComparisonLevel, config_diffs: List[DiffObject], metrics: List[MetricComparison], id_a: str, id_b: str) -> Dict[str, Any]:
        prompt = f"""
        You are an expert Meta Ads Media Buyer. You are comparing two {level.value}s (Entity A: {id_a}, Entity B: {id_b}).
        
        Configuration Differences:
        {[d.model_dump() for d in config_diffs]}
        
        Performance Metrics Comparison:
        {[m.model_dump() for m in metrics]}
        
        Analyze the data and provide:
        1. 'ai_analysis': A paragraph explaining WHY one is outperforming the other based on the config differences. Pinpoint specific drawbacks.
        2. 'recommendations': A list of actionable fixes. For each fix, provide 'title', 'description', 'expected_impact', and 'action_payload' (a JSON dict of the API parameters to update, e.g., {{"action": "UPDATE_BUDGET", "entity_id": "{id_b}", "daily_budget": 5000}}).

        Return ONLY a JSON object matching this schema:
        {{
            "ai_analysis": "string",
            "recommendations": [
                {{
                    "title": "string",
                    "description": "string",
                    "expected_impact": "string",
                    "action_payload": {{"action": "...", "entity_id": "...", ...}}
                }}
            ]
        }}
        """
        response = await call_llm_for_json(prompt, model_type="powerful")
        return response or {"ai_analysis": "Analysis failed.", "recommendations": []}
