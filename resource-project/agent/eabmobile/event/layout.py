"""EAB's two files of the event, as it ships them (converted by tools/convert_event.py): the screen layout (the
markers with their regions and thresholds, the colour regions, the points) and the event's constants (EAB's
event_config.json: the waits and the retries, none of them an option in EAB's GUI). Standard library only."""
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'


@lru_cache(maxsize=None)
def event_layout() -> dict:
    return json.loads((DATA / 'event_layout.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=None)
def event_config() -> dict:
    return json.loads((DATA / 'event_config.json').read_text(encoding='utf-8'))
