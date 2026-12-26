"""A throwaway golden-only inbox and database for the browser test."""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from data.generator.build import build  # noqa: E402
from tests.integration.golden import golden_documents  # noqa: E402

out = ROOT / "var" / "e2e"
shutil.rmtree(out, ignore_errors=True)
build(out / "data", seed=42, count=60)
golden_documents(out / "data", out / "inbox")
