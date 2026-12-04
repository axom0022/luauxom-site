from luaast import walk, n
from staticpasses import unparen, model2, tablevalue
from programdecode import programerror
from sourcerecovery import straightlinelifter, globals2, marker, readablesource
from constantvalues import resolvedirectconstants

def capturedslot(e, capturebinding):
    e = unparen(e)
    if e.tag != 'index' or unparen(e['key']).tag != 'lit' or unparen(e['key'])['value'] != 1:
        return None
    inner = unparen(e['base'])
    if inner.tag != 'index' or unparen(inner['base']).tag != 'var' or unparen(inner['base']).get('binding') != capturebinding:
        return None
    key = unparen(inner['key'])
    return key['value'] if key.tag == 'lit' and type(key['value']) == int else None

def semanticcandidates(tree):
    model = model2([], {})
    for f in walk(tree):
        if f.tag != 'function' or len(f['params']) != 12:
            continue
        capture = f['params'][2].get('binding')
        for s in walk(f['body']):
            if s.tag != 'if' or len(s['arms']) != 1:
                continue
            cond, body = s['arms'][0]
            cond = unparen(cond)
            if cond.tag != 'binary' or cond['op'] != '==' or unparen(cond['left']).tag != 'var' or (model.evaluate(cond['right'], {}) != 1):
                continue
            frames = set()
            for a in walk(body):
                if a.tag != 'assign':
                    continue
                for target, value in zip(a['targets'], a['values']):
                    target = unparen(target)
                    if target.tag == 'index' and unparen(target['base']).tag == 'var' and (model.evaluate(target['key'], {}) == 11) and (model.evaluate(value, {}) is True):
                        frames.add(unparen(target['base']).get('binding'))
            if len(frames) != 1:
                continue
            frame = next(iter(frames))
            if not any((a.tag == 'assign' and any((unparen(t).tag == 'index' and unparen(unparen(t)['base']).tag == 'var' and (unparen(unparen(t)['base']).get('binding') == frame) and (model.evaluate(unparen(t)['key'], {}) == 10) for t in a['targets'])) for a in walk(body))):
                continue
            if not any((x.tag == 'lit' and x['value'] == b'Voltfuscator: C058' for x in walk(s['other']))):
                continue
            yield (f, s, body, frame, capture)

