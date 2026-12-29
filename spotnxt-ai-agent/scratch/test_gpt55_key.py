"""
Quick test to verify that the existing Foundry API key works
for the gpt-5.5 deployment via the standard chat/completions API.
"""
import requests
import os
from dotenv import load_dotenv

load_dotenv()

endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_POWERFUL", "https://sales-2799-resource.services.ai.azure.com/openai/v1")
api_key  = os.getenv("AZURE_OPENAI_IMAGE_KEY")          # same resource, same key
deployment = os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT", "gpt-5.5")

url = f"{endpoint}/chat/completions"

headers = {
    "Content-Type": "application/json",
    "api-key": api_key,
}

payload = {
    "model": deployment,
    "messages": [{"role": "user", "content": "Say hello in one sentence."}],
    "max_completion_tokens": 50,
}

print(f"[TEST] Testing: {url}")
print(f"   Model    : {deployment}")
print(f"   Key (last 6): ...{api_key[-6:]}")
print()

try:
    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    print(f"Status : {resp.status_code}")
    if resp.status_code == 200:
        data = resp.json()
        answer = data["choices"][0]["message"]["content"]
        print(f"[SUCCESS] Response: {answer}")
        print("\n[OK] The existing API key WORKS for gpt-5.5.")
        print("   You can set USE_AZURE_AD_AUTH_POWERFUL=False and add AZURE_OPENAI_KEY_POWERFUL to your .env and task definition.")
    else:
        print(f"[FAILED] Response body:")
        print(resp.text)
except Exception as e:
    print(f"[ERROR] {e}")
