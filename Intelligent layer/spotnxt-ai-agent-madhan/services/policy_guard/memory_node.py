import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv

# 👇 Ensure this path matches your project structure
from services.vector_db.embeddings import generate_embedding 

load_dotenv()

# Setup Database Connection
DATABASE_URL = os.getenv("SYNC_DATABASE_URL")

def retrieve_policy_insights(state: dict):
    """
    Node: Memory Retrieval
    Function: Searches vector DB for past policy learnings relevant to the current intent.
    Retrieves BOTH Policy Rules and Past Successful Ads, labeling them clearly.
    """
    print("\n--- MEMORY NODE: Retrieving Past Insights ---")
    
    # 1. Get the user's raw text
    user_text = state.get("intent", {}).get("raw_text", "")
    
    if not user_text:
        print("⚠️ No user text found, skipping memory.")
        return {"policy_insights": []}

    # 2. Generate Embedding
    try:
        query_vector = generate_embedding(user_text)
        if not query_vector:
            print("⚠️ Embedding returned empty, skipping.")
            return {"policy_insights": []}
            
    except Exception as e:
        print(f"❌ Error generating embedding: {e}")
        return {"policy_insights": []}

    # 3. Search Database
    engine = create_engine(DATABASE_URL)
    Session = sessionmaker(bind=engine)
    session = Session()
    
    found_insights = []
    
    try:
        # ✅ FIX: Select 'objective' and 'outcome_score' too
        sql = text("""
            SELECT insight_text, objective, outcome_score
            FROM knowledge_vectors
            ORDER BY embedding <=> :qv ASC
            LIMIT 4
        """)
        
        results = session.execute(sql, {"qv": str(query_vector)}).fetchall()
        
        if results:
            print(f"✅ Found {len(results)} insights.")
            
            for row in results:
                # ✅ FIX: Smart Labeling
                # If the DB has 'Meta Policy', we label it [META POLICY]
                # If the DB has 'Compliance', we label it [COMPLIANCE]
                label = row.objective if row.objective else "GENERAL"
                
                # Format: "[LABEL] Text content"
                labeled_text = f"[{label.upper()}] {row.insight_text}"
                
                found_insights.append(labeled_text)
                print(f"   - {labeled_text[:60]}...")
        else:
            print("⚠️ No relevant insights found.")

    except Exception as e:
        print(f"❌ DB Search Error: {e}")
        found_insights = [] 
        
    finally:
        session.close()

    # 4. Update State with LABELED insights
    return {"policy_insights": found_insights}