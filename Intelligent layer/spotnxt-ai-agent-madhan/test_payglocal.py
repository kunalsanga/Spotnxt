"""
Quick test script for the PayGlocal integration.
Run this while your server is running on localhost:8080.

Usage:
    python test_payglocal.py
"""

import requests
import json
import webbrowser

BASE_URL = "http://localhost:8080"

# =================================================================
# STEP 1: Login to get a JWT token
# =================================================================
print("=" * 60)
print("STEP 1: Logging in to get auth token...")
print("=" * 60)

# Use Google OAuth or email login — we'll use the token directly.
# If you have a test user, update these credentials:
login_payload = {
    "email": "madhan@spotnxt.com",     # <-- CHANGE to your test user email
    "password": "Test@1234"             # <-- CHANGE to your test user password
}

# Try OTP-less login or use an existing token
# If your app uses Google OAuth, you can grab a token from browser dev tools.
# For now, let's try to get one:

AUTH_TOKEN = None

# Option A: If you already have a JWT token from browser, paste it here:
# AUTH_TOKEN = "eyJhb..."  # <-- Paste your JWT token here if you have one

if not AUTH_TOKEN:
    print("\n⚠️  No AUTH_TOKEN set. Trying email login...")
    try:
        resp = requests.post(f"{BASE_URL}/api/auth/login", json=login_payload)
        if resp.ok:
            data = resp.json()
            AUTH_TOKEN = data.get("access_token") or data.get("token")
            print(f"✅ Login successful! Token: {AUTH_TOKEN[:30]}...")
        else:
            print(f"❌ Login failed: {resp.status_code} - {resp.text}")
            print("\n💡 TIP: Open your browser, login to your app normally,")
            print("   then open DevTools > Application > Cookies/LocalStorage")
            print("   and copy your JWT token. Paste it in this script as AUTH_TOKEN.")
            exit(1)
    except Exception as e:
        print(f"❌ Could not connect to server: {e}")
        print("   Make sure the server is running: python main.py")
        exit(1)

# =================================================================
# STEP 2: Call PayGlocal initiate endpoint
# =================================================================
print("\n" + "=" * 60)
print("STEP 2: Initiating PayGlocal payment...")
print("=" * 60)

headers = {
    "Authorization": f"Bearer {AUTH_TOKEN}",
    "Content-Type": "application/json"
}

# Use an existing plan ID from your database
# You can find plan IDs by checking: SELECT id, name, price FROM subscription_plans;
initiate_payload = {
    "plan_id": 1,              # <-- CHANGE to a valid plan ID
    "country_code": "US",      # International country
    "currency_code": "USD",    # USD for international
    "coupon_code": None        # Optional: add a coupon code to test
}

print(f"\nPayload: {json.dumps(initiate_payload, indent=2)}")

try:
    resp = requests.post(
        f"{BASE_URL}/api/payglocal/initiate",
        headers=headers,
        json=initiate_payload
    )
    
    print(f"\nResponse Status: {resp.status_code}")
    print(f"Response Body: {json.dumps(resp.json(), indent=2)}")
    
    if resp.ok:
        data = resp.json()
        redirect_url = data.get("redirect_url")
        payment_id = data.get("payment_id")
        gid = data.get("gid")
        
        print(f"\n✅ Payment initiated successfully!")
        print(f"   Payment ID: {payment_id}")
        print(f"   GID: {gid}")
        print(f"   Redirect URL: {redirect_url}")
        
        # =================================================================
        # STEP 3: Open the PayGlocal checkout page in browser
        # =================================================================
        print("\n" + "=" * 60)
        print("STEP 3: Opening PayGlocal checkout in your browser...")
        print("=" * 60)
        
        if redirect_url:
            print(f"\n🌐 Opening: {redirect_url}")
            webbrowser.open(redirect_url)
            print("\n✅ Browser should open with PayGlocal's checkout page!")
            print("   Use these test card details for UAT:")
            print("   ┌─────────────────────────────────────┐")
            print("   │ Card: 4111 1111 1111 1111            │")
            print("   │ Expiry: Any future date              │")
            print("   │ CVV: 123                             │")
            print("   │ OTP: 123456 (if asked)               │")
            print("   └─────────────────────────────────────┘")
        else:
            print("❌ No redirect URL in response!")
    else:
        print(f"\n❌ Payment initiation failed!")
        print(f"   Check the server logs for more details.")
        
except Exception as e:
    print(f"\n❌ Error: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("DONE. Check your browser and server logs.")
print("=" * 60)
