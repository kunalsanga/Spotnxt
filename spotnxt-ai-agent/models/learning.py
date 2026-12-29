from sqlalchemy import Column, Integer, String, Float, ForeignKey, DateTime, JSON, Boolean, text
from sqlalchemy.dialects.postgresql import JSONB, ARRAY
from sqlalchemy.orm import relationship
from datetime import datetime
from pgvector.sqlalchemy import Vector  # Requires: pip install pgvector
from db.base import Base

class RuleDefinition(Base):
    """
    Stores the logic rules so they aren't hardcoded.
    Example: 
    - name: "Audience Fatigue"
    - metric: "frequency"
    - operator: ">"
    - default_threshold: 3.5
    """
    __tablename__ = "rule_definitions"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, index=True)
    description = Column(String)
    
    # Logic Definitions
    target_metric = Column(String) # e.g., "frequency", "ctr"
    operator = Column(String)      # e.g., ">", "<"
    default_threshold = Column(Float)
    
    # "Learning" Metadata
    base_confidence_score = Column(Float, default=0.8) # How much we trust this rule initially
    total_firings = Column(Integer, default=0)
    successful_outcomes = Column(Integer, default=0)
    
    created_at = Column(DateTime, default=datetime.utcnow)

class AgentOutcome(Base):
    """
    The 'Experience Replay'. Tracks what the agent did and what happened.
    """
    __tablename__ = "agent_outcomes"

    id = Column(Integer, primary_key=True, index=True)
    recommendation_id = Column(Integer, ForeignKey("recommendations.id")) # Link to your existing table
    rule_applied_id = Column(Integer, ForeignKey("rule_definitions.id"), nullable=True)
    
    # Snapshots (JSONB for flexibility)
    metrics_before = Column(JSONB) # e.g., {"ctr": 0.5, "roas": 1.2}
    metrics_after_7d = Column(JSONB, nullable=True)
    
    # The Verdict
    did_improve = Column(Boolean, nullable=True)
    percent_improvement = Column(Float, nullable=True)
    
    applied_at = Column(DateTime, default=datetime.utcnow)
    
class KnowledgeVector(Base):
    """
    The 'Long-Term Memory'. Stores embeddings of successful strategies.
    This allows RAG to find: 'What worked for E-commerce with Low ROAS?'
    """
    __tablename__ = "knowledge_vectors"

    id = Column(Integer, primary_key=True, index=True)
    
    # The "Insight" text: "When frequency > 4 in Retail, broadening audience improved CPA by 20%"
    insight_text = Column(String) 
    
    # The Embedding (Assuming OpenAI dimension 1536)
    embedding = Column(Vector(1536))
    
    # Metadata for filtering
    industry = Column(String, index=True)
    objective = Column(String) # e.g., "SALES", "LEADS"
    outcome_score = Column(Float) # How successful was this?
    
    created_at = Column(DateTime, default=datetime.utcnow)