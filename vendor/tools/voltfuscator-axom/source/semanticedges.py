from luaast import walk
from staticpasses import model2, tablevalue, unknown2, unparen, truth
from programdecode import programerror, provencursortargets

def nodes(value):
    from luaast import node2
    if isinstance(value, node2):
        yield value
        if value.tag == 'function':
            return
        for v in value.d.values():
            yield from nodes(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from nodes(v)

class callback:
    pass

class cursormodel(model2):

    def __init__(self, block, manifest):
        super().__init__([], {})
        self.block = block
        self.manifest = manifest

    def evaluate(self, e, env):
        e = unparen(e)
        if e.tag == 'call':
            f = self.evaluate(e['func'], env)
            if isinstance(f, callback):
                args = [self.evaluate(a, env) for a in e['args']]
                if len(args) not in (2, 3) or type(args[1]) != int:
                    return unknown2
                m = self.manifest
                indices = m['slots'].get(args[1])
                words = self.block['word_values']
                limit = len(self.block['instructions']) * 4
                if indices is None:
                    return unknown2
                if indices == [-1]:
                    if len(args) != 3 or type(args[2]) != int or (not 0 <= args[2] <= limit) or (args[2] % 4 == 1):
                        return unknown2
                    return tablevalue({1: True if args[2] == 0 else words[args[2] - 1] + m['auxiliary_bias']})
                if not indices:
                    values = [True] + [w + m['operand_bias'] for w in words[1:4]]
                elif all((0 < i <= limit and i % 4 != 1 for i in indices)):
                    values = [words[i - 1] + m['auxiliary_bias'] for i in indices]
                else:
                    return unknown2
                return tablevalue(dict(enumerate(values, 1)))
            return unknown2
        return super().evaluate(e, env)

def cursorabi(function, selectorbinding):
    reads = [s for s in function['body'] if s.tag == 'assign' and len(s['targets']) == 8 and (len(s['values']) == 1)]
    decls = [s for s in function['body'] if s.tag == 'local' and len(s['names']) == 5 and (len(s['values']) == 1) and (unparen(s['values'][0]).tag == 'lit') and (unparen(s['values'][0])['value'] == 0)]
    if len(reads) != 1 or len(decls) != 1:
        raise programerror('cursor ABI tuples unresolved')
    read = reads[0]
    call = unparen(read['values'][0])
    if call.tag != 'call' or len(call['args']) != 2 or unparen(call['args'][0]).tag != 'var' or (read['targets'][0].get('binding') != selectorbinding):
        raise programerror('cursor reader/selector unresolved')
    cursor = unparen(call['args'][0]).get('binding')
    for inner in walk(function['body']):
        if inner.tag == 'function' and any((x.tag == 'assign' and any((unparen(t).tag == 'var' and unparen(t).get('binding') == cursor for t in x['targets'])) for x in walk(inner['body']))):
            raise programerror('captured cursor writes require interprocedural analysis')
    callee = unparen(call['func'])
    if callee.tag != 'var':
        raise programerror('cursor fetch function is not a bound variable')
    return {'read': read, 'cursor': cursor, 'origin': decls[0]['names'][0].get('binding'), 'selector': selectorbinding, 'fetch_binding': callee.get('binding')}

def handlertargets(block, manifest, handler, abi):
    model = cursormodel(block, manifest)
    cursor = abi['cursor']
    origin = abi['origin']
    env = {cursor: block['pc'] + 4, origin: block['pc']}
    values = [block['instructions'][0]['opcode'], *block['word_values'][1:4], callback(), 0, False, 0]
    for target, value in zip(abi['read']['targets'], values):
        env[target.get('binding')] = value
    budget = [0]

    def seq(body, states):
        for s in body:
            budget[0] += len(states)
            if budget[0] > 20000 or len(states) > 256:
                raise programerror('semantic edge analysis budget exceeded')
            out = []
            for state in states:
                if state.get('__returned__'):
                    out.append(state)
                    continue
                tag = s.tag
                if tag in ('local', 'assign'):
                    targets = s.get('names', s.get('targets', []))
                    if s['values'] and len(targets) != len(s['values']):
                        vals = [unknown2 for value2 in targets]
                    else:
                        vals = [model.evaluate(v, state) for v in s['values']]
                    updated = dict(state)
                    for i, target in enumerate(targets):
                        target = unparen(target)
                        if target.tag == 'var':
                            updated[target.get('binding')] = vals[i] if i < len(vals) else None
                        elif target.tag == 'index':
                            base = model.evaluate(target['base'], state)
                            if isinstance(base, tablevalue):
                                raise programerror('mutable tuple affects cursor analysis')
                        else:
                            raise programerror('unknown cursor-analysis assignment')
                    out.append(updated)
                elif tag == 'if':
                    pending = [state]
                    for cond, arm in s['arms']:
                        rest = []
                        for item in pending:
                            result = model.evaluate(cond, item)
                            if result is unknown2:
                                out.extend(seq(arm, [dict(item)]))
                                rest.append(item)
                            elif truth(result):
                                out.extend(seq(arm, [item]))
                            else:
                                rest.append(item)
                        pending = rest
                    out.extend(seq(s['other'], pending))
                elif tag == 'do':
                    out.extend(seq(s['body'], [state]))
                elif tag == 'repeat' and dispatchrepeatbody(s, abi, block['instructions'][0]['opcode']) is not None:
                    out.extend(seq(dispatchrepeatbody(s, abi, block['instructions'][0]['opcode']), [state]))
                elif tag in ('fornum', 'forin', 'while', 'repeat'):
                    if any((x.tag == 'assign' and any((unparen(t).tag == 'var' and unparen(t).get('binding') == cursor for t in x['targets'])) for x in nodes(s['body']))):
                        raise programerror('cursor-writing loop requires additional analysis')
                    updated = dict(state)
                    for x in nodes(s['body']):
                        if x.tag in ('assign', 'local'):
                            for target in x.get('targets', x.get('names', [])):
                                if target.tag == 'var':
                                    updated[target.get('binding')] = unknown2
                    out.append(updated)
                elif tag in ('callstat', 'localfunc'):
                    out.append(state)
                elif tag == 'return':
                    updated = dict(state)
                    updated['__returned__'] = True
                    out.append(updated)
                else:
                    raise programerror('unsupported semantic-edge statement ' + tag)
            states = out
        return states
    states = seq(handler['body'], [env])
    targets = set()
    for state in states:
        if state.get('__returned__'):
            continue
        target = state.get(cursor)
        if type(target) != int:
            raise programerror('semantic successor remains unresolved')
        targets.add(target)
    if not targets:
        raise programerror('handler has no cursor successor')
    return provencursortargets(targets)

def dispatchrepeatbody(stmt, abi, opcode):
    if stmt.tag != 'repeat' or unparen(stmt['cond']).tag != 'lit' or unparen(stmt['cond'])['value'] is not False:
        return None
    if 'selector' not in abi or 'fetch_binding' not in abi:
        return None
    cursor = abi['cursor']
    origin = abi['origin']
    selector = abi['selector']
    model = model2([], {})

    def bound(e, b):
        e = unparen(e)
        return e.tag == 'var' and e.get('binding') == b
    matches = []
    for i, s in enumerate(stmt['body']):
        if s.tag != 'if' or len(s['arms']) != 1 or s['other']:
            continue
        c, b = s['arms'][0]
        c = unparen(c)
        if c.tag == 'binary' and c['op'] == '~=' and bound(c['left'], cursor) and bound(c['right'], origin) and (len(b) == 1) and (b[0].tag == 'break'):
            matches.append(i)
    if len(matches) != 1:
        return None
    i = matches[0]
    suffix = stmt['body'][i + 1:]
    if len(suffix) != 7:
        return None
    pre, fetch, mark, normalize, post, advance, assertion = suffix
    if fetch.tag != 'assign' or len(fetch['values']) != 1 or [v.get('binding') for v in fetch['targets']] != [v.get('binding') for v in abi['read']['targets']]:
        return None
    call = unparen(fetch['values'][0])
    if call.tag != 'call' or not bound(call['func'], abi['fetch_binding']) or len(call['args']) != 2 or (not bound(call['args'][0], cursor)) or (model.evaluate(call['args'][1], {}) is not True):
        return None
    if mark.tag != 'assign' or len(mark['targets']) != len(mark['values']) or len(mark['targets']) != 1 or (not bound(mark['targets'][0], origin)) or (not bound(mark['values'][0], cursor)):
        return None
    if advance.tag != 'assign' or len(advance['targets']) != len(advance['values']) or len(advance['targets']) != 1 or (not bound(advance['targets'][0], cursor)):
        return None
    value = unparen(advance['values'][0])
    if value.tag != 'binary' or value['op'] != '+' or (not bound(value['left'], cursor)) or (model.evaluate(value['right'], {}) != 4):
        return None
    if pre.tag != post.tag or pre.tag != 'assign' or len(pre['targets']) != len(post['targets']) or (len(pre['targets']) != 1) or (pre['targets'][0].tag != 'var') or (post['targets'][0].tag != 'var') or (pre['targets'][0].get('binding') != post['targets'][0].get('binding')) or (model.evaluate(pre['values'][0], {}) is not True) or (model.evaluate(post['values'][0], {}) is not False):
        return None
    read = abi['read']['targets']
    flag = read[6].get('binding')
    bias = read[7].get('binding')
    if normalize.tag != 'if' or len(normalize['arms']) != 1 or normalize['other'] or (not bound(normalize['arms'][0][0], flag)):
        return None
    arm = normalize['arms'][0][1]
    if len(arm) != 1 or arm[0].tag != 'assign' or [x.get('binding') for x in arm[0]['targets']] != [x.get('binding') for x in read[1:4]] or (len(arm[0]['values']) != 3):
        return None
    for target, val in zip(read[1:4], arm[0]['values']):
        val = unparen(val)
        if val.tag != 'binary' or val['op'] != '-' or (not bound(val['left'], target.get('binding'))) or (not bound(val['right'], bias)):
            return None
    if assertion.tag != 'if' or len(assertion['arms']) != 1 or assertion['other']:
        return None
    c, arm = assertion['arms'][0]
    c = unparen(c)
    if c.tag != 'binary' or c['op'] != '~=' or (not bound(c['left'], selector)) or (model.evaluate(c['right'], {}) != opcode):
        return None
    if len(arm) != 1 or arm[0].tag != 'callstat' or (not any((x.tag == 'lit' and x['value'] == b'Voltfuscator: C032' for x in nodes(arm)))):
        return None
    return stmt['body'][:i]
