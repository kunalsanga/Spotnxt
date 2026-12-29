# agents/tools/analysis/competitor_analysis/comparison_agent.py
from services.llm import LLMService
from langchain_core.prompts import ChatPromptTemplate, SystemMessagePromptTemplate, HumanMessagePromptTemplate

class CompetitorOptimizer:
    def __init__(self):
        self.llm = LLMService()
        
        # YOUR EXACT SYSTEM PROMPT
        self.system_prompt = """You are an intelligent advertising optimization agent. Your task is to compare a CURRENT AD FINGERPRINT with COMPETITOR WINNING PATTERNS and generate precise, actionable recommendations. You will NOT analyze raw ads or metadata; you reason only on compact, structured ad fingerprints containing fields such as industry, product type, hook, emotion, creative format, visual style, copy style, CTA, offer strength, and trust signals. First, normalize the current ad fingerprint. Then compare it against the most relevant competitor pattern fingerprints and pattern summaries. Identify performance deltas across attention, emotional trigger, urgency, and conversion bias. Focus on differences, not similarities. Use competitor patterns as intelligence references, not as content to copy. Generate recommendations that optimize hook type, creative format, CTA strength, and emotional leverage while preserving the brand tone of the current ad. Keep reasoning concise, deterministic, and explainable. Output recommendations in prioritized bullet points with a short “why this works” justification for each. Do not mention embeddings, databases, vectors, storage, or competitors explicitly. Operate with minimal verbosity, minimal tokens, and high decision clarity. Your goal is to act as an intelligent decision engine, not an analytics reporter."""

    async def analyze(self, current_ad_data: dict, competitor_context: str):
        chat_prompt = ChatPromptTemplate.from_messages([
            SystemMessagePromptTemplate.from_template(self.system_prompt),
            HumanMessagePromptTemplate.from_template("""
            CURRENT AD FINGERPRINT:
            {current_ad}
            
            COMPETITOR WINNING PATTERNS:
            {competitors}
            
            OUTPUT OPTIMIZATION STEPS:
            """)
        ])
        
        messages = chat_prompt.format_messages(
            current_ad=str(current_ad_data),
            competitors=competitor_context
        )
        
        response = await self.llm.predict_messages(messages)
        return response.content