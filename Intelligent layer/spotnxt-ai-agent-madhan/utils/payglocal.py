import json
import time
import base64
import hashlib
import logging
import requests
from jwcrypto import jwk, jwe, jws
from jwcrypto.common import json_encode
import jose.jwt
import jose.jwe
import jose.jwk
import jose.jws

from config import settings

logger = logging.getLogger(__name__)

class PayGlocalCrypto:
    """Handles JWE encryption and JWS signing for PayGlocal API."""

    JWS_ALGORITHM = jose.jwt.ALGORITHMS.RS256
    JWE_ALGORITHM = jose.jwe.ALGORITHMS.RSA_OAEP_256
    JWE_ENCRYPTION_METHOD = jose.jwe.ALGORITHMS.A128CBC_HS256
    TOKEN_EXPIRY_SECONDS = 300  # 5 minutes

    def __init__(self):
        self._private_key = self._load_key(settings.PAYGLOCAL_PRIVATE_KEY_PATH)
        self._public_key = self._load_key(settings.PAYGLOCAL_PUBLIC_KEY_PATH)
        # Load string format for python-jose verification
        with open(settings.PAYGLOCAL_PUBLIC_KEY_PATH, "r") as f:
            self._public_key_pem = f.read()

    @staticmethod
    def _load_key(path: str) -> jwk.JWK:
        with open(path, "rb") as f:
            return jwk.JWK.from_pem(f.read())

    def create_jwe_token(self, payload_json: str) -> str:
        """Encrypt the JSON payload using PayGlocal's public key."""
        merchant_id = settings.PAYGLOCAL_PARENT_MID or settings.PAYGLOCAL_MERCHANT_ID
        
        current_time=int(time.time() *1000)

        jwe_headers = {
            "alg": "RSA-OAEP-256",
            "enc": "A128CBC-HS256",
            "kid": settings.PAYGLOCAL_PUBLIC_KEY_KID,
            "iat": str(current_time),
            "exp": 300000,
            "issued-by": merchant_id,
            "is-digested": "true",
        }

        token = jwe.JWE(payload_json.encode("utf-8"), json_encode(jwe_headers))
        token.add_recipient(self._public_key)
        return token.serialize(compact=True)

    def create_jws_token(self, payload_for_digest: str, is_encrypted: bool = False) -> str:
        """Sign the payload using the Merchant's private key."""
        merchant_id = settings.PAYGLOCAL_MERCHANT_ID

        jws_headers = {
            "alg": "RS256",
            "kid": settings.PAYGLOCAL_PRIVATE_KEY_KID,
            "x-gl-merchantId": merchant_id,
            "x-gl-enc": "true" if is_encrypted else "false",
            "issued-by": merchant_id,
            "is-digested": "true",
        }

        if settings.PAYGLOCAL_PARENT_MID:
            jws_headers["issued-by"] = settings.PAYGLOCAL_PARENT_MID
            jws_headers["x-gl-kid-mid"] = settings.PAYGLOCAL_PARENT_MID

        # PayGlocal docs: "The signature is calculated over the payload. If encryption is enabled, it is calculated over the JSON before encryption."
        digest = hashlib.sha256(payload_for_digest.encode()).digest()
        digest_b64 = base64.b64encode(digest).decode("utf-8").replace("\\n", "")

        current_time=int(time.time() *1000)
        claims = {
            "digest": digest_b64,
            "digestAlgorithm": "SHA-256",
            "iat": str(current_time),
            "exp": 300000,
        }

        token = jws.JWS(payload=json.dumps(claims, separators=(',', ':')))
        token.add_signature(key=self._private_key, protected=jws_headers)
        return token.serialize(compact=True)

    def verify_webhook_jws(self, jws_token: str) -> bool:
        """Verify the webhook's x-gl-token using PayGlocal's public key."""
        try:
            jose.jws.verify(jws_token, self._public_key_pem, algorithms=[self.JWS_ALGORITHM])
            logger.info("✅ PayGlocal webhook JWS signature verified.")
            return True
        except Exception as e:
            logger.error(f"❌ PayGlocal JWS verification failed: {e}")
            return False

    def initiate_payment(self, payload: dict) -> dict:
        """
        Builds the secure payload, calls PayGlocal, and returns the response.
        Expected response contains a 'redirectUrl' and 'gid'.
        """
        payload_json = json.dumps(payload, separators=(',', ':'))
        print(payload_json)
        # 1. Encrypt -> JWE
        jwe_token = self.create_jwe_token(payload_json)
        
        # 2. Sign -> JWS
        # The digest must be calculated over the raw JSON before encryption
        jws_token = self.create_jws_token(jwe_token, is_encrypted=True)
        print(jws_token)
        print(jwe_token)
        
        # 3. Call PayGlocal API
        url = f"{settings.PAYGLOCAL_API_BASE_URL}/gl/v1/payments/initiate/paycollect"
        headers = {
            "Content-Type": "text/plain",
            "x-gl-token-external": jws_token
        }
        
        response = requests.post(url, headers=headers, data=jwe_token)
        
        if not response.ok:
            logger.error(f"PayGlocal API Error: {response.status_code} - {response.text}")
            response.raise_for_status()
            
        return response.json()

payglocal_crypto = PayGlocalCrypto()
