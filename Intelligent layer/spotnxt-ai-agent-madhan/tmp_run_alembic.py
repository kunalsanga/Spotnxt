import os
import subprocess
import sys

# Define command
cmd = [r".\venv\Scripts\alembic", "upgrade", "head"]

# Run command
try:
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    print("STDOUT:", result.stdout)
    print("STDERR:", result.stderr)
except subprocess.CalledProcessError as e:
    print("ERROR:", e)
    print("STDOUT:", e.stdout)
    print("STDERR:", e.stderr)
except Exception as e:
    print("UNEXPECTED ERROR:", e)
