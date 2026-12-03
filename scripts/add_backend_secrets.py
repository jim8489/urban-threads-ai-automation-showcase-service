"""Add the two backend-only secrets to the existing project-root .env safely."""

from __future__ import annotations

import secrets
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
REQUIRED_KEYS = ("AUTOMATION_SERVICE_TOKEN", "DJANGO_SECRET_KEY")
PLACEHOLDERS = {"", "CHANGE_ME", "REPLACE_WITH_A_RANDOM_SECRET", "REPLACE_WITH_A_DIFFERENT_RANDOM_SECRET"}


def main() -> None:
    if not ENV_FILE.is_file():
        raise SystemExit("Root .env file not found. Run this script from the extracted project patch after confirming .env exists.")

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    generated: list[str] = []
    for key in REQUIRED_KEYS:
        matching = [index for index, line in enumerate(lines) if line.startswith(f"{key}=")]
        if len(matching) > 1:
            raise SystemExit(f"Multiple {key} entries found in .env. Resolve the duplicates manually, then rerun this script.")
        if matching:
            index = matching[0]
            existing = lines[index].split("=", 1)[1].strip().strip("\"'")
            if existing not in PLACEHOLDERS:
                continue
            lines[index] = f"{key}={secrets.token_urlsafe(48)}"
        else:
            lines.append(f"{key}={secrets.token_urlsafe(48)}")
        generated.append(key)

    ENV_FILE.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    ENV_FILE.chmod(0o600)
    if generated:
        print("Generated secure values for: " + ", ".join(generated))
    else:
        print("Both backend secrets already exist; no changes made.")
    print("Secret values were not printed. Keep .env out of Git.")


if __name__ == "__main__":
    main()
