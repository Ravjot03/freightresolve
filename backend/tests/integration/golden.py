"""Loads only the golden shipment's paperwork (PRD 5.4) from the generated dataset."""

import json
import shutil
from pathlib import Path


def golden_case(dataset: Path) -> dict:
    cases = json.loads((dataset / "truth/cases.json").read_text())
    return next(c for c in cases if c["variant"] == "golden")


def golden_documents(dataset: Path, out: Path) -> Path:
    pro = golden_case(dataset)["pro_number"]
    manifest = json.loads((dataset / "documents/manifest.json").read_text())
    wanted = [e for e in manifest if e["type"] == "agreement" or e["file"].startswith(pro)]
    out.mkdir(parents=True)
    for entry in wanted:
        shutil.copy(dataset / "documents" / entry["file"], out / entry["file"])
    (out / "manifest.json").write_text(json.dumps(wanted))
    return out
