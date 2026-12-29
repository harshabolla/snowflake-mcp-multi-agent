"""
Prints lines 100-160 of your actual app/data/snowflake_adapter.py so we can
see EXACTLY what credential check is failing, since it clearly differs
from what was delivered earlier (different error message text).
Run this from apps/backend/.
"""
from pathlib import Path

path = Path("app/data/snowflake_adapter.py")
lines = path.read_text(encoding="utf-8").splitlines()

start = max(0, 1 - 1)
end = min(len(lines), 100)

for i in range(start, end):
    print(f"{i + 1:4}: {lines[i]}")
