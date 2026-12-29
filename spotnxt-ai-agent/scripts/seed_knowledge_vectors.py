import os
import asyncio
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from langchain_openai import AzureOpenAIEmbeddings
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# 1. Database Configuration
# Ensure this matches the URL you used in alembic.ini
DATABASE_URL = os.getenv("SYNC_DATABASE_URL", "postgresql+psycopg2://postgres:12345@localhost:5432/spotnxt-ai-agent")

# 2. Azure OpenAI Configuration
# You need to have these set in your .env file
embeddings = AzureOpenAIEmbeddings(
    azure_deployment="text-embedding-ada-002",  # Or your specific deployment name
    openai_api_version="2023-05-15",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
    api_key=os.getenv("AZURE_OPENAI_API_KEY"),
)

# 3. Define Seed Data (High-Quality Insights)
# These are examples of "good" ads or policy learnings
seed_data = [
    {
        "insight_text": "Use 'Unlock your potential' instead of 'Get rich quick' to comply with Meta's misleading claims policy.",
        "industry": "Education",
        "objective": "Brand Awareness",
        "outcome_score": 0.95
    },
    {
        "insight_text": "For crypto ads, always include the disclaimer: 'Investments are subject to market risks'.",
        "industry": "Finance",
        "objective": "Lead Generation",
        "outcome_score": 0.98
    },
    {
        "insight_text": "Avoid guarantee language like '100% success rate'; use 'high success rate' instead.",
        "industry": "Health",
        "objective": "Sales",
        "outcome_score": 0.92
    },
    {
        "insight_text": "User consent must be explicitly obtained before showing restricted financial content.",
        "industry": "Finance",
        "objective": "Compliance",
        "outcome_score": 1.0
    },
    {
        "insight_text": "Images showing before/after results are often flagged in weight loss ads. Focus on the journey/lifestyle.",
        "industry": "Health",
        "objective": "Conversion",
        "outcome_score": 0.88
    }
]

def seed_database():
    print(f"Connecting to {DATABASE_URL}...")
    engine = create_engine(DATABASE_URL)
    Session = sessionmaker(bind=engine)
    session = Session()

    print(f"Generating embeddings for {len(seed_data)} items...")
    
    try:
        for item in seed_data:
            # Generate Embedding (Vector)
            # This calls Azure OpenAI to get the 1536-dimensional vector
            vector = embeddings.embed_query(item["insight_text"])
            
            # Prepare SQL insertion
            # Note: We cast the list to a string for the SQL vector format, 
            # but SQLAlchemy/pgvector often handles lists directly if configured. 
            # Using raw SQL for clarity here.
            sql = text("""
                INSERT INTO knowledge_vectors 
                (insight_text, industry, objective, outcome_score, embedding, created_at)
                VALUES (:insight, :ind, :obj, :score, :emb, NOW())
            """)
            
            session.execute(sql, {
                "insight": item["insight_text"],
                "ind": item["industry"],
                "obj": item["objective"],
                "score": item["outcome_score"],
                "emb": str(vector) # pgvector expects a string representation or list depending on driver
            })
            print(f"Inserted: {item['insight_text'][:30]}...")

        session.commit()
        print("✅ Seeding Complete! Data stored in knowledge_vectors.")
        
    except Exception as e:
        print(f"❌ Error seeding database: {e}")
        session.rollback()
    finally:
        session.close()

if __name__ == "__main__":
    seed_database()