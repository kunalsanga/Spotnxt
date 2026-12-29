import hashlib

def generate_payment_token(data_parts: list, salt: str, device_id: str) -> str:
    """
    Generates a secure server-side hash (token) for a transaction.
    This function implements the critical logic from the Worldline documentation.
    The SALT is always appended to the end of the pipe-separated string.

    Args:
        data_parts: A list of strings to be pipe-separated and hashed.
        salt: The secret key (SALT) provided by Worldline.
        device_id: The device identifier (e.g., "WEBSH2") which determines the algorithm.

    Returns:
        A hex-encoded hash string.
    """
    # The hash string is constructed by joining parts with a pipe and APPENDING the SALT.
    hash_string = "|".join(map(str, data_parts)) + f"|{salt}"
    
    print(f"Generating hash for string: {hash_string}") # For debugging
    
    # Determine the hashing algorithm based on the deviceId
    if "SH2" in device_id:
        # Implements SHA-512 for WEBSH2, ANDROIDSH2, iOSSH2
        return hashlib.sha512(hash_string.encode('utf-8')).hexdigest()
    else:
        # Implements SHA-256 for WEBSH1, ANDROIDSH1, iOSSH1
        return hashlib.sha256(hash_string.encode('utf-8')).hexdigest()
