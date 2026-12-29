"""
Step 5: Vector Embeddings Generator.

Generates 1536-dimensional embeddings for structural natural language summary strings.
Uses AzureOpenAI embeddings client with fallback handling.
"""

import logging
from typing import List
from openai import AzureOpenAI
from config import settings

logger = logging.getLogger("rag_embeddings")


def generate_structural_embedding(text: str) -> List[float]:
    """
    Generates a 1536-dimensional embedding vector for the structural summary string.
    """
    if not text:
        return [0.0] * 1536

    clean_text = text.replace("\n", " ").strip()

    if settings.AZURE_OPENAI_EMBED_ENDPOINT and settings.AZURE_OPENAI_EMBED_KEY:
        try:
            client = AzureOpenAI(
                api_key=settings.AZURE_OPENAI_EMBED_KEY,
                api_version=settings.AZURE_OPENAI_EMBED_API_VERSION,
                azure_endpoint=settings.AZURE_OPENAI_EMBED_ENDPOINT,
            )

            response = client.embeddings.create(
                model=settings.AZURE_OPENAI_EMBED_DEPLOYMENT,
                input=clean_text,
            )
            embedding = response.data[0].embedding
            return embedding
        except Exception as e:
            logger.error(f"❌ Azure OpenAI embedding error: {e}")

    # Fallback pseudo-embedding if key/endpoint fails, ensuring database operations don't crash
    logger.warning("⚠️ Returning deterministic fallback embedding vector.")
    import hashlib
    hash_val = int(hashlib.sha256(clean_text.encode()).hexdigest(), 16)
    pseudo = [(float((hash_val >> i) & 1) - 0.5) for i in range(1536)]
    return pseudo
