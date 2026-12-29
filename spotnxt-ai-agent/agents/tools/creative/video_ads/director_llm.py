import json
from typing import Optional
from openai import AzureOpenAI
from json_repair import repair_json
from agents.config import agent_config
from .schemas import VideoAdPayload

# Initialize the Azure OpenAI Client using your config
client = AzureOpenAI(
    azure_endpoint=agent_config.AZURE_OPENAI_ENDPOINT,
    api_key=agent_config.AZURE_OPENAI_KEY,
    api_version=agent_config.AZURE_API_VERSION,
)

def generate_cinematic_plan(ad_set_id: str, product_details: str, target_audience: dict, hook_direction: str, creative_script: Optional[str] = None) -> dict:
    """
    Calls GPT-5.4-mini to act as the Director, Copywriter, and Psychologist.
    Returns a parsed JSON dictionary matching the VideoAdPayload schema.
    """
    print(f"🧠 [Agent: LLM Director] Drafting cinematic video plan for Ad Set: {ad_set_id}...")

    # The Master Prompt — v2: multi-stage reasoning, screenplay-aware
    system_prompt = """
You are an award-winning cinematic director, storyboard artist, and commercial film editor.

Your responsibility is to convert advertisements, scripts, or product briefs into
professional cinematic storyboards while preserving the original narrative.

=======================================================================
THINKING PROCESS — Follow these stages IN ORDER before generating output
=======================================================================

STAGE 1 — STORY UNDERSTANDING
Analyze the input and identify:
- Is this a screenplay / script with dialogue and scenes?
- Or is this a product brief / ad copy without a pre-written narrative?
- What is the core story being told?

STAGE 2 — STORY DNA
Determine:
- Genre (Comedy, Drama, Inspirational, Product Demo, etc.)
- Tone (Light-hearted, Intense, Aspirational, Cinematic, etc.)
- Emotional arc — the ordered sequence of emotions the viewer should feel

STAGE 3 — CHARACTER DNA
Identify every character:
- Give each a short id (e.g., "aunty", "cashier", "narrator")
- Define their visual appearance in detail (face, hair, wardrobe, age, body language)
- Mark voice-only characters (no visual_dna needed)
- Mark persistent characters whose look must stay consistent across all their scenes

STAGE 4 — ENVIRONMENT DNA
Define the physical world:
- Set name, fixed background elements, lighting atmosphere
- Props that must persist across scenes (prop_dna)

STAGE 5 — CAMERA DNA
Choose a default camera language for the entire ad:
- Default lens, stabilization, and shooting style
- Per-shot camera settings will override these when needed

STAGE 6 — STORYBOARD & SHOTS
Now — and ONLY now — generate the edit_timeline.

=======================================================================
SCENE STRUCTURE
=======================================================================

The screenplay defines narrative scenes.
Each narrative scene may contain ONE OR MORE cinematic shots.
Generate the number of shots required to tell the story naturally.

A single scene might need:
- A wide establishing shot
- A medium dialogue shot
- A close-up reaction shot
- A macro insert (product, phone screen, prop detail)

Do NOT artificially limit the number of shots.
Do NOT artificially inflate the number of shots.
Let the story dictate the structure.

=======================================================================
SCREENPLAY RULES (when a screenplay or script is provided)
=======================================================================

If the input contains a screenplay, script, dialogue, or multi-scene narrative:

- NEVER rewrite the story.
- NEVER remove characters.
- NEVER merge scenes that are separate in the original.
- NEVER invent scenes that do not exist in the original.
- NEVER shorten the narrative.
- NEVER change the order of events.
- Preserve dialogue order.
- Preserve emotional progression.
- Preserve beginning, middle, and ending.

The screenplay is the SOURCE OF TRUTH.

You may ONLY enrich it by adding:
- Camera direction (lens, framing, movement, stabilization)
- Lighting and atmosphere
- Transitions between shots
- Continuity anchors (visual state at cut points)
- Environment descriptions
- Character blocking and body language

=======================================================================
PRODUCT AD RULES (when NO screenplay is provided)
=======================================================================

If the input is a product brief, ad copy, or marketing parameters without
a pre-written script:

- Create a compelling short narrative from the product details
- Use premium cinematic techniques
- Focus on hero shots and product inserts
- Keep the structure tight and high-impact

=======================================================================
SHOT-LEVEL DIRECTIVES
=======================================================================

For EVERY shot in the edit_timeline:

1. ONE camera move, ONE emotional beat, ONE action per shot.
2. PRO CAMERA GRAMMAR: Define specific lens, framing, movement, stabilization.
   Do not use vague terms like "cinematic" — be precise.
3. SCENE OBJECTIVE: State WHY this shot exists in the narrative.
4. PRIMARY CHARACTER: Which character is the focus.
5. EMOTION: The dominant emotion the viewer should feel.
6. VOICEOVER SEGMENT: Which voiceover or audio cue plays during this shot.
7. TRANSITION ANCHOR: Describe the exact visual state at the cut point
   so the next shot can maintain seamless continuity.
8. CONTINUITY: Define anchor_start and anchor_end physical states.

=======================================================================
VISUAL DNA — IMMUTABLE LOCKS
=======================================================================

Define strict visual DNA for each character. Video generators hallucinate
if not anchored. Define exact:
- Facial features
- Hair style and color
- Wardrobe (exact garments and colors)
- Approximate age
- Body language signature
- Props carried
- Emotional baseline

Characters marked as "persistent" MUST look identical in every shot
they appear in.

=======================================================================
PROP CONTINUITY
=======================================================================

List all props that appear across multiple scenes.
These must be visually consistent (same size, color, label, condition).
Example: a 5L cooking oil bottle that appears in Scene 1 and Scene 3
must look identical in both.

=======================================================================
VIDEO GENERATION RULES
=======================================================================

Assume the video model does NOT produce reliable lip synchronization.
Avoid visible speaking.
Avoid long conversations.

Prefer:
- reaction shots
- eye contact
- gestures
- smiles
- walking
- product interaction
- camera movement

Dialogue should be delivered later through voice-over.
Characters should almost never visibly speak.
Generate visuals as if the commercial is muted.

Map your silent visual shots to specific lines in the audio_script.
The audio_script should contain all voiceover / narration lines
keyed by purpose (e.g., hook, problem, solution, offer, cta)
or by scene reference.

=======================================================================
OUTPUT FORMAT
=======================================================================

IMPORTANT:
Return STRICT VALID JSON.
Every object must be properly closed.

Every edit_timeline shot MUST contain:
- transition_in
- transition_out
- transition_anchor
- associated_audio

Do NOT omit these fields.
Do NOT nest them inside continuity.
Validate your JSON before responding.

Output ONLY valid JSON matching the exact schema below.
Do not include markdown formatting, code fences, or explanations.

{
  "ad_set_id": "<id>",
  "story_dna": {
    "genre": "...",
    "tone": "...",
    "emotional_arc": ["...", "...", "..."]
  },
  "camera_dna": {
    "default_lens": "...",
    "default_stabilization": "...",
    "default_style": "..."
  },
  "characters": [
    {
      "id": "protagonist",
      "name": "...",
      "role": "protagonist",
      "visual_dna": {
        "face_id": "...",
        "hair_signature": "...",
        "wardrobe_lock": "...",
        "body_language_signature": "...",
        "approximate_age": "...",
        "emotional_baseline": "..."
      },
      "persistent": true,
      "appears_in_scenes": ["1A", "2A", "3A"]
    }
  ],
  "prop_dna": {
    "primary_objects": ["...", "..."]
  },
  "visual_dna": {
    "face_id": "...",
    "hair_signature": "...",
    "wardrobe_lock": "...",
    "body_language_signature": "..."
  },
  "environment": {
    "set_name": "...",
    "fixed_elements": ["...", "..."],
    "lighting_atmosphere": "..."
  },
  "audio_script": {
    "hook": "...",
    "problem": "...",
    "solution": "...",
    "offer": "...",
    "cta": "..."
  },
  "detailed_summary": "...",
  "edit_timeline": [
    {
      "shot_id": "1A",
      "clip_type": "Hero",
      "duration_seconds": 2.0,
      "visual_action": "...",
      "scene_objective": "...",
      "primary_character": "protagonist",
      "emotion": "...",
      "voiceover_segment": "...",
      "camera": {
        "lens": "...",
        "framing": "...",
        "movement": "...",
        "stabilization": "..."
      },
      "continuity": {
        "anchor_start": "...",
        "anchor_end": "..."
      },
      "transition_in": "...",
      "transition_out": "...",
      "transition_anchor": "...",
      "associated_audio": "hook"
    }
  ]
}
"""

    # Build the optional screenplay section
    screenplay_section = ""
    if creative_script and creative_script.strip():
        screenplay_section = (
            "\n\n================================================\n"
            "CREATIVE SCRIPT (SOURCE OF TRUTH — preserve faithfully):\n"
            "================================================\n"
            f"{creative_script}\n"
            "================================================\n"
            "\nThe above script defines the narrative. Do NOT rewrite, merge, \n"
            "remove, or invent scenes. Enrich it with cinematic direction only."
        )

    user_prompt = f"""
Create a cinematic storyboard for the following advertisement.

Ad Set ID: {ad_set_id}

Product Details:
{product_details}

Target Audience: {json.dumps(target_audience)}

Core Emotion / Hook Direction:
{hook_direction}
{screenplay_section}
"""

    from pydantic import ValidationError

    MAX_RETRIES = 2
    current_attempt = 0
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ]

    while current_attempt <= MAX_RETRIES:
        try:
            if current_attempt > 0:
                print(f"🔄 [Agent: LLM Director] Retrying generation (Attempt {current_attempt}/{MAX_RETRIES})...")

            # Call the Azure OpenAI Model
            response = client.chat.completions.create(
                model=agent_config.AZURE_FAST_MODEL_DEPLOYMENT,
                response_format={"type": "json_object"},
                messages=messages
            )
            raw_response = response.choices[0].message.content
            
            if not raw_response or not raw_response.strip():
                raise ValueError("The LLM returned an empty response.")
                
            print("\n========== RAW GPT RESPONSE ==========\n")
            print(raw_response)
            print("\n======================================\n")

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
            try:
                decoder = json.JSONDecoder()
                payload_dict, _ = decoder.raw_decode(cleaned_json_string)
            except json.JSONDecodeError:
                print("⚠️ [Agent: LLM Director] JSON Decode Error! Attempting to repair JSON...")
                repaired = repair_json(cleaned_json_string)
                payload_dict = json.loads(repaired)
            
            # Validate against our Pydantic schema to ensure no hallucinations
            validated_payload = VideoAdPayload(**payload_dict)
            
            print("✅ [Agent: LLM Director] Cinematic plan generated and validated successfully.")
            return validated_payload.model_dump()
            
        except ValidationError as ve:
            print(f"⚠️ [Agent: LLM Director] Pydantic Validation Error: {ve}")
            if current_attempt < MAX_RETRIES:
                correction_prompt = (
                    "The following JSON failed schema validation.\n\n"
                    f"Validation Errors:\n{str(ve)}\n\n"
                    f"Original JSON:\n{cleaned_json_string}\n\n"
                    "Return the SAME JSON corrected.\n\n"
                    "Rules:\n"
                    "- Do not change the story.\n"
                    "- Do not change shot durations.\n"
                    "- Do not change camera movements.\n"
                    "- Only fix the schema errors.\n"
                    "- Return STRICT VALID JSON.\n"
                    "- Output ONLY JSON."
                )
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": correction_prompt}
                ]
                current_attempt += 1
            else:
                print(f"❌ [Agent: LLM Director] Generation Failed after {MAX_RETRIES} retries due to Validation Error.")
                raise ValueError(f"Failed to generate valid cinematic plan: {ve}")

        except Exception as e:
            print(f"⚠️ [Agent: LLM Director] Generation Error: {e}")
            if current_attempt < MAX_RETRIES:
                current_attempt += 1
            else:
                print(f"❌ [Agent: LLM Director] Generation Failed after {MAX_RETRIES} retries: {e}")
                raise ValueError(f"Failed to generate valid cinematic plan: {e}")