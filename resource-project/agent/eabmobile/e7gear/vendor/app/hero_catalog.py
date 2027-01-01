"""Register sourced heroes independently of the original workbook builds."""
from copy import deepcopy
import json
from pathlib import Path


ADDITIONAL_HEROES_PATH = Path(__file__).parent / "data" / "additional_heroes.json"


def load_additional_heroes(path=None):
    """Read names and provenance without inventing builds or stat priorities."""
    path = ADDITIONAL_HEROES_PATH if path is None else Path(path)
    if not path.exists():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("heroes"), list):
        raise ValueError("추가 영웅 목록 형식을 확인해 주세요.")
    heroes = {}
    for record in document["heroes"]:
        if (not isinstance(record, dict) or not isinstance(record.get("hero"), str) or
                not record["hero"].strip() or len(record["hero"]) > 100):
            raise ValueError("추가 영웅 이름을 확인해 주세요.")
        entry = deepcopy(record)
        entry["hero"] = entry["hero"].strip()
        heroes.setdefault(entry["hero"], entry)
    return list(heroes.values())


# Both selection metadata and preset validation use the same loaded registry.
# Bundled data changes take effect when the local server is restarted.
ADDITIONAL_HEROES = load_additional_heroes()


def registered_hero_names(workbook_builds, additional=None):
    records = ADDITIONAL_HEROES if additional is None else additional
    from app.meta_targets import hero_records
    return frozenset(build["hero"] for build in workbook_builds) | frozenset(
        record["hero"] for record in records) | frozenset(row["name"] for row in hero_records())
