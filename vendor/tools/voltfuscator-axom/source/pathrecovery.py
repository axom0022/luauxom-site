from luaast import walk, n
from staticpasses import unparen, model2, unknown2
from handlerir import opcodecatalog
from constantvalues import resolveconstants
from branchrules import discoverbranches
from programdecode import programerror
from sourcerecovery import straightlinelifter, registerslots, globals2, constants2, marker, readablesource
from staticpasses import tablevalue

def recoverconcretepath(tree, program):
    proto = program['prototype']
    fm = proto['function_metadata']
    if proto['children'] or fm[0] != 0:
        raise programerror('arguments/closures require further lifting')
    catalog = opcodecatalog(tree)
    choices = []
    for vm in catalog:
        if program['decoded_blocks'][0]['instructions'][0]['opcode'] not in {h['opcode'] for h in vm['handlers']}:
            continue
        for f in walk(tree):
            if f.tag == 'function' and len(f['params']) == 8 and any((x.tag == 'var' and x.get('binding') == vm['selector_binding'] for x in walk(f['body']))):
                choices.append((vm, f))
    if len(choices) != 1:
        raise programerror('interpreter calling convention unrecognized or ambiguous')
    vm, f = choices[0]
    handlers = {h['opcode']: h for h in vm['handlers']}
    env = registerslots(f, tree, includetables=True)
    constants = resolveconstants(tree, program)
    lifter = straightlinelifter(tree, program, {i: c for b in constants.values() for i, c in b.items()})
    lifter.branchrules = discoverbranches(tree)
    loaders = [s for s in walk(f['body']) if s.tag == 'assign' and len(s['targets']) == 13 and (len(s['values']) == 1)]
    reads = [s for s in f['body'] if s.tag == 'assign' and len(s['targets']) == 8 and (len(s['values']) == 1)]
    if len(loaders) != 1 or len(reads) != 1:
        raise programerror('VM initialization tuples not recognized')
    read = reads[0]
    call = unparen(read['values'][0])
    if call.tag != 'call' or len(call['args']) != 2 or unparen(call['args'][0]).tag != 'var':
        raise programerror('instruction cursor not recognized')
    cursor = unparen(call['args'][0]).get('binding')
    pcdeclarations = [s for s in f['body'] if s.tag == 'local' and len(s['names']) == 5 and (len(s['values']) == 1) and (unparen(s['values'][0]).tag == 'lit') and (unparen(s['values'][0])['value'] == 0)]
    if len(pcdeclarations) != 1:
        raise programerror('instruction origin not recognized')
    origin = pcdeclarations[0]['names'][0].get('binding')
    model = model2(tree, {})
    for s in f['body']:
        if s.tag == 'local':
            if not s['values']:
                for k in s['names']:
                    env.setdefault(k.get('binding'), None)
            if len(s['names']) == len(s['values']):
                vals = [model.evaluate(x, {}) for x in s['values']]
                if all((v is not unknown2 and (v is None or type(v) in (bool, int, float, bytes)) for v in vals)):
                    for k, v in zip(s['names'], vals):
                        env[k.get('binding')] = v
            if len(s['names']) == 1 and len(s['values']) == 1:
                e = unparen(s['values'][0])
                if e.tag == 'call' and len(e['args']) == 1:
                    a = unparen(e['args'][0])
                    if a.tag == 'binary' and a['op'] == '+' and (unparen(a['left']).tag == 'var') and (unparen(a['left']).get('binding') == f['params'][5].get('binding')) and (model.evaluate(a['right'], {}) == 16):
                        env[s['names'][0].get('binding')] = tablevalue({})
    for i, value in enumerate((constants2(), None, tablevalue({}), tablevalue({}), fm[0], fm[1], bool(fm[2]), globals2())):
        env[f['params'][i].get('binding')] = value
    env[loaders[0]['targets'][10].get('binding')] = marker('cleanup')
    env[loaders[0]['targets'][12].get('binding')] = None
    blocks = {b['pc']: b for b in program['decoded_blocks']}
    edges = {(e['from'], e['to']) for e in program['recovered_edges']}
    pc = 1
    visited = []
    for value2 in range(4096):
        if pc not in blocks:
            raise programerror('control flow reached an undecoded block ' + str(pc))
        b = blocks[pc]
        op = b['instructions'][0]['opcode']
        if op not in handlers:
            raise programerror('entry handler unresolved')
        lifter.currentblock = b
        lifter.constants = constants[pc]
        env[cursor] = pc + 4
        env[origin] = pc
        for k, value in zip(read['targets'], [op, *b['word_values'][1:4], marker('callback'), 0, False, 0]):
            env[k.get('binding')] = value
        try:
            lifter.block(handlers[op]['body'], env)
        except programerror as error:
            raise programerror(f'block {pc}, opcode {op}: {error}') from error
        visited.append(pc)
        if lifter.terminated:
            return (readablesource(lifter.output), visited)
        target = env.get(cursor)
        if type(target) != int or (pc, target) not in edges:
            raise programerror(f'block {pc}: cursor destination {target} is not a decoded keyed edge')
        pc = target
    raise programerror('concrete-control-flow traversal budget exceeded')
