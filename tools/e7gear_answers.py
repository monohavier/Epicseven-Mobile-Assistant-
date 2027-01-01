"""What e7gear's engine answers for a fixed set of gears, asked the way the app asks it (the site's two requests, through
the engine's own JSON door). Used twice on the same gears: once on the site's engine bundle as it is, which writes the
answers this project keeps (tests/fixtures/e7gear-golden.json), and once by the tests on the vendored engine — the two
have to be the same.

Usage: python3 -I tools/e7gear_answers.py <engine folder> <corpus.json> <out.json>
The folder holds `web_api.py` and `app/` as the site's bundle does. Run it with -I from somewhere else.
"""
import json
import sys

GRADES = ('warlord', 'emperor', 'legend')


def answers(dispatch_json, corpus):
    """`dispatch_json(path, body_json)` is the engine's own door; `corpus` a list of engine items."""
    out = {'hero_specs': json.loads(dispatch_json('/api/hero-specs', '{}'))}
    for grade in GRADES:
        settings = {'rta_target_grade': grade, 'hero_specs': out['hero_specs']['profiles']}
        results = []
        for at in range(0, len(corpus), 4):
            body = json.dumps({'items': corpus[at:at + 4], 'hero': None, 'recheck': False, 'settings': settings}, ensure_ascii=False)
            results.extend(json.loads(dispatch_json('/api/evaluate-inventory', body))['results'])
        out[grade] = results
    return out


def main(engine_folder, corpus_path, out_path):
    sys.path.insert(0, engine_folder)
    import web_api
    corpus = json.load(open(corpus_path, encoding='utf-8'))
    with open(out_path, 'w', encoding='utf-8') as handle:
        json.dump(answers(web_api.dispatch_json, corpus), handle, ensure_ascii=False, sort_keys=True)
    print('answers for %d gears x %d grades -> %s' % (len(corpus), len(GRADES), out_path))


if __name__ == '__main__':
    main(*sys.argv[1:4])
