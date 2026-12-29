from services.llm import get_llm

async def summarize_conversation(messages: list[str]) -> str:
    llm = get_llm(temperature=1)

    prompt = f"""
Summarize the following conversation for future context.
Keep it factual and short.
Do NOT add new information.

Conversation:
{chr(10).join(messages)}
"""

    return await llm.ainvoke(prompt)
