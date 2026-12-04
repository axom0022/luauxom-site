from dataclasses import dataclass
from luaast import walk
from staticpasses import unparen, model2
from programdecode import m2, programerror
from constantvalues import constantticket, decodeconstant
from prototypedirectory import childticket

@dataclass(frozen=True)
class constantprofiles:
    root: tuple
    packedchild: tuple
    plainchild: tuple

def unmaskcontextseed(seed, context):
    if type(seed) != int or len(context) != 2 or any((type(v) != int for v in context)):
        raise programerror('constant seed context is unresolved')
    return (seed - context[0] * 257 - context[1] * 17) % m2

def contextseedwrappers(tree):
    scalar = model2([], {})
    found = []

    def binding(e):
        e = unparen(e)
        return e.get('binding') if e.tag == 'var' else None
    for f in walk(tree):
        if f.tag != 'function' or len(f['params']) != 12:
            continue

        def scan(body):
            for i, s in enumerate(body):
                if s.tag == 'assign' and len(s['values']) == 1 and (len(s['targets']) == 1) and (i >= 4):
                    e = unparen(s['values'][0])
                    if e.tag == 'binary' and e['op'] == '%' and (scalar.evaluate(e['right'], {}) == m2):
                        e = unparen(e['left'])
                        if e.tag == 'binary' and e['op'] == '-':
                            outer = unparen(e['right'])
                            inner = unparen(e['left'])
                            if inner.tag == 'binary' and inner['op'] == '-' and binding(inner['left']):
                                first = unparen(inner['right'])
                                if first.tag == outer.tag == 'binary' and first['op'] == outer['op'] == '*' and (scalar.evaluate(first['right'], {}) == 257) and (scalar.evaluate(outer['right'], {}) == 17):
                                    positions = {}
                                    for prev in body[max(0, i - 8):i]:
                                        if prev.tag != 'assign' or any((unparen(t).tag != 'var' for t in prev['targets'])) or any((x.tag == 'call' for x in walk(prev['values']))):
                                            positions.clear()
                                            continue
                                        reassigned = {binding(t) for t in prev['targets']}
                                        positions = {k: v for k, v in positions.items() if v is None or v[0] not in reassigned}
                                        updates = {}
                                        for target, val in zip(prev['targets'], prev['values']):
                                            val = unparen(val)
                                            targetbinding = binding(target)
                                            if not targetbinding:
                                                continue
                                            value = None
                                            if val.tag == 'index' and binding(val['base']) and (type(scalar.evaluate(val['key'], {})) == int):
                                                value = (binding(val['base']), scalar.evaluate(val['key'], {}))
                                            elif binding(val):
                                                value = positions.get(binding(val))
                                            updates[targetbinding] = value
                                        positions.update(updates)
                                    a = positions.get(binding(first['left']))
                                    b = positions.get(binding(outer['left']))
                                    if a and b and (a[0] == b[0]) and ((a[1], b[1]) == (1, 2)):
                                        found.append({'function': f, 'statement': s, 'seed_binding': binding(inner['left']), 'context_binding': a[0], 'coefficients': (257, 17), 'modulus': m2})
                if s.tag == 'if':
                    for c, arm in s['arms']:
                        scan(arm)
                    scan(s['other'])
                elif s.tag in ('do', 'while', 'fornum'):
                    scan(s['body'])
        scan(f['body'])
    return found

def resolvegraphconstants(graph, profiles):
    nodes = graph['nodes']
    results = {}
    childreferences = []
    for program in nodes:
        proto = program['prototype']
        variant = proto.get('adapter_variant')
        codec = profiles.root if program['node_id'] == graph['root'] else profiles.packedchild if variant is True else profiles.plainchild if variant is False else None
        if codec is None:
            raise programerror('child constant adapter profile is unresolved')
        seeds = {}
        perblock = {}
        for block in program['decoded_blocks']:
            values = {}
            op = block['instructions'][0]['opcode']
            for instruction in block['instructions']:
                for operand in instruction['operands']:
                    if operand['kind'] != 'encoded_constant_reference':
                        continue
                    di = operand['dictionary_index']
                    if di in values:
                        continue
                    matches = []
                    for index, nodeid in program['child_node_ids'].items():
                        child = nodes[nodeid]
                        try:
                            ci, cs = childticket(proto, block, di, child['ticket_codec'])
                        except programerror:
                            continue
                        if ci == index and cs == child['descriptor_seed']:
                            matches.append((index, nodeid))
                    if len(matches) > 1:
                        raise programerror('ambiguous authenticated child reference')
                    if matches:
                        childreferences.append({'node': program['node_id'], 'pc': block['pc'], 'dictionary_index': di, 'child_index': matches[0][0], 'child_node': matches[0][1]})
                        continue
                    index, seed = constantticket(proto, block, di, codec=codec)
                    if variant is True:
                        seed = unmaskcontextseed(seed, (block['pc'], op))
                    if index in seeds and seeds[index] != seed:
                        raise programerror('inconsistent repeated constant seed in node ' + str(program['node_id']))
                    seeds[index] = seed
                    value = decodeconstant(proto['constant_ciphertexts'][index], seed, proto['instruction_codec_parameters'][19])
                    values[di] = {'constant_index': index + 1, 'seed': seed, 'value': value}
            perblock[block['pc']] = values
        results[program['node_id']] = perblock
    return {'constants': results, 'child_references': childreferences, 'source_recovered': False, 'automatic_profile_selection': False}
