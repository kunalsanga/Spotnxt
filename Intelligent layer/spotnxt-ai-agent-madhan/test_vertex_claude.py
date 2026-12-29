import google.auth.transport.requests
from google.oauth2 import service_account
import requests
import json
import os
import sys

def test_vertex_claude():
    # 1. Configuration
    PROJECT_ID = "image-generation-492417"
    LOCATION_ID = "us-central1" 
    MODEL_ID = "claude-3-5-sonnet-v2@20241022" 
    ENDPOINT = f"{LOCATION_ID}-aiplatform.googleapis.com"
    METHOD = "rawPredict" 
    
    url = f"https://{ENDPOINT}/v1/projects/{PROJECT_ID}/locations/{LOCATION_ID}/publishers/anthropic/models/{MODEL_ID}:{METHOD}"

    print("Testing Vertex AI Claude Model...")
    print(f"Project: {PROJECT_ID}")
    print(f"Location: {LOCATION_ID}")
    print(f"Model: {MODEL_ID}")
    print(f"Endpoint: {url}\n")

    try:
        # 2. Authenticate using your local Service Account JSON file!
        service_account_file = "image-generation-492417-1196f8522513.json"
        
        if not os.path.exists(service_account_file):
            print(f"ERROR: Cannot find service account file: {service_account_file}")
            print("Please make sure it's in the same directory as this script.")
            sys.exit(1)

        print(f"Authenticating using service account: {service_account_file}...")
        
        # Define the exact OAuth scopes required by Vertex AI
        scopes = ['https://www.googleapis.com/auth/cloud-platform']
        credentials = service_account.Credentials.from_service_account_file(
            service_account_file, scopes=scopes)
            
        auth_req = google.auth.transport.requests.Request()
        credentials.refresh(auth_req)
        access_token = credentials.token
        
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=utf-8"
        }

        # 3. Construct the Anthropic Payload
        payload = {
            "anthropic_version": "vertex-2023-10-16",
            "max_tokens": 512,
            "temperature": 0.7,
            "messages": [
                {
                    "role": "user",
                    "content": "Write a punchy, 2-sentence Meta Ad headline and primary text for an AI marketing agent. Show off your copywriting skills."
                }
            ]
        }
        
        print("Sending request to Vertex AI...\n")
        response = requests.post(url, headers=headers, json=payload)
        
        # 4. Handle Response
        if response.status_code == 200:
            print("SUCCESS! The model is working. Here is the response:\n")
            print("=" * 60)
            response_json = response.json()
            
            if "content" in response_json and len(response_json["content"]) > 0:
                print(response_json["content"][0]["text"])
            else:
                print(json.dumps(response_json, indent=2))
            print("=" * 60)
        else:
            print(f"ERROR: API returned status code {response.status_code}")
            print("Error Details:")
            print(json.dumps(response.json(), indent=2))

    except ImportError:
        print("Missing required libraries.")
        print("Please install them by running: pip install google-auth requests")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

if __name__ == "__main__":
    test_vertex_claude()
