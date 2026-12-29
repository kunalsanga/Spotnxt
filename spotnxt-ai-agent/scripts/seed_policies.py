# scripts/seed_policies.py

import os
from dotenv import load_dotenv
from langchain_openai import AzureOpenAIEmbeddings
import psycopg2
import json

load_dotenv()

# Initialize Embeddings
embeddings = AzureOpenAIEmbeddings(
    azure_deployment="text-embedding-ada-002",
    openai_api_version="2024-05-01-preview",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
    api_key=os.getenv("AZURE_OPENAI_KEY"),
)

policy_rules = [
    # RBI: Disclosure Rules
    "RBI COMPLIANCE: Ad must clearly disclose interest rates (APR), processing fees, and repayment schedules. Avoid 'zero interest' claims unless fully transparent.",
    "RBI COMPLIANCE: Key Fact Statement (KFS) is mandatory before loan execution. Ads should mention terms are detailed in the KFS.",
    
    # RBI: Fund Flow
    "RBI COMPLIANCE: Fund disbursal and repayment must be directly between the Regulated Entity (RE) and the borrower's bank account. No third-party wallets or pass-through accounts.",
    
    # Meta: Targeting & Categories
    "META POLICY: All loan/credit ads must be classified under the 'Financial Products and Services' Special Ad Category. Age and gender targeting is restricted to prevent discrimination.",
    "META POLICY: Discriminatory targeting based on financial hardship (e.g., 'Struggling with debt?') is strictly prohibited.",
    
    # Prohibited Phrases
    "PROHIBITED CLAIMS: Do not use 'Instant approval', 'Guaranteed loan', '100% approval', or 'Cash in 2 minutes'. Use 'Approval subject to eligibility' instead.",
    
    # Identity Verification (India)
    "META VERIFICATION (INDIA): Advertisers targeting India for financial services must complete beneficiary/payer verification. Ads must display a 'Paid for by' disclaimer with the registered entity name."
]

def seed_database():
    print("🧠 Starting Knowledge Injection...")
    
    # 1. Clean Database URL
    raw_db_url = os.getenv("SYNC_DATABASE_URL")
    if raw_db_url and "+psycopg2" in raw_db_url:
        db_url = raw_db_url.replace("+psycopg2", "")
    else:
        db_url = raw_db_url

    try:
        conn = psycopg2.connect(db_url)
        cursor = conn.cursor()
        
        # 2. Setup Database Schema (The Fix)
        print("🛠️  Resetting table structure...")
        
        # Enable Vector Extension
        cursor.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        
        # Drop old table to fix column mismatch
        cursor.execute("DROP TABLE IF EXISTS knowledge_vectors;")
        
        # Create new table with CORRECT columns
        cursor.execute("""
            CREATE TABLE knowledge_vectors (
                id SERIAL PRIMARY KEY,
                insight_text TEXT NOT NULL,          -- The text rule
                embedding vector(1536)          -- The AI numbers
            );
        """)
        conn.commit()

        # 3. Insert Data
        for rule in policy_rules:
            print(f"🔹 Embedding rule: {rule[:40]}...")
            vector = embeddings.embed_query(rule)
            
            cursor.execute(
                "INSERT INTO knowledge_vectors (insight_text, embedding) VALUES (%s, %s)",
                (rule, str(vector))
            )
        
        conn.commit()
        cursor.close()
        conn.close()
        print("\n✅ Success! Table recreated and policies added to Memory.")
        
    except Exception as e:
        print(f"\n❌ Database Error: {e}")

if __name__ == "__main__":
    seed_database()