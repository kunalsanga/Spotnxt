import os

directories = [
    r"e:\INTERN\spotnxt-ai-agent-1\api",
    r"e:\INTERN\spotnxt-ai-agent-1\services",
    r"e:\INTERN\spotnxt-ai-agent-1\agents",
    r"e:\INTERN\spotnxt-ai-agent-1\scripts",
    r"e:\INTERN\spotnxt-ai-agent-1\tests"
]

for directory in directories:
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.endswith(".py"):
                filepath = os.path.join(root, file)
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        content = f.read()
                    
                    original_content = content
                    
                    # update sentiment_api path
                    content = content.replace("from services.sentiment_api import", "from services.meta.sentiment_api import")
                    
                    if content != original_content:
                        with open(filepath, "w", encoding="utf-8") as f:
                            f.write(content)
                        print(f"Updated {filepath}")
                except Exception as e:
                    print(f"Error processing {filepath}: {e}")
