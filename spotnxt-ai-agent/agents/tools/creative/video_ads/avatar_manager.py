import random

class AvatarManager:
    """
    The centralized casting agency. 
    Maintains strict Visual DNA profiles to ensure the exact same actor 
    is generated across multiple different video campaigns.
    """
    
    def __init__(self):
        # A predefined database of high-converting avatars
        self.avatars = {
            "modern_founder": {
                "face_id": "35-year-old male, sharp jawline, light stubble, symmetrical face, almond brown eyes",
                "hair_signature": "short textured dark brown hair parted to the side",
                "wardrobe_lock": "matte black crewneck t-shirt, clean minimalist style",
                "body_language_signature": "controlled, minimal, confident, high eye-contact",
                "voice": {"tone": "authoritative but empathetic", "speed": "1.1x", "accent": "US English"}
            },
            "gen_z_creator": {
                "face_id": "24-year-old female, glowing clear skin, expressive hazel eyes, natural makeup",
                "hair_signature": "long wavy blonde hair tucked behind the right ear",
                "wardrobe_lock": "oversized beige hoodie",
                "body_language_signature": "highly energetic, uses hand gestures, authentic and casual",
                "voice": {"tone": "upbeat and casual", "speed": "1.25x", "accent": "US English"}
            },
            "corporate_exec": {
                "face_id": "45-year-old female, sharp cheekbones, piercing blue eyes, highly professional",
                "hair_signature": "sleek straight black hair cut to a sharp bob",
                "wardrobe_lock": "tailored navy blue blazer over a crisp white silk top",
                "body_language_signature": "perfect posture, slow deliberate hand movements",
                "voice": {"tone": "calm, trustworthy, professional", "speed": "1.0x", "accent": "British English"}
            }
        }

    def get_avatar_for_audience(self, target_audience: dict) -> dict:
        """
        Dynamically selects the best actor based on the audience demographics.
        """
        print("🎭 [Agent: Casting] Selecting locked avatar for campaign...")
        
        interests = target_audience.get("interests", "").lower()
        
        # Simple decision engine for casting
        if "tiktok" in interests or "creator" in interests:
            selected_actor = self.avatars["gen_z_creator"]
            print("🎭 [Agent: Casting] Casted: Gen-Z Creator")
        elif "b2b" in interests or "enterprise" in interests:
            selected_actor = self.avatars["corporate_exec"]
            print("🎭 [Agent: Casting] Casted: Corporate Exec")
        else:
            selected_actor = self.avatars["modern_founder"]
            print("🎭 [Agent: Casting] Casted: Modern Founder")
            
        return selected_actor