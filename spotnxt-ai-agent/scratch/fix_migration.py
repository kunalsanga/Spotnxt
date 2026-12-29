import sys

file_path = r'C:\Users\sekar\sample\spotnxt-ai-agent\migrations\versions\f0982ac24c5f_add_whatsapp_models.py'

with open(file_path, 'r') as f:
    content = f.read()

target = "from sqlalchemy.dialects import postgresql\n"
replacement = "from sqlalchemy.dialects import postgresql\nimport models\n"

if target in content:
    content = content.replace(target, replacement)
    with open(file_path, 'w') as f:
        f.write(content)
    print("Fixed migration file successfully.")
else:
    print("Target string not found in migration file.")
