import logging
from typing import Dict, Any
from services.meta.meta_api import MetaAdsService

log = logging.getLogger("optimization_service")

class OptimizationService:
    def __init__(self, meta_api: MetaAdsService):
        self.meta_api = meta_api

    async def apply_recommendation(self, access_token: str, action_payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Executes an AI recommendation action against the Meta API.
        """
        action = action_payload.get("action")
        entity_id = action_payload.get("entity_id")
        
        if not action or not entity_id:
            raise ValueError("action and entity_id are required in action_payload")

        try:
            if action == "UPDATE_BUDGET":
                new_budget = action_payload.get("daily_budget")
                if not new_budget:
                    raise ValueError("daily_budget required for UPDATE_BUDGET")
                return await self.meta_api.update_ad_set(
                    entity_id, 
                    access_token, 
                    {"daily_budget": new_budget}
                )
                
            elif action == "PAUSE_AD":
                return await self.meta_api.update_ad(
                    entity_id, 
                    access_token, 
                    {"status": "PAUSED"}
                )
                
            elif action == "PAUSE_ADSET":
                return await self.meta_api.update_ad_set(
                    entity_id,
                    access_token,
                    {"status": "PAUSED"}
                )
                
            elif action == "PAUSE_CAMPAIGN":
                return await self.meta_api.update_campaign(
                    entity_id,
                    access_token,
                    {"status": "PAUSED"}
                )
                
            elif action == "UPDATE_TARGETING":
                targeting = action_payload.get("targeting")
                if not targeting:
                    raise ValueError("targeting required for UPDATE_TARGETING")
                return await self.meta_api.update_ad_set(
                    entity_id,
                    access_token,
                    {"targeting": targeting}
                )
                
            elif action == "EXPAND_AUDIENCE":
                # E.g., changing age ranges or adding countries
                targeting_updates = action_payload.get("targeting_updates")
                
                # Fetch current targeting first
                current_adset = await self.meta_api.get_adset_details(entity_id, access_token)
                current_targeting = current_adset.get("targeting", {})
                
                # Merge updates
                current_targeting.update(targeting_updates)
                
                return await self.meta_api.update_ad_set(
                    entity_id,
                    access_token,
                    {"targeting": current_targeting}
                )
                
            else:
                log.warning(f"Unsupported optimization action: {action}")
                raise ValueError(f"Unsupported optimization action: {action}")

        except Exception as e:
            log.error(f"Failed to apply recommendation {action} on {entity_id}: {e}")
            raise
