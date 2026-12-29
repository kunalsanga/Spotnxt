from sqlalchemy import Column, Integer, String, Boolean, DateTime, Enum
from sqlalchemy.sql import text
from db.base import Base
import enum

class AdminRole(str, enum.Enum):
    SUPER_ADMIN = "super_admin"
    PARTNER_MANAGER = "partner_manager"
    SUPPORT = "support"

from sqlalchemy.types import TypeDecorator

class AdminRoleType(TypeDecorator):
    """
    Robust Enum handling for AdminRole.
    Handles both 'super_admin' (lowercase) and 'SUPER_ADMIN' (uppercase) from DB.
    Always maps to AdminRole python enum.
    """
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if isinstance(value, AdminRole):
            return value.value
        return value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        # Normalize to lowercase to match AdminRole values
        value_lower = value.lower()
        for role in AdminRole:
            if role.value == value_lower:
                return role
        # Fallback if not found (should not happen if DB is consistent with Enum)
        return AdminRole(value_lower) 

class AdminUser(Base):
    __tablename__ = "admin_users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String, nullable=True)
    
    # Role-Based Access Control
    # Use custom type to handle DB inconsistencies
    role = Column(AdminRoleType, default=AdminRole.SUPPORT, nullable=False)
    
    is_active = Column(Boolean, default=True)
    
    created_at = Column(DateTime(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))
    updated_at = Column(DateTime(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"), onupdate=text("TIMEZONE('Asia/Kolkata', now())"))