from luaast import n, var, lit
from staticpasses import tablevalue, model2, unknown2, unparen, truth
from sourcerecovery import expression2, constants2, globals2, marker
from largelift import templatelifter, captures2, sourceroles
from semanticedges import dispatchrepeatbody
from programdecode import programerror
from structuredcfg import structurecfg, jumptargets

def forkenvironment(env, lifter):
    memo = {}

    def clone(v):
        if not isinstance(v, tablevalue):
            return v
        if id(v) in memo:
            return memo[id(v)]
        result = tablevalue({})
        memo[id(v)] = result
        result.values.update(((k, clone(x)) for k, x in v.values.items()))
        if id(v) in lifter.runtimetables:
            lifter.runtimetables[id(result)] = (result, lifter.runtimetables[id(v)][1])
        return result
    return {k: clone(v) for k, v in env.items()}

def lowerhandlerpaths(lifter, body, env, abi, metadatatargets):
    budget = [0]

    def compilesequence(body, state):
        saved = lifter.output
        lifter.output = []
        try:
            for i, s in enumerate(body):
                budget[0] += 1
                if budget[0] > 50000:
                    raise programerror('source handler path budget exceeded')
                if s.tag == 'do':
                    return lifter.output + compilesequence(s['body'] + body[i + 1:], state)
                if s.tag == 'repeat':
                    inner = dispatchrepeatbody(s, abi, lifter.currentblock['instructions'][0]['opcode'])
                    if inner is None:
                        raise programerror('unrecognized source repeat')
                    return lifter.output + compilesequence(inner + body[i + 1:], state)
                if s.tag == 'if':

                    def arms(remaining, other):
                        if not remaining:
                            return compilesequence(other + body[i + 1:], state)
                        cond, yes = remaining[0]
                        test = lifter.scalar(lifter.require(cond, state))
                        if not isinstance(test, expression2):
                            return compilesequence(yes + body[i + 1:], state) if truth(test) else arms(remaining[1:], other)
                        if not lifter.acceptsymbolicbranches:
                            raise programerror('linear range lowering cannot fork runtime handler state')
                        test = lifter.capture(test)
                        left = compilesequence(yes + body[i + 1:], forkenvironment(state, lifter))
                        tail = n('if', arms=remaining[1:], other=other)
                        right = compilesequence(([tail] if remaining[1:] else other) + body[i + 1:], forkenvironment(state, lifter))
                        return [n('if', arms=[(test.node, left)], other=right)]
                    result = arms(s['arms'], s['other'])
                    return lifter.output + result
                if s.tag == 'fornum':
                    start, end, step = [lifter.require(s[k], state) for k in ('start', 'end', 'step')]
                    if any((type(v) not in (int, float) or int(v) != v for v in (start, end, step))) or step == 0 or abs(end - start) > 4096:
                        if lifter.lowerdynamicloop(s, state, start, end, step):
                            continue
                        raise programerror('source helper loop is not bounded scalar control')
                    expanded = []
                    for value in range(int(start), int(end) + (1 if step > 0 else -1), int(step)):
                        expanded.append(n('assign', targets=[s['name']], values=[lit(value)]))
                        expanded += s['body']
                    return lifter.output + compilesequence(expanded + body[i + 1:], state)
                lifter.terminated = False
                lifter.block([s], state)
                if lifter.terminated:
                    return lifter.output
            cursor = state.get(abi['cursor'])
            if type(cursor) != int or cursor not in metadatatargets:
                raise programerror('lowered source cursor disagrees with authenticated graph')
            return lifter.output + [lifter.jumpnode(cursor, state)]
        finally:
            lifter.output = saved
    result = compilesequence(body, env)
    if jumptargets(result) != metadatatargets:
        raise programerror('lowered handler did not account for every authenticated successor')
    return result

