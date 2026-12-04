from luaast import n, var, lit, walk
from staticpasses import unparen, builtin2
from largelift import registers
from sourcerecovery import logicalslots
from capturelift import alphashape, expectedshape
from programdecode import programerror
varargsource = 'return function(constants,adapter,packed,captures,arity,stack,variadic,globals,...)\n local saved=packed\n local arguments=saved or {...}\n local count\n if saved then count=saved.n elseif variadic then count=select("#",...) else count=arity end\n for index=1,arity,1 do frame[slots[index]]=arguments[index] end\n local extras\n local extra_count=0\n if variadic then\n  extras={};extra_count=count-arity\n  if extra_count<0 then extra_count=0 end\n  if extra_count>0 then\n   local alias=arguments\n   for index=1,extra_count,1 do extras[index]=arguments[arity+index] end\n  end\n end\nend'

def discovervarargcontract(decoder, roles, model):
    frames = [b for b, v in roles.items() if isinstance(v, registers)]
    slots = [b for b, v in roles.items() if isinstance(v, logicalslots)]
    if len(frames) != 1 or len(slots) != 1:
        raise programerror('vararg frame/slot ABI ambiguous')
    body = decoder.function['body']
    matches = []
    packed = decoder.function['params'][2].get('binding')
    aliases = [s for s in body if s.tag == 'local' and len(s['names']) == len(s['values']) == 1 and (unparen(s['values'][0]).tag == 'var') and (unparen(s['values'][0]).get('binding') == packed)]
    if len(aliases) != 1:
        raise programerror('vararg packed-argument alias unresolved')
    signature = expectedshape(varargsource, ('frame', 'slots', 'select'))
    for index, stmt in enumerate(body):
        if stmt.tag != 'local' or not any((e.tag == 'vararg' for e in walk(stmt))):
            continue
        fragment = body[index:index + 7]
        if len(fragment) != 7:
            continue
        selects = {}
        for e in walk(fragment[2]):
            if e.tag != 'call' or unparen(e['func']).tag != 'var':
                continue
            try:
                value = model.evaluate(e['func'], {})
            except programerror:
                continue
            if value == builtin2('select'):
                selects[unparen(e['func']).get('binding')] = 'select'
        candidate = n('function', params=decoder.function['params'], variadic=True, body=aliases + fragment)
        try:
            valid = alphashape(candidate, {frames[0]: 'frame', slots[0]: 'slots', **selects}) == signature
        except programerror:
            valid = False
        if not valid:
            continue
        extras = fragment[4]['names'][0].get('binding')
        count = fragment[5]['names'][0].get('binding')
        written = set()
        for e in walk(body[:index] + body[index + 7:]):
            if e.tag == 'assign':
                written.update((t.get('binding') for t in e['targets'] if t.tag == 'var'))
        if extras in written or count in written:
            raise programerror('vararg storage reassigned outside initialization')
        matches.append({'extras': extras, 'count': count, 'initialization_index': index})
    if len(matches) != 1:
        raise programerror('exact vararg initialization ABI unresolved')
    return matches[0]

def bindnativevarargs(lifter, env, contract):
    from sourcerecovery import expression2
    from largelift import packedvalues
    alias = 'native_pack'
    while alias in lifter.reserved:
        alias = '_' + alias
    lifter.helperbindings[alias] = 'table.pack'
    packed = lifter.capture(expression2(n('call', func=var(alias), args=[n('vararg')])))
    prefix = lifter.output
    lifter.output = []
    env[contract['extras']] = packedvalues(packed)
    env[contract['count']] = expression2(n('index', base=packed.node, key=lit(b'n')))
    return prefix

def discovertopbinding(decoder, contract):
    body = decoder.function['body']
    index = contract['initialization_index'] + 7
    following = body[index:index + 2]
    if len(following) != 2:
        raise programerror('open register-top initialization missing')
    scratch, top = following
    if scratch.tag != 'local' or len(scratch['names']) != 1 or scratch['values']:
        raise programerror('open register-top prelude changed')
    if top.tag != 'local' or len(top['names']) != len(top['values']) or len(top['names']) != 1:
        raise programerror('open register-top declaration changed')
    value = unparen(top['values'][0])
    if value.tag != 'lit' or type(value['value']) != int or value['value'] != 0:
        raise programerror('open register-top does not start at zero')
    return top['names'][0].get('binding')
