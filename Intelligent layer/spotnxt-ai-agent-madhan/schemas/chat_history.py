"""
schemas/chat_history.py

Pydantic schemas related to chat and conversation history.
"""
from pydantic import BaseModel, ConfigDict

class ChatMessageSchema(BaseModel):
    """
    Pydantic schema for a single conversation message.
    This is the specific structure that the AgentState requires for its history.
    """
    role: str
    content: str

    # This line is the key. It tells Pydantic that it can create
    # this schema from a database model object by reading its attributes,
    # which is exactly what we need to solve the validation error.
    model_config = ConfigDict(from_attributes=True)

