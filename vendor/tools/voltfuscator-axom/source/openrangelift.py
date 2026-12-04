from luaast import n, var, lit
from staticpasses import unparen
from sourcerecovery import expression2, marker, logicalslots
from largelift import registers, packedvalues, rangereader, openrange
from capturelift import closuretemplatelifter
from programdecode import programerror

def recognizeresultcopy(lifter, statement, env, start, end, step):
    if type(start) != int or start != 1 or type(step) != int or (step != 1) or (not isinstance(end, expression2)):
        return None
    body = statement['body']
    index = statement['name'].get('binding')
    if len(body) != 1 or body[0].tag != 'assign' or len(body[0]['targets']) != len(body[0]['values']) or (len(body[0]['targets']) != 1):
        return None
    target = unparen(body[0]['targets'][0])
    rhs = unparen(body[0]['values'][0])
    if target.tag != 'index' or rhs.tag != 'index':
        return None
    key = unparen(target['key'])
    ri = unparen(rhs['key'])
    if key.tag != 'index' or ri.tag != 'var' or ri.get('binding') != index:
        return None
    addition = unparen(key['key'])
    if addition.tag != 'binary' or addition['op'] != '+' or unparen(addition['right']).get('binding') != index:
        return None
    frame = lifter.require(target['base'], env)
    slots = lifter.require(key['base'], env)
    first = lifter.require(addition['left'], env)
    packed = lifter.require(rhs['base'], env)
    if not isinstance(frame, registers) or not isinstance(slots, logicalslots) or type(first) != int or (not 0 <= first <= 4096) or (not isinstance(packed, packedvalues)):
        return None
    count = n('index', base=packed.expression.node, key=lit(b'n'))
    return (first, packed) if end.node == count else None

class linearopenlifter(closuretemplatelifter):
    acceptsymbolicbranches = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.program['prototype']['children']:
            raise programerror('linear open ranges cannot contain local closures')
        self.opencopy = None
        self.initializedslots = set()
        self.topaliases = []
        self.producercount = 0
        self.registeruniverse2 = self.program.get('_open_register_universe')

    def countnode(self, packed):
        return n('index', base=packed.expression.node, key=lit(b'n'))

    def capture(self, value):
        top = False
        if self.opencopy and isinstance(value, expression2):
            first, packed = self.opencopy
            top = value.node == n('binary', op='+', left=lit(first), right=self.countnode(packed)) or (first == 0 and value.node == self.countnode(packed))
            top = top or value.node in self.topaliases
        result = super().capture(value)
        if top and isinstance(result, expression2) and (result.node not in self.topaliases):
            self.topaliases.append(result.node)
        return result

    def reg(self, key):
        raw = super().reg(key)
        if not self.opencopy or key <= self.opencopy[0]:
            return raw
        first, packed = self.opencopy
        offset = key - first
        cell = n('index', base=packed.expression.node, key=lit(offset))
        if key not in self.initializedslots:
            self.output.append(n('if', arms=[(n('binary', op='>', left=lit(offset), right=self.countnode(packed)), [n('assign', targets=[cell], values=[raw])])], other=[]))
            self.initializedslots.add(key)
        return cell

    def lowerdynamicloop(self, statement, env, start, end, step):
        match = recognizeresultcopy(self, statement, env, start, end, step)
        if match is None:
            return False
        first, packed = match
        if self.opencopy:
            universe = self.registersused if self.registeruniverse2 is None else self.registeruniverse2
            for key in sorted(universe):
                previous = self.reg(key)
                raw = super().reg(key)
                if previous != raw:
                    self.output.append(n('assign', targets=[raw], values=[previous]))
            self.initializedslots.clear()
            self.topaliases = []
        self.opencopy = (first, packed)
        self.producercount += 1
        return True

    def registerrange(self, start, last):
        if type(start) == int and isinstance(last, expression2):
            if not self.opencopy or last.node not in self.topaliases:
                raise programerror('open consumer does not use the proven producer top')
            first, packed = self.opencopy
            if not 1 <= start <= 4097:
                raise programerror('open consumer first register out of bounds')
            prefix = tuple((expression2(self.reg(i)) for i in range(start, first + 1)))
            alias = 'native_unpack'
            while alias in self.reserved:
                alias = '_' + alias
            self.helperbindings[alias] = 'table.unpack'
            spread = expression2(n('call', func=var(alias), args=[packed.expression.node, lit(max(1, start - first)), self.countnode(packed)]))
            return openrange(prefix, spread)
        return super().registerrange(start, last)

