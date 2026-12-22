"""The scripts live in the skill folder, as users get them."""

import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "hermes-plugin-sdk"
sys.path.insert(0, str(SKILL / "scripts"))
