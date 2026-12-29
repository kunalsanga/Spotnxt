# In models/checkpoint.py

from sqlalchemy import Column, String, PickleType
from sqlalchemy.dialects.postgresql import JSONB
from db.base import Base

class Checkpoint(Base):
    __tablename__ = "checkpoints"

    thread_id = Column(String, primary_key=True)
    thread_ts = Column(String, primary_key=True)
    parent_ts = Column(String, index=True, nullable=True)
    checkpoint = Column(PickleType, nullable=False)
    checkpoint_metadata = Column(JSONB, nullable=True)