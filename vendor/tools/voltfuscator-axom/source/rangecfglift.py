from dataclasses import dataclass
from collections import deque
from luaast import n, var, lit, walk
from staticpasses import unparen, builtin2
from sourcerecovery import expression2, marker
from largelift import registers, packedvalues, rangereader, logicalrangereader, logicalframeview, openrange
from capturelift import closuretemplatelifter
from openrangelift import recognizeresultcopy
from programdecode import programerror

@dataclass(frozen=True)
class resultstate:
    first: int
    packed: packedvalues

    @property
    def key(self):
        return (self.packed.expression.node['name'], self.first)

class rangestatelifter(closuretemplatelifter):
    state2 = ('open_result_state',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.registeruniverse2 = self.program.get('_range_register_universe')
        self.packvariables = {}
        self.jumpstates = {}
        self.topbinding = None
        self.sourcecallids = {}
        self.copysites = set()
        self.expressionorigins = {}

    def capture(self, value):
        result = super().capture(value)
        if isinstance(value, expression2) and isinstance(result, expression2) and (result.node.tag == 'var') and (result.node != value.node):
            self.expressionorigins[result.node['name']] = value.node
        return result

    def expanded(self, node, depth=0):
        if depth > 64:
            raise programerror('range expression alias depth exceeded')
        if node.tag == 'var':
            origin = self.expressionorigins.get(node['name'])
            return self.expanded(origin, depth + 1) if origin is not None and origin.tag in ('binary', 'unary', 'index') else node
        if node.tag == 'binary':
            return n('binary', op=node['op'], left=self.expanded(node['left'], depth + 1), right=self.expanded(node['right'], depth + 1))
        if node.tag == 'unary':
            return n('unary', op=node['op'], arg=self.expanded(node['arg'], depth + 1))
        if node.tag == 'index':
            return n('index', base=self.expanded(node['base'], depth + 1), key=self.expanded(node['key'], depth + 1))
        return node

    def count(self, snapshot):
        return n('index', base=snapshot.packed.expression.node, key=lit(b'n'))

    def top(self, snapshot):
        return n('binary', op='+', left=lit(snapshot.first), right=self.count(snapshot))

    def validatetop(self, env, snapshot):
        value = env.get(self.topbinding)
        if snapshot is None:
            if type(value) != int or value != 0:
                raise programerror('range state has no producer for its top')
        elif not isinstance(value, expression2) or value.node != self.top(snapshot):
            raise programerror('range producer and source top disagree')

    def setvar(self, target, value, env):
        if target.get('binding') == self.topbinding:
            snapshot = env.get(self.state2)
            if snapshot is None or not isinstance(value, expression2) or value.node != self.top(snapshot):
                raise programerror('unproven open-register top write')
            env[self.topbinding] = value
            return
        return super().setvar(target, value, env)

    def jumpnode(self, cursor, state):
        snapshot = state.get(self.state2)
        self.validatetop(state, snapshot)
        result = n('jump', pc=cursor)
        self.jumpstates[id(result)] = snapshot
        return result

    def lowerdynamicloop(self, statement, env, start, end, step):
        match = recognizeresultcopy(self, statement, env, start, end, step)
        if match is None:
            return self.lowerarraycopy(statement, env, start, end, step)
        first, packed = match
        if packed.expression.node.tag != 'var':
            raise programerror('open result pack has no stable lexical anchor')
        snapshot = resultstate(first, packed)
        self.copysites.add((self.currentblock['pc'], id(statement)))
        universe = self.registersused | self.cellregisters if self.registeruniverse2 is None else self.registeruniverse2
        for key in sorted(universe):
            if key <= first:
                continue
            offset = key - first
            self.output.append(n('if', arms=[(n('binary', op='<=', left=lit(offset), right=self.count(snapshot)), [n('assign', targets=[self.reg(key)], values=[n('index', base=packed.expression.node, key=lit(offset))])])], other=[]))
        env[self.state2] = snapshot
        return True

    def lowerarraycopy(self, statement, env, start, end, step):
        if type(start) != int or start != 1 or type(step) != int or (step != 1) or (not isinstance(end, expression2)):
            return False
        snapshot = env.get(self.state2)
        if snapshot is None:
            return False
        body = statement['body']
        binding = statement['name'].get('binding')
        if len(body) != 1 or body[0].tag != 'assign' or len(body[0]['targets']) != len(body[0]['values']) or (len(body[0]['targets']) != 1):
            return False
        target = unparen(body[0]['targets'][0])
        source = unparen(body[0]['values'][0])
        if target.tag != 'index' or source.tag != 'index':
            return False
        destination = unparen(target['key'])
        slots = unparen(source['key'])
        if destination.tag != 'binary' or destination['op'] != '+' or unparen(destination['right']).get('binding') != binding or (slots.tag != 'index'):
            return False
        logical = unparen(slots['key'])
        if logical.tag != 'binary' or logical['op'] != '+' or unparen(logical['right']).get('binding') != binding:
            return False
        from sourcerecovery import logicalslots
        if not isinstance(self.require(source['base'], env), registers) or not isinstance(self.require(slots['base'], env), logicalslots):
            return False
        first = self.require(logical['left'], env)
        offset = self.require(destination['left'], env)
        if type(first) != int or not 0 <= first <= 4096 or type(offset) != int:
            return False
        expected = n('binary', op='-', left=self.top(snapshot), right=lit(first))
        if self.expanded(end.node) != self.expanded(expected):
            return False
        table = self.require(target['base'], env)
        if not isinstance(table, expression2):
            return False
        for key in range(first + 1, snapshot.first + 1):
            self.output.append(n('assign', targets=[n('index', base=table.node, key=lit(offset + key - first))], values=[self.reg(key)]))
        name = self.valueprefix + 'copy_' + str(self.currentblock['pc'])
        while name in self.reserved:
            name = '_' + name
        index = var(name)
        value = var(name + '_value')
        while value['name'] in self.reserved:
            value = var('_' + value['name'])
        inner = [n('local', names=[value], values=[n('index', base=snapshot.packed.expression.node, key=index)])]
        for key in sorted(self.cellregisters):
            if key > snapshot.first:
                inner.append(n('if', arms=[(n('binary', op='==', left=index, right=lit(key - snapshot.first)), [n('assign', targets=[value], values=[self.reg(key)])])], other=[]))
        inner.append(n('assign', targets=[n('index', base=table.node, key=n('binary', op='+', left=lit(offset + snapshot.first - first), right=index))], values=[value]))
        self.output.append(n('fornum', name=index, start=lit(max(1, first - snapshot.first + 1)), end=self.count(snapshot), step=lit(1), body=inner))
        return True

    def writeaddress(self, target, value, env):
        if isinstance(target, tuple) and isinstance(target[0], registers) and (type(target[1]) == int) and (target[1] == -1):
            return super().writeaddress(target, value, env)
        if isinstance(target, tuple) and isinstance(target[0], registers):
            key = target[1]
            raw = self.reg(key)
            saved = self.capture(expression2(self.ast(value)))
            self.output.append(n('assign', targets=[raw], values=[saved.node]))
            snapshot = env.get(self.state2)
            if snapshot and key > snapshot.first:
                self.output.append(n('assign', targets=[n('index', base=snapshot.packed.expression.node, key=lit(key - snapshot.first))], values=[saved.node]))
            return
        return super().writeaddress(target, value, env)

    def nativepack(self, expression, env):
        args = [self.require(a, env) for a in expression['args']]
        if len(args) != 1 or not isinstance(args[0], expression2) or args[0].node.tag not in ('call', 'method'):
            raise programerror('open native result pack ABI changed')
        site = (self.currentblock['pc'], self.sourcecallids[id(expression)])
        visited = env.get(('range_pack_sites',), frozenset())
        if site in visited:
            raise programerror('repeated pack site requires source-local lifetime analysis')
        env['range_pack_sites',] = visited | {site}
        if site not in self.packvariables:
            name = self.valueprefix + 'result_' + str(site[0]) + '_' + str(site[1])
            while name in self.reserved:
                name = '_' + name
            self.packvariables[site] = var(name)
        anchor = self.packvariables[site]
        alias = 'native_pack'
        while alias in self.reserved:
            alias = '_' + alias
        self.helperbindings[alias] = 'table.pack'
        self.output.append(n('assign', targets=[anchor], values=[n('call', func=var(alias), args=[args[0].node])]))
        return packedvalues(expression2(anchor, True))

    def openrange2(self, start, last, env):
        if type(start) != int or not 1 <= start <= 4097:
            raise programerror('open range start unresolved')
        snapshot = env.get(self.state2)
        self.validatetop(env, snapshot)
        if snapshot is None:
            return super().registerrange(start, last)
        if not isinstance(last, expression2) or last.node != self.top(snapshot):
            raise programerror('range end is not its current producer top')
        for key in sorted(self.cellregisters):
            if key > snapshot.first:
                self.output.append(n('assign', targets=[n('index', base=snapshot.packed.expression.node, key=lit(key - snapshot.first))], values=[self.reg(key)]))
        prefix = tuple((expression2(self.reg(i)) for i in range(start, snapshot.first + 1)))
        alias = 'native_unpack'
        while alias in self.reserved:
            alias = '_' + alias
        self.helperbindings[alias] = 'table.unpack'
        return openrange(prefix, expression2(n('call', func=var(alias), args=[snapshot.packed.expression.node, lit(max(1, start - snapshot.first)), self.count(snapshot)])))

    def evaluate(self, e, env):
        e = unparen(e)
        if e.tag == 'call':
            f = self.require(e['func'], env)
            if isinstance(f, marker) and f.kind == 'pack_native_results':
                return self.nativepack(e, env)
            if isinstance(f, (rangereader, logicalrangereader)):
                args = [self.require(a, env) for a in e['args']]
                if isinstance(f, rangereader):
                    from sourcerecovery import logicalslots
                    if len(args) != 4 or not isinstance(args[0], registers) or (not isinstance(args[1], logicalslots)):
                        raise programerror('CFG argument range ABI changed')
                    start, last = args[2:]
                else:
                    if len(args) != 3 or not isinstance(args[0], logicalframeview):
                        raise programerror('CFG return range ABI changed')
                    start, last = args[1:]
                return self.openrange2(start, last, env) if isinstance(last, expression2) else super().registerrange(start, last)
            if isinstance(f, expression2) or (isinstance(f, builtin2) and f.name.startswith('nativeenv.')):
                function = self.capture(f) if isinstance(f, expression2) else expression2(self.ast(f), True)
                args = []
                for i, arg in enumerate(e['args']):
                    value = self.require(arg, env)
                    if i < len(e['args']) - 1:
                        value = self.capture(expression2(self.ast(self.scalar(value))))
                    args.append(value)
                return expression2(n('call', func=function.node, args=self.argumentnodes(args)))
        return super().evaluate(e, env)

def lowerrangecfgtemplate(tree, decoder, program, constants, *, roles, sourcemodel, capturecontext2, maxstates=10000, universe2=None):
    from largecfglift import preparetemplate, forkenvironment, lowerhandlerpaths
    from vararglift import discovervarargcontract, discovertopbinding
    from structuredcfg import structurecfg
    copied = dict(program)
    copied['_range_register_universe'] = universe2
    lifter, base, prefix = preparetemplate(tree, decoder, copied, constants, roles, sourcemodel, capturecontext2, liftertype=rangestatelifter)
    contract = discovervarargcontract(decoder, roles, sourcemodel)
    lifter.topbinding = discovertopbinding(decoder, contract)
    base[lifter.topbinding] = 0
    base[lifter.state2] = None
    calls = [e for opcode in sorted(decoder.handlers) for e in walk(decoder.handlers[opcode]['body']) if e.tag == 'call']
    lifter.sourcecallids = {id(e): i for i, e in enumerate(calls)}
    blocks = {b['pc']: b for b in program['decoded_blocks']}
    edges = {pc: set() for pc in blocks}
    for e in program['recovered_edges']:
        edges[e['from']].add(e['to'])
    entry = (1, None)
    todo = deque([(entry, None)])
    queued = {entry}
    bodies = {}
    totalwork = 0
    while todo:
        if len(queued) > maxstates:
            raise programerror('open-result CFG specialization state budget exceeded')
        key, snapshot = todo.popleft()
        pc = key[0]
        if pc not in blocks:
            raise programerror('range specialization reaches missing block')
        block = blocks[pc]
        op = block['instructions'][0]['opcode']
        env = forkenvironment(base, lifter)
        env[lifter.state2] = snapshot
        env[lifter.topbinding] = expression2(lifter.top(snapshot)) if snapshot else 0
        lifter.currentblock = block
        lifter.constants = constants[pc]
        lifter.budget = 0
        env[decoder.abi['cursor']] = pc + 4
        env[decoder.abi['origin']] = pc
        for target, value in zip(decoder.abi['read']['targets'], (op, *block['word_values'][1:4], marker('callback'), 0, False, 0)):
            env[target.get('binding')] = value
        try:
            part = lowerhandlerpaths(lifter, decoder.handlers[op]['body'], env, decoder.abi, edges[pc])
        except programerror as error:
            raise programerror('pc ' + str(pc) + ' opcode ' + str(op) + ': ' + str(error)) from error
        totalwork += lifter.budget
        if totalwork > 50000000:
            raise programerror('open-result CFG total analysis budget exceeded')
        for node in walk(part):
            if node.tag != 'jump':
                continue
            state = lifter.jumpstates.pop(id(node))
            nextkey2 = (node['pc'], state.key if state else None)
            node.d['pc'] = nextkey2
            if nextkey2 not in queued:
                queued.add(nextkey2)
                todo.append((nextkey2, state))
        bodies[key] = part
    if {key[0] for key in bodies} != set(blocks):
        raise programerror('range specialization left unaccounted source blocks')
    if not lifter.copysites:
        raise programerror('range CFG fallback has no proven open result copy')
    discovered = set(lifter.registersused) | lifter.cellregisters
    if universe2 is None or not discovered <= universe2:
        if universe2 is not None:
            raise programerror('range CFG register discovery did not reach a fixed point')
        return lowerrangecfgtemplate(tree, decoder, program, constants, roles=roles, sourcemodel=sourcemodel, capturecontext2=capturecontext2, maxstates=maxstates, universe2=discovered)
    structured = structurecfg(bodies, entry=entry, allowloopexitflags=True)
    packs = [lifter.packvariables[k] for k in sorted(lifter.packvariables)]
    declarations = lifter.declarations() + ([n('local', names=packs, values=[])] if packs else [])
    return {'body': declarations + prefix + structured, 'argument_count': program['prototype']['function_metadata'][0], 'variadic': bool(program['prototype']['function_metadata'][2]), 'capture_representation': lifter.capturerepresentation, 'capture_indices': sorted(lifter.capturesused), 'capture_names': {i: lifter.capturename(i)['name'] for i in sorted(lifter.capturesused)}, 'argument_names': [lifter.arg(i)['name'] for i in range(1, program['prototype']['function_metadata'][0] + 1)], 'helper_bindings': dict(lifter.helperbindings), 'visited_pcs': sorted(blocks), 'open_range_strategy': 'cfg_provenance_specialization', 'range_state_count': len(bodies), 'standalone_program': False}