def recoverdelegate(tree, program):
    from loadercontracts import requireultracontract
    requireultracontract(tree, 'direct-frame')
    proto = program['prototype']
    if len(proto['blocks']) != 1 or len(program['decoded_blocks']) != 1 or proto['children'] or (proto['function_metadata'][0] != 0):
        raise programerror('delegated layout needs further CFG or closure lifting')
    block = program['decoded_blocks'][0]
    op = block['instructions'][0]['opcode']
    if proto['blocks'][0]['metadata'][1] != 0:
        raise programerror('delegate block is not terminal')
    if set(program['callback_manifest']) != {op} or program['callback_manifest'][op]['slots'] != {1: [-2]}:
        raise programerror('not a unique terminal frame-delegate manifest')
    matches = list(semanticcandidates(tree))
    if len(matches) != 1:
        raise programerror('terminal delegated semantic arm is ambiguous')
    function, selector, body, frame, capture = matches[0]
    cells = set()
    wordreaders = set()
    constants = set()
    identities = set()
    for e in walk(body):
        if e.tag == 'index' and model2([], {}).evaluate(e['key'], {}) == 1:
            c = unparen(e['base'])
            if c.tag == 'call':
                slot = capturedslot(c['func'], capture)
                if slot is not None:
                    cells.add(slot)
        if e.tag == 'call':
            slot = capturedslot(e['func'], capture)
            if slot is not None:
                if len(e['args']) == 2:
                    wordreaders.add(slot)
                    a = unparen(e['args'][0])
                    if a.tag != 'var':
                        raise programerror('delegate word-reader identity unresolved')
                    identities.add(a.get('binding'))
                elif len(e['args']) == 1:
                    constants.add(slot)
                else:
                    raise programerror('unsupported captured delegate helper')
    constants -= cells
    if len(cells) != 1 or len(wordreaders) != 1 or len(constants) != 1 or (len(identities) != 1):
        raise programerror('captured accessor ABI unresolved')
    tuples = []
    used = {v.get('binding') for v in walk(body) if v.tag == 'var'}
    model = model2([], {})
    for a in walk(function['body']):
        if a.tag != 'assign' or len(a['targets']) != len(a['values']) or len(a['targets']) != 1 or (a['targets'][0].tag != 'var') or (a['targets'][0].get('binding') not in used):
            continue
        value = unparen(a['values'][0])
        if value.tag != 'table' or len(value['fields']) != 3:
            continue
        biases = []
        valid = True
        for key, item in value['fields']:
            item = unparen(item)
            if item.tag != 'binary' or item['op'] != '-':
                valid = False
                break
            bias = unparen(item['right'])
            if bias.tag != 'index' or unparen(bias['base']).tag != 'var' or model.evaluate(bias['key'], {}) != 1:
                valid = False
                break
            biases.append(unparen(bias['base']).get('binding'))
        if valid and len(set(biases)) == 1:
            tuples.append((a['targets'][0].get('binding'), biases[0]))
    if len(set(tuples)) != 1:
        raise programerror('delegate operand tuple is ambiguous')
    operandbinding, biasbinding = tuples[0]
    values = resolvedirectconstants(tree, program)[1]
    lifter = straightlinelifter(tree, program, values)
    lifter.currentblock = block
    lifter.registercells = {}
    manifest = program['callback_manifest'][op]
    lifter.auxiliarybias = manifest['auxiliary_bias']
    capturevalues = {}
    for slots, kind in ((cells, 'register_cell'), (wordreaders, 'word_reader'), (constants, 'constant_function')):
        for slot in slots:
            capturevalues[slot] = tablevalue({1: marker(kind)})
    context = tablevalue({3: globals2(), 4: tablevalue({}), 5: False, 6: 5, 7: 0, 8: tablevalue({}), 9: 0, 10: None, 11: None})
    env = {capture: tablevalue(capturevalues), frame: context, operandbinding: tablevalue(dict(enumerate(block['word_values'][1:4], 1))), biasbinding: tablevalue({1: manifest['operand_bias'], 2: manifest['auxiliary_bias']})}
    for binding in identities:
        env[binding] = 0
    lifter.block(body, env)
    result = context.values.get(10)
    if context.values.get(6) != proto['instruction_word_count'] + 1 or proto['instruction_word_count'] != len(block['instructions']) * 4:
        raise programerror('delegated handler did not cover the serialized instruction span')
    if context.values.get(11) is not True or not isinstance(result, tablevalue) or result.values.get(b'n') != 0:
        raise programerror('delegate did not produce a complete zero-result return')
    lifter.output.append(n('return', values=[]))
    return readablesource(lifter.output)