def preparetemplate(tree, decoder, program, constants, roles=None, sourcemodel=None, capturecontext2=None, liftertype=None):
    proto = program['prototype']
    fm = proto['function_metadata']
    if (proto['children'] or fm[2]) and capturecontext2 is None:
        raise programerror('nested closures/varargs require further lifting')
    if program['unresolved_edges']:
        raise programerror('unresolved prototype edges')
    env = dict(sourceroles(decoder, tree) if roles is None else roles)
    copied = dict(program)
    copied['callback_manifest'] = decoder.manifest
    lifterclass = templatelifter
    children = tablevalue({})
    if capturecontext2 is not None:
        from capturelift import closuretemplatelifter, children2
        lifterclass = closuretemplatelifter
        children = children2()
        copied['_capture_context'] = capturecontext2
        env[capturecontext2.contracts['getter_binding']] = marker('capture_factory')
        env[capturecontext2.contracts['close_binding']] = marker('capture_close')
    if liftertype is not None:
        lifterclass = liftertype
    lifter = lifterclass(tree, copied, {i: c for bs in constants.values() for i, c in bs.items()}, sourcemodel=sourcemodel)
    lifter.abi = decoder.abi
    for p, v in zip(decoder.function['params'], (constants2(), None, children, captures2(), fm[0], fm[1], bool(fm[2]), globals2())):
        env[p.get('binding')] = v
    packed = [s['names'][0].get('binding') for s in decoder.function['body'] if s.tag == 'local' and len(s['names']) == len(s['values']) == 1 and (unparen(s['values'][0]).tag == 'var') and (unparen(s['values'][0]).get('binding') == decoder.function['params'][2].get('binding'))]
    if len(packed) != 1:
        raise programerror('native source invocation ABI unresolved')
    env[packed[0]] = None
    loaders = [s for s in decoder.function['body'] if s.tag == 'assign' and len(s['targets']) == 13 and (len(s['values']) == 1)]
    if len(loaders) != 1:
        raise programerror('source loader return tuple unresolved')
    env[loaders[0]['targets'][10].get('binding')] = marker('cleanup')
    env[loaders[0]['targets'][12].get('binding')] = None
    scalar = model2([], {})
    for s in decoder.function['body']:
        if s.tag != 'local':
            continue
        if not s['values']:
            for p in s['names']:
                env.setdefault(p.get('binding'), None)
        if len(s['names']) == len(s['values']):
            for p, v in zip(s['names'], s['values']):
                value = scalar.evaluate(v, {})
                if value is not unknown2 and (value is None or type(value) in (bool, int, float, bytes)):
                    env.setdefault(p.get('binding'), value)
    prefix = [n('assign', targets=[lifter.reg(i)], values=[lifter.arg(i)]) for i in range(1, fm[0] + 1)]
    if fm[2]:
        from vararglift import discovervarargcontract, bindnativevarargs
        from constantvalues import datamodel
        contract = discovervarargcontract(decoder, env, sourcemodel or datamodel(tree))
        prefix = bindnativevarargs(lifter, env, contract) + prefix
    return (lifter, env, prefix)

def lowercfgtemplate(tree, decoder, program, constants, *, roles=None, sourcemodel=None, capturecontext2=None, allowloopexitflags=False):
    lifter, env, prefix = preparetemplate(tree, decoder, program, constants, roles, sourcemodel, capturecontext2)
    edges = {}
    for e in program['recovered_edges']:
        edges.setdefault(e['from'], set()).add(e['to'])
    bodies = {}
    for b in program['decoded_blocks']:
        state = forkenvironment(env, lifter)
        pc = b['pc']
        op = b['instructions'][0]['opcode']
        lifter.currentblock = b
        lifter.constants = constants[pc]
        state[decoder.abi['cursor']] = pc + 4
        state[decoder.abi['origin']] = pc
        for key, value in zip(decoder.abi['read']['targets'], (op, *b['word_values'][1:4], marker('callback'), 0, False, 0)):
            state[key.get('binding')] = value
        try:
            bodies[pc] = lowerhandlerpaths(lifter, decoder.handlers[op]['body'], state, decoder.abi, edges.get(pc, set()))
        except programerror as error:
            raise programerror('pc ' + str(pc) + ' opcode ' + str(op) + ': ' + str(error)) from error
    structured = structurecfg(bodies, allowloopexitflags=allowloopexitflags)
    declarations = lifter.declarations()
    return {'body': declarations + prefix + structured, 'argument_count': program['prototype']['function_metadata'][0], 'variadic': bool(program['prototype']['function_metadata'][2]), 'capture_indices': sorted(lifter.capturesused), 'capture_names': {i: lifter.capturename(i)['name'] for i in sorted(lifter.capturesused)}, 'argument_names': [lifter.arg(i)['name'] for i in range(1, program['prototype']['function_metadata'][0] + 1)], 'helper_bindings': dict(lifter.helperbindings), 'visited_pcs': sorted(bodies), 'capture_representation': lifter.capturerepresentation, 'standalone_program': False}
