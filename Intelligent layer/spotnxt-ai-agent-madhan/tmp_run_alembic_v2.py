import os
import subprocess
import sys

# Define command
cmd = [r".\venv\Scripts\alembic", "upgrade", "head"]

# Run command
try:
    result = subprocess.run(cmd, capture_output=True, text=True)
    with open("alembic_full_output.txt", "w", encoding="utf-8") as f:
        f.write("STDOUT:\n")
        f.write(result.stdout)
        f.write("\n\nSTDERR:\n")
        f.write(result.stderr)
    print("Done writing to alembic_full_output.txt")
except Exception as e:
    with open("alembic_full_output.txt", "w", encoding="utf-8") as f:
        f.write(f"UNEXPECTED ERROR: {str(e)}")
    print("Error occurred, wrote to alembic_full_output.txt")
