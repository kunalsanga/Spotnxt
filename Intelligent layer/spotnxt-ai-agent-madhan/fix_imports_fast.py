import os

directories = [
    r"e:\INTERN\spotnxt-ai-agent-1\api",
    r"e:\INTERN\spotnxt-ai-agent-1\services",
    r"e:\INTERN\spotnxt-ai-agent-1\agents",
    r"e:\INTERN\spotnxt-ai-agent-1\scripts",
    r"e:\INTERN\spotnxt-ai-agent-1\tests"
]
meta_models = ["ad_accounts", "ad_set", "ads", "campaign", "ad_set_daily_summary", "campaign_creation", "creative_asset"]

for directory in directories:
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.endswith(".py"):
                filepath = os.path.join(root, file)
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        content = f.read()
                    
                    original_content = content
                    
                    # Replace meta models
                    for m in meta_models:
                        content = content.replace(f"from models.{m} import", f"from models.meta.{m} import")
                        content = content.replace(f"from models.{m}\n", f"from models.meta.{m}\n")
                    
                    # Replace google models
                    content = content.replace("from models.google_ad_account import", "from models.google.google_ad_account import")
                    content = content.replace("from models.google_campaign import", "from models.google.google_campaign import")
                    content = content.replace("from models.google_ad_group import", "from models.google.google_ad_group import")
                    content = content.replace("from models.google_ads import", "from models.google.google_ads import")
                    content = content.replace("from models.google_campaign_daily import", "from models.google.google_campaign_daily import")
                    
                    if content != original_content:
                        with open(filepath, "w", encoding="utf-8") as f:
                            f.write(content)
                        print(f"Updated {filepath}")
                except Exception as e:
                    print(f"Error processing {filepath}: {e}")
