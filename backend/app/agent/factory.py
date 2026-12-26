"""Builds the running application from settings: offline stand-ins or live models."""

from pathlib import Path

from app.agent.brain import FakeBrain
from app.agent.live import ModelBrain
from app.agent.runtime import Runtime
from app.config import ROOT, Settings
from app.extraction.ingest import make_extractor
from app.extraction.llm import ModelExtractor
from app.extraction.patterns import parse
from app.extraction.text import cached, docling_reader
from app.llm import Meter, Models
from app.sim.carrier import local_simulator


def build_runtime(settings: Settings, work: Path | None = None) -> Runtime:
    work = work or settings.work_dir
    reader = cached(docling_reader, ROOT / "var" / "text-cache")
    calls: list = []
    if settings.llm_mode == "live":
        models = Models(settings, Meter(settings.max_spend_usd, record=calls.append))
        brain = ModelBrain(models, settings.model_agent)
        parser = ModelExtractor(models, settings.model_extraction)
    else:
        brain, parser = FakeBrain(), parse
    carrier = local_simulator(work, settings.carrier_dir)
    return Runtime(
        settings.database_url,
        work,
        carrier,
        brain=brain,
        extractor=make_extractor(reader, parser),
        calls=calls,
    )
