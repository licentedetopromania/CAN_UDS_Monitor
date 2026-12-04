from pathlib import Path
import subprocess

root = Path.cwd()

print("\n=== CAN UDS MONITOR - ROE DIAGNOSTICS ===")

try:
    result = subprocess.run(
        ["git", "status", "--short"],
        capture_output=True, text=True
    )
    print("\n--- Git status ---")
    print(result.stdout or "Working tree clean")
except Exception as e:
    print("Git:", e)

terms = (
    "request time error",
    "request timeout",
    "timeout",
    "response_on_event",
    "execute_roe_control",
    "p2_timeout",
)

print("\n--- Matching source lines ---")

for folder in ("gui", "uds", "transport", "can_module"):
    path = root / folder
    if not path.exists():
        continue

    for file in path.rglob("*.py"):
        try:
            lines = file.read_text(
                encoding="utf-8"
            ).splitlines()
        except Exception:
            continue

        for number, line in enumerate(lines, 1):
            if any(term in line.lower() for term in terms):
                print(f"{file}:{number}: {line.strip()}")

print("\n=== END DIAGNOSTICS ===")
