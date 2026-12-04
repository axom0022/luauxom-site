from luaast import walk
from staticpasses import model2, tablevalue, unknown2, unparen, truth

class brancherror(ValueError):
    pass

def discoverbranches(tree):
    model = model2(tree, {})
    found = {}
    for f in walk(tree):
        if f.tag != 'function' or len(f['params']) != 4:
            continue
        pcbase = f['params'][2].get('binding')
        data = f['params'][3].get('binding')
        selector = f['params'][1].get('binding')
        operands = {}
        for s in f['body']:
            if s.tag == 'local' and len(s['names']) == len(s['values']) == 2:
                for k, v in zip(s['names'], s['values']):
                    v = unparen(v)
                    if v.tag == 'index' and unparen(v['base']).tag == 'var' and (unparen(v['base']).get('binding') == data):
                        i = model.evaluate(v['key'], {})
                        if i in (1, 2):
                            operands[k.get('binding')] = i
        if set(operands.values()) != {1, 2}:
            continue
        for s in f['body']:
            if s.tag != 'if' or len(s['arms']) < 8:
                continue
            rules = {}
            valid = True
            for cond, body in s['arms']:
                cond = unparen(cond)
                if cond.tag != 'binary' or cond['op'] != '==' or unparen(cond['left']).tag != 'var' or (unparen(cond['left']).get('binding') != selector):
                    valid = False
                    break
                op = model.evaluate(cond['right'], {})
                if type(op) != int:
                    valid = False
                    break
                targets = {x['targets'][0].get('binding') for x in walk(body) if x.tag == 'assign' and len(x['targets']) == len(x['values']) == 1 and (x['targets'][0].tag == 'var')}
                if len(targets) != 1:
                    valid = False
                    break
                target = next(iter(targets))
                offsets = set()
                for x in walk(body):
                    if x.tag == 'assign':
                        if len(x['targets']) != 1 or len(x['values']) != 1:
                            valid = False
                            break
                        value = model.evaluate(x['values'][0], {pcbase: tablevalue({5: 0})})
                        if type(value) != int:
                            valid = False
                            break
                        offsets.add(value)
                if len(offsets) != 2:
                    valid = False
                    break
                rules[op] = {'pcbase': pcbase, 'operands': operands, 'target': target, 'body': body, 'offsets': sorted(offsets)}
            if valid:
                for op, rule in rules.items():
                    if op in found:
                        raise brancherror('ambiguous branch callback opcode')
                    found[op] = rule
    return found

def branchtarget(rule, pc, values):
    if any((v is not None and type(v) not in (bool, int, float, bytes) for k, v in values.values.items() if k in (1, 2))):
        raise brancherror('runtime-dependent callback comparison requires CFG lifting')
    model = model2([], {})
    env = {rule['pcbase']: tablevalue({5: pc})}
    for b, i in rule['operands'].items():
        env[b] = values.values.get(i)

    def seq(body):
        for s in body:
            if s.tag == 'assign' and len(s['targets']) == len(s['values']) == 1 and (s['targets'][0].get('binding') == rule['target']):
                value = model.evaluate(s['values'][0], env)
                if type(value) != int:
                    raise brancherror('unresolved callback branch destination')
                env[rule['target']] = value
            elif s.tag == 'if':
                chosen = s['other']
                for condition, arm in s['arms']:
                    value = model.evaluate(condition, env)
                    if value is unknown2:
                        raise brancherror('runtime-dependent branch requires source CFG lifting')
                    if truth(value):
                        chosen = arm
                        break
                seq(chosen)
            else:
                raise brancherror('unsupported branch-callback statement')
    seq(rule['body'])
    if rule['target'] not in env:
        raise brancherror('branch callback has no target')
    return env[rule['target']]
