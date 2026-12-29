import os
import json
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from agents.state import AgentState
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# ✅ CORRECTLY MAPPED TO YOUR .ENV FILE
api_key = os.getenv("AZURE_OPENAI_KEY_POWERFUL") or os.getenv("AZURE_OPENAI_KEY")
azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_POWERFUL") or os.getenv("AZURE_OPENAI_ENDPOINT")
api_version = os.getenv("AZURE_API_VERSION_POWERFUL") or os.getenv("AZURE_API_VERSION")
deployment = os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT")

if azure_endpoint and "openai/v1" in azure_endpoint:
    llm = ChatOpenAI(
        model=deployment,
        api_key=api_key,
        base_url=azure_endpoint,
        temperature=1.0
    )
else:
    llm = AzureChatOpenAI(
        azure_deployment=deployment,
        openai_api_version=api_version,
        azure_endpoint=azure_endpoint,
        api_key=api_key,
        temperature=1.0 # Fixed: Model requires default temperature of 1.0
    )

def creative_generator_node(state: AgentState):
    print("\n🎨 [STEP 6] CREATIVE GENERATOR NODE EXECUTED")
    
    intent = state.get("intent", {})
    raw_text = intent.get("raw_text", "")
    policy_decision = state.get("policy_decision", {})
    disclaimer = state.get("disclaimer", "")
    past_insights = state.get("policy_insights", [])

    # 1. Build Prompt
    system_prompt = f"""
    You are an expert Meta Ads copywriter. Create a compliant ad based on the user's request.
    
    POLICY STATUS: {policy_decision.get('status', 'UNKNOWN')}
    """

    if disclaimer:
        system_prompt += f"\n\n⚠️ MANDATORY COMPLIANCE REQUIREMENT:\nYou MUST include this disclaimer exactly: '{disclaimer}'"

    if past_insights:
        system_prompt += f"\n\n🧠 PAST LEARNINGS (Apply these):"
        for insight in past_insights:
            system_prompt += f"\n- {insight}"

    system_prompt += """
    \nOUTPUT INSTRUCTIONS:
    - Return ONLY valid JSON.
    - Keys: "headline", "primary_text", "cta", "explanation".
    
    GUIDELINES:
    - "headline": Short, punchy (under 40 chars).
    - "primary_text": Persuasive body copy.
    - "cta": Learn More, Sign Up, etc.
    - "explanation": A brief strategy note explaining WHY you wrote it this way and how it meets compliance rules.
    """

    try:
        response = llm.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"Create an ad for: {raw_text}")
        ])
        
        content = response.content.strip()
        
        # 🧹 Clean JSON (Fixes markdown bugs)
        if "```" in content:
            content = content.replace("```json", "").replace("```", "").strip()

        try:
            creative_content = json.loads(content)
        except json.JSONDecodeError:
            # Fallback
            creative_content = {
                "headline": "Ad Creative",
                "primary_text": content,
                "cta": "Learn More",
                "explanation": "Generated based on standard safety guidelines."
            }

        print("📝 Generated creative:", creative_content)
        return {"generated_creative": creative_content}

    except Exception as e:
        print(f"❌ Error generating creative: {e}")
        return {"generated_creative": None}