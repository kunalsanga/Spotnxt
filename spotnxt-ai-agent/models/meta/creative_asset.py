import uuid
from sqlalchemy import Column, String, ForeignKey, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from db.base import Base # Assuming your Base is here
import enum

class AssetType(str, enum.Enum):
    VIDEO = "VIDEO"
    IMAGE = "IMAGE"
    CAROUSEL = "CAROUSEL"

class AnalysisStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

class CreativeAssetAnalysis(Base):
    """
    Tracks the analysis state for a single creative asset (video, image).
    Stores the link to external storage and the final JSON analysis result.
    """
    __tablename__ = "creative_asset_analysis"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Foreign key to your main agent_task table
    task_id = Column(UUID(as_uuid=True), ForeignKey("agent_tasks.id"), nullable=False, index=True)
    agent_task = relationship("AgentTask")

    # The external storage URL (from S3, GCS, Azure)
    storage_url = Column(String, nullable=False)
    
    asset_type = Column(SAEnum(AssetType), nullable=False)
    
    status = Column(
        SAEnum(AnalysisStatus), 
        nullable=False, 
        default=AnalysisStatus.PENDING, 
        index=True
    )

    # The result from the AI (AIDA/ABCD framework) is stored here
    analysis_result = Column(JSONB, nullable=True)
    
    # You can add error messages here
    error_message = Column(String, nullable=True)

    # ... add created_at, updated_at as needed