def linearorder(program):
    blocks = {b['pc']: b for b in program['decoded_blocks']}
    edges = {pc: set() for pc in blocks}
    for edge in program['recovered_edges']:
        edges[edge['from']].add(edge['to'])
    order = []
    seen = set()
    pc = 1
    while True:
        if pc not in blocks or pc in seen:
            raise programerror('open range function is not a linear acyclic graph')
        seen.add(pc)
        order.append(blocks[pc])
        targets = edges[pc]
        if not targets:
            break
        if len(targets) != 1:
            raise programerror('open range function has branching control flow')
        pc = next(iter(targets))
    if seen != set(blocks):
        raise programerror('open range function has non-linear or unreachable blocks')
    return (order, edges)

def loweropenlineartemplate(tree, decoder, program, constants, *, roles, sourcemodel, capturecontext2, registeruniverse=None):
    if registeruniverse is not None:
        program = dict(program)
        program['_open_register_universe'] = registeruniverse
    from largecfglift import preparetemplate, lowerhandlerpaths
    order, edges = linearorder(program)
    lifter, env, prefix = preparetemplate(tree, decoder, program, constants, roles, sourcemodel, capturecontext2, liftertype=linearopenlifter)
    body = []
    for block in order:
        pc = block['pc']
        op = block['instructions'][0]['opcode']
        lifter.currentblock = block
        lifter.constants = constants[pc]
        env[decoder.abi['cursor']] = pc + 4
        env[decoder.abi['origin']] = pc
        for key, value in zip(decoder.abi['read']['targets'], (op, *block['word_values'][1:4], marker('callback'), 0, False, 0)):
            env[key.get('binding')] = value
        part = lowerhandlerpaths(lifter, decoder.handlers[op]['body'], env, decoder.abi, edges[pc])
        if edges[pc]:
            if not part or part[-1].tag != 'jump' or part[-1]['pc'] not in edges[pc]:
                raise programerror('linear lowering lacks its authenticated successor')
            part = part[:-1]
        body += part
    if not lifter.opencopy:
        raise programerror('linear fallback did not prove an open result producer')
    if lifter.producercount > 1 and registeruniverse is None:
        return loweropenlineartemplate(tree, decoder, program, constants, roles=roles, sourcemodel=sourcemodel, capturecontext2=capturecontext2, registeruniverse=set(lifter.registersused))
    if registeruniverse is not None and (not lifter.registersused <= registeruniverse):
        raise programerror('open range register discovery did not reach a fixed point')
    return {'body': lifter.declarations() + prefix + body, 'argument_count': program['prototype']['function_metadata'][0], 'variadic': bool(program['prototype']['function_metadata'][2]), 'capture_indices': sorted(lifter.capturesused), 'capture_names': {i: lifter.capturename(i)['name'] for i in sorted(lifter.capturesused)}, 'argument_names': [lifter.arg(i)['name'] for i in range(1, program['prototype']['function_metadata'][0] + 1)], 'helper_bindings': dict(lifter.helperbindings), 'visited_pcs': [b['pc'] for b in order], 'capture_representation': lifter.capturerepresentation, 'open_range_strategy': 'linear_nil_preserving_producers', 'open_range_producer_count': lifter.producercount, 'standalone_program': False}
