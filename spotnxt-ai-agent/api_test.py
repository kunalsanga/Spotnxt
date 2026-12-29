import requests
import sys

BASE_URL = "http://127.0.0.1:8000"

def check_health():
    print("[*] Checking API Health...")
    try:
        response = requests.get(f"{BASE_URL}/health")
        if response.status_code == 200:
            print("[+] Health Check Passed!")
            print(f"    Response: {response.json()}\n")
        else:
            print(f"[-] Health Check Failed with status {response.status_code}\n")
    except requests.exceptions.ConnectionError:
        print("[-] Could not connect to the server. Is it running?\n")
        sys.exit(1)

def test_login(email, password):
    print(f"[*] Testing Login for {email}...")
    try:
        # Assuming the login endpoint takes standard OAuth2 form data
        # If it takes JSON, change `data=` to `json=`
        payload = {
            "username": email,
            "password": password
        }
        response = requests.post(f"{BASE_URL}/api/auth/login", data=payload)
        
        if response.status_code == 200:
            print("[+] Login Successful!")
            token = response.json().get("access_token")
            print(f"    Token Received: {token[:20]}...\n")
            return token
        else:
            print(f"[-] Login Failed (Status {response.status_code}): {response.text}\n")
            return None
    except Exception as e:
        print(f"[-] Login Request Failed: {e}\n")
        return None

def fetch_user_profile(token):
    print("[*] Fetching User Profile using Token...")
    headers = {
        "Authorization": f"Bearer {token}"
    }
    response = requests.get(f"{BASE_URL}/api/me", headers=headers)
    
    if response.status_code == 200:
        print("[+] User Profile Fetched Successfully!")
        print(f"    Data: {response.json()}\n")
    else:
        print(f"[-] Failed to fetch profile (Status {response.status_code}): {response.text}\n")

if __name__ == "__main__":
    print("========================================")
    print("      SpotNXT API Automated Test        ")
    print("========================================\n")
    
    # 1. Always check if the server is alive
    check_health()
    
    # 2. Test Secured Endpoints
    # To test secured endpoints, uncomment the lines below and enter valid credentials
    
    # TEST_EMAIL = "your_test_email@example.com"
    # TEST_PASSWORD = "your_test_password"
    
    # token = test_login(TEST_EMAIL, TEST_PASSWORD)
    # if token:
    #     fetch_user_profile(token)
    
    print("[+] Testing script finished execution.")
