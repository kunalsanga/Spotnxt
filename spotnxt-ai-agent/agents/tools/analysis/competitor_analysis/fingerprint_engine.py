# agents/tools/analysis/competitor_analysis/fingerprint_engine.py
import json
from services.llm import LLMService 
from langchain_core.prompts import PromptTemplate

class AdFingerprintEngine:
    def __init__(self):
        self.llm = LLMService()

    async def generate_fingerprint(self, raw_ad: dict) -> dict:
        """
        Distills raw ad text into a structured JSON fingerprint.
        """
        bodies = raw_ad.get('ad_creative_bodies', [])
        titles = raw_ad.get('ad_creative_link_titles', [])
        raw_text = f"Headline: {titles[0] if titles else ''}\nBody: {bodies[0] if bodies else ''}"

        prompt = PromptTemplate(
            template="""
            You are a data extractor. Convert this ad content into a strict JSON fingerprint.
            
            RAW AD TEXT:
            {raw_text}
            
            OUTPUT VALID JSON ONLY (No markdown, no explanation):
            {{
                "industry": "Choose one: [SaaS, E-commerce, Real Estate, Fintech, Health, Education, Other]",
                "objective": "Choose one: [Lead Gen, Sales, Awareness, App Install]",
                "hook_type": "The specific psychological hook used",
                "emotion": "Primary emotional trigger",
                "cta_strength": "Low/Medium/High",
                "key_benefit": "Main promise made"
            }}
            """,
            input_variables=["raw_text"]
        )
        
        try:
            response = await self.llm.predict(prompt.format(raw_text=raw_text))
            # Clean string to ensure it's valid JSON
            clean_json = response.replace("```json", "").replace("```", "").strip()
            return json.loads(clean_json)
        except Exception:
            # Fallback for stability
            return {
                "industry": "Other", 
                "objective": "Sales", 
                "hook_type": "Unknown", 
                "error": "Extraction Failed"
            }