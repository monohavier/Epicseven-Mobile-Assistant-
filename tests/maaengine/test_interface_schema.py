"""Validate interface.json and the pipeline against MaaFramework's own JSON schemas (vendored under fixtures/)."""
import json, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
R=ROOT/'resource-project'; FIXTURES=ROOT/'tests'/'maaengine'/'fixtures'
try:
    import jsonschema
    from referencing import Registry, Resource
    from referencing.exceptions import NoSuchResource
except ImportError:
    jsonschema=None

def registry():
    """The pipeline schema references its sibling files by a relative URI; serve them from the fixtures folder."""
    def retrieve(uri):
        path=FIXTURES/uri.lstrip('./')
        if not path.is_file(): raise NoSuchResource(uri)
        return Resource.from_contents(json.loads(path.read_text(encoding='utf-8')))
    return Registry(retrieve=retrieve)

def validate(document,schema_name):
    schema=json.loads((FIXTURES/schema_name).read_text(encoding='utf-8'))
    jsonschema.validators.validator_for(schema)(schema,registry=registry()).validate(document)

@unittest.skipUnless(jsonschema is not None,'jsonschema required (.venv)')
class SchemaTests(unittest.TestCase):
    def test_interface_follows_project_interface_v2(self):
        validate(json.loads((R/'interface.json').read_text(encoding='utf-8')),'interface.schema.json')
    def test_pipeline_files_follow_the_pipeline_schema(self):
        files=sorted((R/'resource'/'pipeline').glob('*.json'))
        self.assertEqual([path.name for path in files],['event.json','exploration.json','gearjudge.json','penguin.json','probe.json','shop.json'])
        for path in files:
            validate(json.loads(path.read_text(encoding='utf-8')),'pipeline.schema.json')

if __name__=='__main__': unittest.main()
