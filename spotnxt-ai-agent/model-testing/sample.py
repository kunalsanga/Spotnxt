import requests
import google.auth
import google.auth.transport.requests
import base64

PROJECT_ID = "image-generation-492417"
LOCATION = "us-central1"
MODEL = "imagen-4.0-fast-generate-001"

URL = f"https://{LOCATION}-aiplatform.googleapis.com/v1/projects/{PROJECT_ID}/locations/{LOCATION}/publishers/google/models/{MODEL}:predict"


def get_access_token():
    credentials, _ = google.auth.default()
    request = google.auth.transport.requests.Request()
    credentials.refresh(request)
    return credentials.token


def generate_image(prompt):
    token = get_access_token()

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    body = {
        "instances": [
            {
                "prompt": prompt
            }
        ],
        "parameters": {
            "sampleCount": 1,
            "aspectRatio": "1:1"
        }
    }

    response = requests.post(URL, headers=headers, json=body)

    if response.status_code != 200:
        print("❌ Error:", response.text)
        return

    data = response.json()

    image_base64 = data["predictions"][0]["bytesBase64Encoded"]
    image_bytes = base64.b64decode(image_base64)

    with open("output.png", "wb") as f:
        f.write(image_bytes)

    print("✅ Image saved as output.png")


if __name__ == "__main__":
    prompt = "High converting Meta ad creative for millet dosa mix, modern clean style, food photography"
    generate_image(prompt)
