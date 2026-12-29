import requests
import google.auth
import google.auth.transport.requests
import base64
import os

PROJECT_ID = "image-generation-492417"
LOCATION = "us-central1"

MODELS = {
    "fast": "imagen-4.0-fast-generate-001",
    "standard": "imagen-4.0-generate-001",
    "ultra": "imagen-4.0-ultra-generate-001"
}

URL_TEMPLATE = "https://{location}-aiplatform.googleapis.com/v1/projects/{project}/locations/{location}/publishers/google/models/{model}:predict"

PROMPT = """
Luxury style advertisement image for a premium millet dosa mix brand.
Minimal aesthetic, elegant composition, soft shadows, beige or light background.
Show crispy dosa with subtle steam, styled in premium food photography.
Place modern premium packaging in the scene.

Include Tamil text on the image:
'100% இயற்கை கேழ்வரகு தோசை மாவு'

Typography should be clean, premium, and clearly readable.
Text should be placed like a headline (top or center).

Focus on quality, health, and organic appeal.
Ultra realistic, cinematic lighting, commercial advertising style.
"""

def get_access_token():
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    request = google.auth.transport.requests.Request()
    credentials.refresh(request)
    return credentials.token


def generate_images(model_key, model_name, output_dir):
    token = get_access_token()

    url = URL_TEMPLATE.format(
        location=LOCATION,
        project=PROJECT_ID,
        model=model_name
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    body = {
        "instances": [
            {"prompt": PROMPT}
        ],
        "parameters": {
            "sampleCount": 2,  # generate 2 variations per model
            "aspectRatio": "1:1",
            "enhancePrompt": True
        }
    }

    response = requests.post(url, headers=headers, json=body)

    if response.status_code != 200:
        print(f"❌ Error ({model_key}):", response.text)
        return

    data = response.json()

    for i, pred in enumerate(data["predictions"]):
        image_base64 = pred["bytesBase64Encoded"]
        image_bytes = base64.b64decode(image_base64)

        output_path = os.path.join(output_dir, f"{model_key}_{i+1}.png")

        with open(output_path, "wb") as f:
            f.write(image_bytes)

        print(f"✅ Saved: {output_path}")


def main():
    base_dir = "outputs"
    os.makedirs(base_dir, exist_ok=True)

    for model_key, model_name in MODELS.items():
        print(f"\n🚀 Generating for: {model_key}")

        model_dir = os.path.join(base_dir, model_key)
        os.makedirs(model_dir, exist_ok=True)

        generate_images(model_key, model_name, model_dir)


if __name__ == "__main__":
    main()