def recoverboxeddelegate(tree, program):
    import copy
    from sourcerecovery import unboxedcache
    from loadercontracts import requireultracontract
    requireultracontract(tree, 'boxed-frame')
    proto = program['prototype']
    blocks = program['decoded_blocks']
    if len(proto['blocks']) != 1:
        raise programerror('boxed delegate is not single-block')
    if len(blocks) != 1 or proto['children'] or proto['function_metadata'][0] != 0 or (proto['blocks'][0]['metadata'][1] != 0):
        raise programerror('boxed delegate needs CFG/closure lifting')
    block = blocks[0]
    op = block['instructions'][0]['opcode']
    manifest = program['callback_manifest'].get(op)
    if set(program['callback_manifest']) != {op} or not manifest or manifest['slots'] != {1: [-2]}:
        raise programerror('boxed delegate manifest mismatch')
    model = model2([], {})
    candidates = []
    for function in walk(tree):
        if function.tag != 'function' or len(function['params']) != 12:
            continue
        capture = function['params'][2].get('binding')
        state = function['params'][0].get('binding')

        def scan(body):
            hasflag = any((s.tag == 'assign' and any((unparen(k).tag == 'index' and model.evaluate(unparen(k)['key'], {}) == 11 and (model.evaluate(v, {}) is True) for k, v in zip(s['targets'], s['values']))) for s in body))
            if hasflag and len(body) > 20 and (body[0].tag == 'if'):
                for i, s in enumerate(body[:12]):
                    if s.tag != 'assign' or len(s['targets']) != len(s['values']) or len(s['targets']) != 1:
                        continue
                    if capturedslot(s['values'][0], capture) == 1:
                        candidates.append((function, body, capture, state))
                        break
            for s in body:
                if s.tag == 'if':
                    for c, b in s['arms']:
                        scan(b)
                    scan(s['other'])
                elif s.tag in ('do', 'while'):
                    scan(s['body'])
        scan(function['body'])
    if len(candidates) != 1:
        raise programerror('boxed terminal delegate leaf is ambiguous')
    function, original, capture, state = candidates[0]
    body = copy.deepcopy(original)
    guard = body.pop(0)
    if not any((x.tag == 'lit' and x['value'] is True for x in walk(guard))):
        raise programerror('boxed leaf admission not authenticated')
    pendingname = None
    for i, s in enumerate(body[:5]):
        if s.tag == 'assign' and len(s['targets']) == len(s['values']) == 1 and (capturedslot(s['values'][0], capture) == 1):
            temporary = s['targets'][0].get('binding')
            for q in body[i + 1:i + 4]:
                if q.tag == 'assign' and len(q['targets']) == len(q['values']) == 1 and (unparen(q['values'][0]).tag == 'var') and (unparen(q['values'][0]).get('binding') == temporary):
                    pendingname = q['targets'][0].get('binding')
    if pendingname is None:
        raise programerror('pending frame pointer not recognized')
    fields = {}
    for s in body[:20]:
        if s.tag != 'assign' or len(s['targets']) != len(s['values']) or len(s['targets']) != 1:
            continue
        value = unparen(s['values'][0])
        if value.tag == 'index' and unparen(value['base']).tag == 'var' and (unparen(value['base']).get('binding') == pendingname):
            index = model.evaluate(value['key'], {})
            if type(index) == int:
                fields[index] = s['targets'][0].get('binding')
    if set(fields) != {1, 2, 3, 4, 5, 6}:
        raise programerror('boxed pending-frame fields unresolved')
    if not any((x.tag == 'binary' and x['op'] == '~=' and (unparen(x['left']).tag == 'index') and (unparen(unparen(x['left'])['base']).tag == 'var') and (unparen(unparen(x['left'])['base']).get('binding') == pendingname) and (model.evaluate(unparen(x['left'])['key'], {}) == 7) and (model.evaluate(x['right'], {}) == 1) for x in walk(body[:12]))):
        raise programerror('boxed semantic selector not recognized')
    context = tablevalue({3: globals2(), 4: tablevalue({}), 5: False, 6: 5, 7: 0, 8: tablevalue({}), 9: 0, 10: None, 11: None})
    operands = tablevalue(dict(enumerate(block['word_values'][1:4], 1)))
    biases = tablevalue({1: manifest['operand_bias'], 2: manifest['auxiliary_bias']})
    pending = tablevalue({1: op, 2: context, 3: operands, 4: 0, 5: None, 6: biases, 7: 1})
    registertable = tablevalue({i: tablevalue({1: None}) for i in range(1, proto['function_metadata'][1] + 33)})
    captures = tablevalue({1: tablevalue({1: pending}), 2: tablevalue({1: True}), 3: tablevalue({1: marker('admission_error')}), 4: tablevalue({1: marker('constant_function')}), 5: tablevalue({1: registertable}), 6: tablevalue({1: unboxedcache()}), 7: tablevalue({1: unboxedcache()}), 8: tablevalue({1: None}), 9: tablevalue({1: tablevalue({})}), 10: tablevalue({1: marker('word_reader')}), 11: tablevalue({1: marker('symbolic_invoke')}), 12: tablevalue({1: False})})
    for i, s in enumerate(body):
        if s.tag != 'assign':
            continue
        for j, k in enumerate(s['targets']):
            if k.tag == 'var' and k.get('binding') == state:
                v = unparen(s['values'][j])
                if v.tag == 'index' and (not any((x.tag == 'var' and x.get('binding') == state for x in walk(body[i + 1:])))):
                    s['values'][j] = __import__('luaast').lit(None)
    lifter = straightlinelifter(tree, program, resolvedirectconstants(tree, program)[1])
    lifter.currentblock = block
    lifter.auxiliarybias = manifest['auxiliary_bias']
    lifter.registercells = {}
    env = {capture: captures}
    lifter.block(body, env)
    result = context.values.get(10)
    if context.values.get(6) != proto['instruction_word_count'] + 1 or proto['instruction_word_count'] != len(block['instructions']) * 4:
        raise programerror('boxed handler did not cover the serialized instruction span')
    if context.values.get(11) is not True or not isinstance(result, tablevalue) or result.values.get(b'n') != 0 or (captures.values[12].values[1] is not True):
        raise programerror('boxed delegate did not terminate')
    lifter.output.append(n('return', values=[]))
    return readablesource(lifter.output)
