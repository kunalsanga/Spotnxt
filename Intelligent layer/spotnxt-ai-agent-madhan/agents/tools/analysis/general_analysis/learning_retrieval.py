import logging
from typing import List, Optional
from langchain_core.tools import tool
from sqlalchemy import select, text

from db.session import SessionLocal
from models.learning import KnowledgeVector
from services.llm_api import get_embedding

logger = logging.getLogger(__name__)

@tool
async def consult_long_term_memory(problem_context: str) -> str:
    """
    Useful for retrieving 'Winning Strategies' from the past.
    Call this when diagnosing an issue (e.g., 'High CPA in Retail') to see what worked previously.
    
    Args:
        problem_context: A description of the current issue (e.g., "Roas dropped by 20% in electronics campaign").
    """
    logger.info(f"🧠 Consulting Memory for: {problem_context}")
    
    # 1. Generate Embedding for the query
    query_vector = await get_embedding(problem_context)
    if not query_vector:
        return "Memory unavailable (Embedding failure)."

    # 2. Search DB (Cosine Similarity)
    # Note: The <=> operator is "distance". We want the smallest distance.
    try:
        with SessionLocal() as db:
            # Postgres pgvector syntax for nearest neighbors
            stmt = select(KnowledgeVector).order_by(
                KnowledgeVector.embedding.l2_distance(query_vector)
            ).limit(3)
            
            results = db.execute(stmt).scalars().all()
            
            if not results:
                return "No relevant past learnings found."

            # 3. Format Output for LLM
            memory_context = "Here are strategies that worked in similar past situations:\n"
            for idx, item in enumerate(results):
                score = item.outcome_score if item.outcome_score is not None else 0.0
                memory_context += f"{idx+1}. {item.insight_text} (Success Score: {score:.1%})\n"
            
            return memory_context

    except Exception as e:
        logger.error(f"Memory Retrieval Failed: {e}")
        return "Error accessing long-term memory."