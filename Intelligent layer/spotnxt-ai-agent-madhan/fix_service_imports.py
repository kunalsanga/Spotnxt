import os

directories = [
    r"e:\INTERN\spotnxt-ai-agent-1\api",
    r"e:\INTERN\spotnxt-ai-agent-1\services",
    r"e:\INTERN\spotnxt-ai-agent-1\agents",
    r"e:\INTERN\spotnxt-ai-agent-1\scripts",
    r"e:\INTERN\spotnxt-ai-agent-1\tests"
]
meta_services = ["ad_set_data", "ads_scraper", "campaign_data", "campaign_generator", "campaign_publisher", "creative_executor", "meta_api", "auth.py"]

for directory in directories:
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.endswith(".py"):
                filepath = os.path.join(root, file)
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        content = f.read()
                    
                    original_content = content
                    
                    # Replace meta services
                    for s in meta_services:
                        # clean up string to mostly just the module name
                        s_module = s.replace(".py", "")
                        content = content.replace(f"from services.{s_module} import", f"from services.meta.{s_module} import")
                        content = content.replace(f"import services.{s_module}\n", f"import services.meta.{s_module}\n")
                        content = content.replace(f"from services import {s_module}\n", f"from services.meta import {s_module}\n")
                    
                    # Replace google services
                    content = content.replace("from services.google_auth import", "from services.google.google_auth import")
                    content = content.replace("import services.google_auth", "import services.google.google_auth")
                    
                    if content != original_content:
                        with open(filepath, "w", encoding="utf-8") as f:
                            f.write(content)
                        print(f"Updated {filepath}")
                except Exception as e:
                    print(f"Error processing {filepath}: {e}")
