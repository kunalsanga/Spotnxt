from passlib.context import CryptContext
from datetime import datetime, timedelta
import random
import string

def generate_otp():
    """Generates a 6-digit numeric OTP."""
    return ''.join(random.choices(string.digits, k=4))

# Setup password hashing configuration
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password, hashed_password):
    """Checks if the password entered matches the hash in the DB."""
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    """Encrypts the password before saving."""
    return pwd_context.hash(password)