import os
import sys

# Add migrations folder to path if needed
sys.path.insert(0, os.path.abspath("."))

from alembic.config import Config
from alembic.script import ScriptDirectory

def get_history():
    config = Config("alembic.ini")
    script = ScriptDirectory.from_config(config)
    
    for revision in script.walk_revisions():
        print(f"Revision: {revision.revision}")
        print(f"Parent: {revision.down_revision}")
        print(f"Message: {revision.doc}")
        print("-" * 20)

if __name__ == "__main__":
    get_history()
