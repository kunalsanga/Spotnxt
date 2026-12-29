
import os
import sys
from datetime import datetime, timedelta
from jose import jwt

# Load environment manually if needed, but we can just import from config
sys.path.append(os.getcwd())
from config import settings

def create_access_token(user_id: int):
    expire = datetime.utcnow() + timedelta(minutes=settings.JWT_EXPIRATION_MINUTES)
    to_encode = {"user_id": user_id, "exp": expire, "type": "client"}
    
    encoded_jwt = jwt.encode(
        to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM
    )
    return encoded_jwt

if __name__ == "__main__":
    # Generate for user 14
    token = create_access_token(14)
    print(token)
