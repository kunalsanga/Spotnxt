import os

directories = [
    r"e:\INTERN\spotnxt-ai-agent-1\api",
    r"e:\INTERN\spotnxt-ai-agent-1\services",
    r"e:\INTERN\spotnxt-ai-agent-1\agents",
    r"e:\INTERN\spotnxt-ai-agent-1\scripts",
    r"e:\INTERN\spotnxt-ai-agent-1\tests"
]
meta_schemas = ["ads", "audit_report", "creative_analysis", "promotion", "recommendation", "sentiment_analysis", "schemas"]

for directory in directories:
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.endswith(".py"):
                filepath = os.path.join(root, file)
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        content = f.read()
                    
                    original_content = content
                    
                    # Replace meta schemas
                    for s in meta_schemas:
                        content = content.replace(f"from schemas.{s} import", f"from schemas.meta.{s} import")
                        content = content.replace(f"import schemas.{s}\n", f"import schemas.meta.{s}\n")
                        content = content.replace(f"from schemas import {s}\n", f"from schemas.meta import {s}\n")
                    
                    # Also replace any google_ schemas if they were left out
                    content = content.replace("from schemas.google_", "from schemas.google.google_")
                    
                    if content != original_content:
                        with open(filepath, "w", encoding="utf-8") as f:
                            f.write(content)
                        print(f"Updated {filepath}")
                except Exception as e:
                    print(f"Error processing {filepath}: {e}")
