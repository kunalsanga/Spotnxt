# utils/auth.py

from datetime import datetime, timedelta
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext  # For hashing passwords

from config import settings # To access JWT secrets and algorithm

# --- Password Hashing Setup ---
# This section adds the required password hashing functionality.
# It uses the secure 'bcrypt' algorithm.

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

class Hasher:
    """
    A utility class for password operations. It abstracts away the passlib
    implementation so the rest of the application doesn't need to know the
    specifics of the hashing algorithm being used.
    """
    @staticmethod
    def verify_password(plain_password: str, hashed_password: str) -> bool:
        """Verifies a plain password against its hashed version."""
        return pwd_context.verify(plain_password, hashed_password)

    @staticmethod
    def get_password_hash(password: str) -> str:
        """Generates a secure hash for a given plain password."""
        return pwd_context.hash(password)


# --- JWT Token Handling ---
# This section standardizes the JWT functions to be consistent
# across the entire application.

def create_access_token(user_id: int) -> str:
    """
    Generates a new JWT access token for a given user ID.
    """
    if not settings.JWT_SECRET or not settings.JWT_ALGORITHM:
        raise ValueError("JWT_SECRET and JWT_ALGORITHM must be set in settings.")

    # Set the expiration time for the token
    expires_delta = timedelta(minutes=settings.JWT_EXPIRATION_MINUTES)
    expire = datetime.utcnow() + expires_delta
    
    # Create the payload with the user ID and expiration time.
    # We use 'user_id' for consistency with the get_current_user dependency.
    to_encode = {"exp": expire, "user_id": user_id}
    
    # Encode the token
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    
    return encoded_jwt


def verify_access_token(token: str) -> Optional[int]:
    """
    Decodes and validates a JWT token.
    Returns the user ID if the token is valid, otherwise returns None.
    """
    try:
        if not settings.JWT_SECRET or not settings.JWT_ALGORITHM:
            raise ValueError("JWT_SECRET and JWT_ALGORITHM must be set in settings.")

        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        # We look for 'user_id' in the payload to match create_access_token.
        user_id: Optional[int] = payload.get("user_id")
        
        return user_id if user_id is not None else None
        
    except JWTError:
        # This will catch expired tokens, invalid signatures, etc.
        return None

