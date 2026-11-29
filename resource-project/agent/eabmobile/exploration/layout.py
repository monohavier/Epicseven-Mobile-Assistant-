"""The two layout files of the exploration, as EAB ships them (converted by tools/convert_exploration.py):
recruitment_layout.json (the classes, the hero catalog, the recruitment screens' timings and points) and
node_layout.json (the node markers, the event registry, the node stage's timings). Standard library only."""
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'


@lru_cache(maxsize=None)
def recruitment_layout() -> dict:
    return json.loads((DATA / 'recruitment_layout.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=None)
def node_layout() -> dict:
    return json.loads((DATA / 'node_layout.json').read_text(encoding='utf-8'))


def heroes_of(class_id: str) -> list:
    """The ids of the heroes of one class, in the catalog's order."""
    return [hero_id for hero_id, hero in recruitment_layout()['heroes'].items() if hero['class'] == class_id]
