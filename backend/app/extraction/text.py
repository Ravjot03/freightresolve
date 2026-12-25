"""Page text for a PDF, one string per page, lines rebuilt in reading order."""

import json
import math
import os
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path

from pypdf import PdfReader


@dataclass
class PageText:
    pages: list[str]
    ocr_confidence: float | None = None  # mean over OCR'd lines; None if no OCR was needed


def pypdf_reader(path: Path) -> PageText:
    """The PDF's own text layer only. Fast; scans come back empty."""
    return PageText([page.extract_text() or "" for page in PdfReader(path).pages])


def rows(boxes: list[tuple[float, float, float, str]]) -> str:
    """boxes are (left, vertical centre, height, text). Undoes a small scan rotation first."""
    if not boxes:
        return ""

    def sharpness(slope: float) -> float:
        bins: dict[int, int] = {}
        for left, centre, _, _ in boxes:
            key = round((centre - slope * left) / 3)
            bins[key] = bins.get(key, 0) + 1
        return sum(n * n for n in bins.values())

    slopes = sorted((math.tan(math.radians(d / 10)) for d in range(-20, 21)), key=abs)
    slope = max(slopes, key=sharpness)  # ties go to the smallest rotation
    ordered = sorted((c - slope * x, x, h, t) for x, c, h, t in boxes)
    lines: list[list] = [[ordered[0]]]
    for box in ordered[1:]:
        previous = lines[-1][-1]
        if box[0] - previous[0] <= 0.6 * min(box[2], previous[2]):
            lines[-1].append(box)
        else:
            lines.append([box])
    return "\n".join(
        " ".join(t for _, _, _, t in sorted(line, key=lambda b: b[1])) for line in lines
    )


@cache
def _converter():
    # Never send a locally stored Hugging Face token: the models are public.
    os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        do_ocr=True,
        do_table_structure=False,  # lines are rebuilt from cell positions instead
        generate_parsed_pages=True,
        ocr_options=RapidOcrOptions(lang=["iso:en"]),
        accelerator_options=AcceleratorOptions(num_threads=4, device=AcceleratorDevice.CPU),
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def docling_reader(path: Path) -> PageText:
    result = _converter().convert(path)
    pages, scores = [], []
    for page in result.pages:
        boxes = []
        for cell in page.parsed_page.textline_cells if page.parsed_page else []:
            box = cell.rect.to_bounding_box()
            boxes.append((box.l, (box.t + box.b) / 2, abs(box.b - box.t), cell.text.strip()))
            if cell.from_ocr:
                scores.append(cell.confidence)
        pages.append(rows(boxes))
    return PageText(pages, sum(scores) / len(scores) if scores else None)


def cached(reader, directory: Path):
    """Remembers text by file content, so re-runs do not repeat OCR."""

    def read(path: Path) -> PageText:
        import hashlib

        key = hashlib.sha256(path.read_bytes()).hexdigest()
        store = directory / f"{reader.__name__}-{key}.json"
        if store.exists():
            return PageText(**json.loads(store.read_text()))
        result = reader(path)
        directory.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(asdict(result)))
        return result

    return read
