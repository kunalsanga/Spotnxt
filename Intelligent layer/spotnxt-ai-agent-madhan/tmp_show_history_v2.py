import os
import sys

# Add migrations folder to path if needed
sys.path.insert(0, os.path.abspath("."))

from alembic.config import Config
from alembic.script import ScriptDirectory

def get_history():
    config = Config("alembic.ini")
    script = ScriptDirectory.from_config(config)
    
    with open("tmp_history_output.txt", "w") as f:
        for revision in script.walk_revisions():
            msg = f"Revision: {revision.revision}\nParent: {revision.down_revision}\nMessage: {revision.doc}\n{'-'*20}\n"
            f.write(msg)
            print(msg)

if __name__ == "__main__":
    get_history()
