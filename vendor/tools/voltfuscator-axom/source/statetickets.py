from collections import deque
from luaast import walk
from staticpasses import model2, unknown2, unparen
from constantvalues import datamodel
from encryptedpool2 import discoverpools, poolerror
from programdecode import programerror

def discoverstatecodecs(tree):
    codecs = []
    for f in walk(tree):
        if f.tag != 'function' or len(f['params']) != 12:
            continue
        state = f['params'][0].get('binding')
        loops = [s for s in f['body'] if s.tag == 'while' and unparen(s['cond']).tag == 'var' and (unparen(s['cond']).get('binding') == state)]
        if len(loops) != 1:
            continue
        loop = loops[0]
        if not loop['body'] or loop['body'][0].tag != 'do':
            continue
        pre = loop['body'][0]['body']
        if len(pre) != 3 or pre[0].tag != 'local' or len(pre[0]['names']) != 2 or (pre[2].tag != 'if'):
            continue
        unpack = pre[2]['other']
        end = None
        aad = None
        for i, s in enumerate(unpack):
            if s.tag == 'assign' and len(s['targets']) == len(s['values']) == 2 and (s['targets'][0].tag == 'var') and (s['targets'][0].get('binding') == state):
                end = i + 1
                aad = s['targets'][1].get('binding')
                break
        if end is None:
            continue
        codecs.append({'function': f, 'state': state, 'aad': aad, 'inputs': [n.get('binding') for n in pre[0]['names']], 'unpack': unpack[:end], 'dispatch': loop['body'][1:]})
    return codecs

def findleaf(codec, opcode):
    model = model2([], {})
    env = {codec['state']: opcode}
    body = codec['dispatch']
    for value2 in range(64):
        if len(body) == 1 and body[0].tag == 'do':
            body = body[0]['body']
            continue
        if not body:
            raise programerror('empty packed-state leaf')
        s = body[0]
        if len(body) > 1 and s.tag == 'if' and any((x.tag == 'call' and len(x['args']) == 3 and (unparen(x['args'][2]).tag == 'var') and (unparen(x['args'][2]).get('binding') == codec['aad']) for x in walk(s))):
            return body
        if len(body) != 1 or s.tag != 'if':
            raise programerror('unrecognized packed-state dispatch shape')
        chosen = s['other']
        for condition, arm in s['arms']:
            value = model.evaluate(condition, env)
            if value is unknown2:
                raise programerror('packed-state selector unresolved')
            if value is not None and value is not False:
                chosen = arm
                break
        body = chosen
    raise programerror('packed-state tree depth limit')

def decodestatetickets(tree):
    pools, errors = discoverpools(tree)
    bybinding = {p.binding: p for p in pools}
    if errors:
        raise programerror('pool discovery errors prevent state-ticket specialization')
    codecs = discoverstatecodecs(tree)
    model = datamodel(tree)
    scalar = model2([], {})
    replaced = 0
    contexts = 0
    failure = []
    starts = set()
    for call in walk(tree):
        if call.tag == 'call' and call['args']:
            v = scalar.evaluate(call['args'][0], {})
            if type(v) == int and 2 ** 32 < v < 2 ** 52:
                starts.add(v)
    for codec in codecs:
        queue = deque(((v, 0) for v in starts))
        seen = set()
        certified = {}
        while queue:
            packed, previous = queue.popleft()
            if (packed, previous) in seen:
                continue
            seen.add((packed, previous))
            if len(seen) > 20000:
                raise programerror('packed-state context budget exceeded')
            env = dict(zip(codec['inputs'], (packed, previous)))
            try:
                model.budget = 0
                model.block(codec['unpack'], env)
                opcode = env[codec['state']]
                aad = env[codec['aad']]
                if not all((isinstance(v, (int, float)) and int(v) == v for v in (opcode, aad))):
                    continue
                opcode, aad = (int(opcode), int(aad))
                leaf = findleaf(codec, opcode)
                guard = leaf[0]
                admitted = False
                for call in walk(guard):
                    if call.tag != 'call' or len(call['args']) != 3:
                        continue
                    fun = unparen(call['func'])
                    if fun.tag != 'var' or fun.get('binding') not in bybinding:
                        continue
                    pool = bybinding[fun.get('binding')]
                    args = [scalar.evaluate(a, {codec['aad']: aad}) for a in call['args']]
                    if all((type(v) == int for v in args)) and args[0] + pool.bias == 0:
                        try:
                            admitted = pool.decode(*args) is True
                        except poolerror:
                            pass
                if not admitted:
                    continue
            except (programerror, KeyError, TypeError, ValueError):
                continue
            if opcode in certified:
                if certified[opcode] != aad:
                    raise programerror('same state opcode has inconsistent authenticated AAD')
                continue
            certified[opcode] = aad
            contexts += 1
            for call in list(walk(leaf)):
                if call.tag != 'call' or len(call['args']) != 3:
                    continue
                fun = unparen(call['func'])
                if fun.tag != 'var' or fun.get('binding') not in bybinding:
                    continue
                args = [scalar.evaluate(a, {codec['aad']: aad}) for a in call['args']]
                if not all((type(v) == int for v in args)):
                    continue
                try:
                    value = bybinding[fun.get('binding')].decode(*args)
                except poolerror as e:
                    failure.append({'opcode': opcode, 'aad': aad, 'reason': str(e)})
                    continue
                call.tag = 'lit'
                call.d = {'value': value}
                replaced += 1
            for stmt in walk(leaf):
                if stmt.tag != 'assign':
                    continue
                for target, value in zip(stmt['targets'], stmt['values']):
                    if target.tag != 'var' or target.get('binding') != codec['state']:
                        continue
                    for x in walk(value):
                        if x.tag == 'lit' and type(x['value']) == int and (2 ** 32 < x['value'] < 2 ** 52):
                            queue.append((x['value'], aad))
    return {'codecs': len(codecs), 'contexts_authenticated': contexts, 'calls_decoded': replaced, 'failed_calls': failure}
