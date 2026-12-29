import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from langchain_openai import AzureOpenAIEmbeddings
from dotenv import load_dotenv
from agents.state import AgentState

load_dotenv()

# Setup Database & Embeddings
DATABASE_URL = os.getenv("SYNC_DATABASE_URL")
embeddings = AzureOpenAIEmbeddings(
    azure_deployment="text-embedding-ada-002", # Ensure this matches your deployment
    openai_api_version="2023-05-15",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
    api_key=os.getenv("AZURE_OPENAI_KEY"),
)

def learning_node(state: AgentState):
    """
    Node: Continuous Learning
    Function: If a valid creative was generated, save it to the Vector DB
    so the agent gets smarter over time.
    """
    print("--- LEARNING NODE: Memorizing Success ---")
    
    # 1. Check if we actually have a creative to save
    creative = state.get("generated_creative") # This is likely a JSON string or dict
    user_intent = state.get("intent", {}).get("raw_text", "Unknown Intent")
    
    if not creative:
        print("⚠️ No creative found. Skipping learning.")
        return {}

    # 2. Format the insight text
    # We combine the intent + the result so the vector is semantically rich
    # Example: "Compliance Template for Crypto: [Headline] - [Body]"
    
    # If creative is a dict (parsed JSON), handle it:
    if isinstance(creative, dict):
        insight_text = f"Proven Compliant Ad for '{user_intent}': Headline: {creative.get('headline')} | Body: {creative.get('primary_text')}"
    else:
        # If it's just a string
        insight_text = f"Proven Compliant Ad for '{user_intent}': {str(creative)}"

    print(f"📝 Memorizing: {insight_text[:50]}...")

    # 3. Generate Embedding
    try:
        vector = embeddings.embed_query(insight_text)
    except Exception as e:
        print(f"❌ Error generating embedding: {e}")
        return {}

    # 4. Insert into Database
    engine = create_engine(DATABASE_URL)
    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        sql = text("""
            INSERT INTO knowledge_vectors 
            (insight_text, industry, objective, outcome_score, embedding, created_at)
            VALUES (:insight, :ind, :obj, :score, :emb, NOW())
        """)

        session.execute(sql, {
            "insight": insight_text,
            "ind": "Auto-Learned",    # We label this as learned by the bot
            "obj": "Compliance",
            "score": 1.0,             # High score because it passed Policy Guard
            "emb": str(vector)
        })
        session.commit()
        print("✅ Success! New ad saved to Long-Term Memory.")

    except Exception as e:
        print(f"❌ Database Insert Error: {e}")
        session.rollback()
    finally:
        session.close()

    return {}