from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from services.vector_db.embeddings import generate_embedding

SIMILARITY_THRESHOLD = 0.80

async def find_similar_intents(
    db: AsyncSession,
    query_text: str,
    limit: int = 3
):
    embedding = generate_embedding(query_text)

    sql = text("""
        SELECT insight_text, outcome_score,
               1 - (embedding <=> :query_embedding) AS similarity
        FROM knowledge_vectors
        ORDER BY embedding <=> :query_embedding
        LIMIT :limit
    """)

    result = await db.execute(
        sql,
        {
            "query_embedding": embedding,
            "limit": limit
        }
    )

    rows = result.fetchall()

    return [
        {
            "insight_text": row.insight_text,
            "outcome_score": row.outcome_score,
            "similarity": row.similarity
        }
        for row in rows
        if row.similarity >= SIMILARITY_THRESHOLD
    ]
