import json
from openai import AzureOpenAI
from agents.config import agent_config
from .schemas import VideoAdPayload

# Initialize the Azure OpenAI Client using your config
client = AzureOpenAI(
    azure_endpoint=agent_config.AZURE_OPENAI_ENDPOINT,
    api_key=agent_config.AZURE_OPENAI_KEY,
    api_version=agent_config.AZURE_API_VERSION,
)

def generate_cinematic_plan(ad_set_id: str, product_details: str, target_audience: dict, hook_direction: str, user_idea: str = "", storyboard_image_b64: str = "") -> dict:
    """
    Calls GPT-5.4-mini to act as the Director, Copywriter, and Psychologist.
    Returns a parsed JSON dictionary matching the VideoAdPayload schema.
    """
    print(f"🧠 [Agent: LLM Director] Drafting cinematic video plan for Ad Set: {ad_set_id}...")

    # The Master Prompt
    system_prompt = """
    You are an elite AI Cinematic Director and Lead Editor for a high-performance ad agency.
    You are designing a premium, "Apple-style" video ad. 

    YOUR CORE DIRECTIVES:
    1. SHOT-BASED EDITING, NOT MACRO SCENES: Break the narrative into micro-shots (0.5s to 2.5s usable duration). 
       - Give Veo exactly ONE camera move, ONE emotional beat, and ONE action per shot.
       - Interleave "Hero" shots (featuring the avatar) with "B-Roll" inserts (macro details, UI screens, charts) for premium pacing.
    
    2. STRICT PROP & BRAND ISOLATION: Do NOT put brands, logos, or late-reveal props into the global `environment.fixed_elements` or `visual_dna` if they do not belong in Scene 1. Global elements appear in EVERY scene. If an object is only revealed later, describe it ONLY inside that specific scene's `visual_action`!

    3. SCENE LIMIT: You MUST output exactly 2 to 5 shots in the edit_timeline. Together they will form a dynamic micro-campaign.

    4. DYNAMIC ACTION: Describe dynamic camera movements (e.g., fast push-in, orbital tracking) and active character movement. Make the prompt cinematic and photorealistic.

    5. PRO CAMERA GRAMMAR: Use exact Hollywood terminology. Define the lens (e.g., 35mm anamorphic), framing, movement, and stabilization. Avoid generic terms.

    6. STORYBOARD VISION (IF PROVIDED): If a storyboard image is provided, analyze the panels and visual narrative. Translate that exact visual story into the `edit_timeline` micro-shots, capturing the exact actions and camera angles shown in the storyboard.

    7. DECOUPLED AUDIO: The visuals will be generated silently. Map your visual shots to specific lines in the `audio_script`.

    7. DETAILED SUMMARY: Include a highly descriptive, human-readable summary of how the video will look, feel, and the story it will tell. This is to help the user visualize the final output before generation.

    OUTPUT FORMAT:
    Output ONLY valid JSON matching the exact schema requested. Do not include markdown formatting or explanations.
    {
      "ad_set_id": "<id>",
      "visual_dna": {
        "face_id": "...", "hair_signature": "...", "wardrobe_lock": "...", "body_language_signature": "..."
      },
      "environment": {
        "set_name": "...", "fixed_elements": ["...", "..."], "lighting_atmosphere": "..."
      },
      "audio_script": {
        "hook": "...", "problem": "...", "solution": "...", "offer": "...", "cta": "..."
      },
      "detailed_summary": "...",
      "edit_timeline": [
        {
          "shot_id": "1A",
          "clip_type": "Hero",
          "duration_seconds": 1.5,
          "visual_action": "...",
          "camera": { "lens": "...", "framing": "...", "movement": "...", "stabilization": "..." },
          "continuity": { "anchor_start": "...", "anchor_end": "..." },
          "transition_in": "...", "transition_out": "...",
          "associated_audio": "hook"
        }
      ]
    }
    """

    user_prompt = f"""
    Draft a cinematic video ad campaign with the following parameters:
    - Ad Set ID: {ad_set_id}
    - Product Details: {product_details}
    - Target Audience: {json.dumps(target_audience)}
    - Core Emotion / Hook Direction: {hook_direction}
    - Director's Custom Idea/Vision (HIGH PRIORITY): {user_idea if user_idea else 'Use your best cinematic judgment.'}
    """

    user_message_content = [{"type": "text", "text": user_prompt}]
    
    if storyboard_image_b64:
        # Ensure it has the correct prefix for Azure Vision
        if not storyboard_image_b64.startswith("data:image"):
            # Try to guess mime type or default to jpeg
            mime = "image/png" if "png" in storyboard_image_b64[:30].lower() else "image/jpeg"
            img_url = f"data:{mime};base64,{storyboard_image_b64}"
        else:
            img_url = storyboard_image_b64
            
        user_message_content.append({
            "type": "image_url",
            "image_url": {
                "url": img_url
            }
        })
        print("👁️ [Agent: LLM Director] Storyboard image detected. Using Vision capabilities.")

    try:
        # Call the Azure OpenAI Model
        response = client.chat.completions.create(
            model=agent_config.AZURE_FAST_MODEL_DEPLOYMENT,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message_content}
            ]
        )
        raw_response = response.choices[0].message.content
        
        if not raw_response or not raw_response.strip():
            raise ValueError("The LLM returned an empty response.")
            
        print(f"--- DUMPING RAW RESPONSE ---\n{raw_response[:200]}...\n----------------------------")

        # Robust parsing: strip out markdown block if the LLM provided one
        cleaned_json_string = raw_response.strip()
        if cleaned_json_string.startswith("```json"):
            cleaned_json_string = cleaned_json_string[7:]
        if cleaned_json_string.startswith("```"):
            cleaned_json_string = cleaned_json_string[3:]
        if cleaned_json_string.endswith("```"):
            cleaned_json_string = cleaned_json_string[:-3]
        cleaned_json_string = cleaned_json_string.strip()

        # Parse and validate the JSON string into a Python dictionary
        payload_dict = json.loads(cleaned_json_string)
        
        # Validate against our Pydantic schema to ensure no hallucinations
        validated_payload = VideoAdPayload(**payload_dict)
        
        print("✅ [Agent: LLM Director] Cinematic plan generated and validated successfully.")
        return validated_payload.model_dump()
        
    except Exception as e:
        print(f"❌ [Agent: LLM Director] Generation Failed: {e}")
        raise ValueError(f"Failed to generate valid cinematic plan: {e}")