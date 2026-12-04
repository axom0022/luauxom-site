from luaast import walk
from staticpasses import unknown2, tablevalue, unparen
from constantvalues import datamodel, helper2
from programdecode import programerror

def opcodemaps(tree):
    model = datamodel(tree)
    results = []

    def process(body, env):
        for s in body:
            if s.tag not in ('local', 'assign'):
                continue
            targets = s.get('names', s.get('targets', []))
            values = []
            if len(targets) != len(s['values']):
                for k in targets:
                    if k.tag == 'var':
                        env[k.get('binding')] = unknown2
                continue
            for value in s['values']:
                try:
                    model.budget = 0
                    v = model.evaluate(value, env)
                except (programerror, ValueError, TypeError, KeyError):
                    v = unknown2
                values.append(v)
                if isinstance(v, tablevalue) and len(v.values) >= 240 and all((type(k) == type(w) == int and 0 <= k <= 255 and (0 <= w <= 255) for k, w in v.values.items())):
                    results.append(dict(v.values))
            for target, v in zip(targets, values):
                if target.tag == 'var':
                    env[target.get('binding')] = v
                elif target.tag == 'index' and v is not unknown2:
                    try:
                        base = model.evaluate(target['base'], env)
                        key = model.evaluate(target['key'], env)
                        if isinstance(base, tablevalue) and key is not unknown2 and (key is not None):
                            base.values[key] = v
                    except (programerror, ValueError, TypeError, KeyError):
                        pass
    for f in walk(tree):
        if f.tag != 'function' or len(f['params']) != 12:
            continue
        env = {}
        for s in f['body']:
            if s.tag == 'while':
                break
            process([s], env)

        def scan(body):
            if any((s.tag == 'assign' and any((unparen(v).tag == 'table' and len(unparen(v)['fields']) >= 240 for v in s['values'])) for s in body)):
                localenv = {k: tablevalue(dict(v.values)) if isinstance(v, tablevalue) else v for k, v in env.items()}
                process(body, localenv)
            for s in body:
                if s.tag == 'if':
                    for c, b in s['arms']:
                        scan(b)
                    scan(s['other'])
                elif s.tag in ('do', 'while'):
                    scan(s['body'])
        scan(f['body'])
    unique = {tuple(sorted(m.items())): m for m in results}
    return list(unique.values())
