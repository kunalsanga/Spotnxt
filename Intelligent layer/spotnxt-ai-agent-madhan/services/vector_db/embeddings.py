import time
from openai import AzureOpenAI
from tenacity import retry, stop_after_attempt, wait_exponential
from agents.config import agent_config

# 1. Initialize Client Once (Global Singleton)
# We use AzureOpenAI class specifically for Azure (better than standard OpenAI class)
client = AzureOpenAI(
    api_key=agent_config.AZURE_OPENAI_EMBED_KEY,
    api_version="2023-05-15", # or your specific version
    azure_endpoint=agent_config.AZURE_OPENAI_EMBED_ENDPOINT
)

@retry(wait=wait_exponential(multiplier=1, min=2, max=10), stop=stop_after_attempt(3))
def generate_embedding(text: str) -> list[float]:
    """
    Generates an embedding vector for the given text.
    Includes automatic retries for Azure 429 (Rate Limit) errors.
    """
    if not text:
        return []

    # 2. Clean Input: Newlines can negatively affect embeddings
    clean_text = text.replace("\n", " ").strip()

    try:
        response = client.embeddings.create(
            model=agent_config.AZURE_OPENAI_EMBED_DEPLOYMENT_NAME,
            input=clean_text
        )
        return response.data[0].embedding
        
    except Exception as e:
        print(f"❌ Embedding Error: {e}")
        # If it's a critical error, we might want to return an empty list 
        # or re-raise depending on how strict your app is.
        raise e