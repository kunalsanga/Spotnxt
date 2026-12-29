import sys

file_path = r'C:\Users\sekar\sample\spotnxt-ai-agent\migrations\versions\f0982ac24c5f_add_whatsapp_models.py'

with open(file_path, 'r') as f:
    content = f.read()

target = """    op.alter_column('agent_outcomes', 'recommendation_id',
               existing_type=sa.UUID(),
               type_=sa.Integer(),
               existing_nullable=True)"""

replacement = """    op.drop_column('agent_outcomes', 'recommendation_id')
    op.add_column('agent_outcomes', sa.Column('recommendation_id', sa.Integer(), nullable=True))"""

if target in content:
    content = content.replace(target, replacement)
    with open(file_path, 'w') as f:
        f.write(content)
    print("Fixed recommendation_id in migration.")
else:
    print("Could not find target in migration.")
