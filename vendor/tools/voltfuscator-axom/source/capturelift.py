from dataclasses import dataclass
import copy
from luaast import parser2, binder2, node2, n, var, lit, walk
from staticpasses import unparen, model2, namespace2, tablevalue
from sourcerecovery import expression2, marker, globals2, logicalslots, unboxedcache
from largelift import templatelifter, registers, captures2, capturecell
from programdecode import programerror
capturefactorysource = 'return function(index)\n local frame=context\n if not frame then env.error("Voltfuscator: C062",0) end\n local cells=frame[-2]\n if not cells then\n  cells={}; rawset(frame,-2,cells)\n  setmetatable(frame,{__index=function(_,key)\n   local cell=cells[key];if cell then return cell[1] end\n  end,__newindex=function(object,key,value)\n   local cell=cells[key]\n   if cell then cell[1]=value else rawset(object,key,value) end\n  end})\n end\n local cell=cells[-index]\n if not cell then\n  local physical=frame[-1][index]\n  cell={frame[physical]};rawset(frame,physical,nil)\n  cells[physical]=cell;cells[-index]=cell\n end\n return cell\nend'
closesource = 'return function(first)\n local cells=frame[-2]\n if cells then\n  for key,cell in next,cells do\n   if key<=-first then\n    local physical=slots[-key]\n    cells[physical]=nil\n    rawset(frame,physical,cell[1]);cells[key]=nil\n   end\n  end\n end\nend'
entrysource = 'return function(proto,adapter,packed,captures,count,stack,variadic,globals,...)\n local selected=cache[proto]\n if selected==nil then selected=adapter(proto,false,false,token);cache[proto]=selected end\n if selected then\n  return delegated(proto,adapter,packed,captures,count,stack,variadic,globals,...)\n else\n  return native(proto,adapter,packed,captures,count,stack,variadic,globals,...)\n end\nend'

def alphashape(node, externals):
    locals2 = {}
    declared = set()
    for e in walk(node):
        if e.tag == 'function':
            declared.update((p.get('binding') for p in e['params']))
        if e.tag == 'local':
            declared.update((p.get('binding') for p in e['names']))
        if e.tag == 'localfunc':
            declared.add(e['name'].get('binding'))
        if e.tag == 'fornum':
            declared.add(e['name'].get('binding'))
        if e.tag == 'forin':
            declared.update((p.get('binding') for p in e['names']))

    def shape(value):
        if isinstance(value, node2):
            value = unparen(value)
            if value.tag == 'var':
                b = value.get('binding')
                if b in declared:
                    if b not in locals2:
                        locals2[b] = len(locals2)
                    return ('local', locals2[b])
                if b not in externals:
                    raise programerror('unproven external in capture helper')
                return ('external', externals[b])
            return (value.tag, tuple(((k, shape(v)) for k, v in value.d.items() if k != 'binding')))
        if isinstance(value, (list, tuple)):
            return tuple((shape(v) for v in value))
        return value
    return shape(node)

def expectedshape(source, externalnames):
    t = parser2(source).parse()
    binder2().block(t)
    return alphashape(t[0]['values'][0], {'g:' + name: name for name in externalnames})

def nativealias(model, binding, name):
    values = model.defs.get(binding, [])
    if len(values) != 1:
        return False
    value = unparen(values[0])
    if value.tag != 'index' or model2([], {}).evaluate(value['key'], {}) != name.encode():
        return False
    try:
        return model.evaluate(value['base'], {}) == namespace2('env')
    except programerror:
        return False

def discovercapturecontracts(tree, decoder, roles, model):
    frames = [b for b, v in roles.items() if isinstance(v, registers)]
    slots = [b for b, v in roles.items() if isinstance(v, logicalslots)]
    if len(frames) != 1 or len(slots) != 1:
        raise programerror('capture frame/slot ABI ambiguous')
    frame, slot = (frames[0], slots[0])
    environmental = {b: 'env' for b, v in model.roots.items() if v == namespace2('env')}
    aliases = {}
    for b in model.defs:
        for name in ('rawset', 'setmetatable', 'next'):
            if nativealias(model, b, name):
                aliases[b] = name
    gettersig = expectedshape(capturefactorysource, ('context', 'env', 'rawset', 'setmetatable'))
    closesig = expectedshape(closesource, ('frame', 'slots', 'next', 'rawset'))
    getters = []
    closes = []
    for s in decoder.function['body']:
        if s.tag != 'localfunc':
            continue
        f = s['func']
        body = f['body']
        if len(body) == 7 and body[0].tag == 'local' and (len(body[0]['values']) == 1) and (unparen(body[0]['values'][0]).tag == 'var'):
            context = unparen(body[0]['values'][0]).get('binding')
            try:
                if alphashape(f, {**environmental, **aliases, context: 'context'}) == gettersig:
                    getters.append((s['name'].get('binding'), context))
            except programerror:
                pass
        try:
            if alphashape(f, {**aliases, frame: 'frame', slot: 'slots'}) == closesig:
                closes.append(s['name'].get('binding'))
        except programerror:
            pass
    if len(getters) != 1 or len(closes) != 1:
        raise programerror('exact captured-cell lifetime helpers were not proven')
    nativebindings = []
    for b, values in model.defs.items():
        if any((unparen(v) is decoder.function for v in values)):
            nativebindings.append(b)
    if len(nativebindings) != 1:
        raise programerror('native interpreter function identity unresolved')
    native = nativebindings[0]
    entrysig = expectedshape(entrysource, ('cache', 'token', 'delegated', 'native'))
    entries = []
    for b, values in model.defs.items():
        if len(values) != 1:
            continue
        f = unparen(values[0])
        if f.tag != 'function' or len(f['params']) != 8 or (not f['variadic']) or (len(f['body']) != 3):
            continue
        first, probe, branch = f['body']
        if first.tag != 'local' or len(first['values']) != 1 or branch.tag != 'if' or (len(branch['arms']) != 1) or (len(branch['other']) != 1):
            continue
        lookup = unparen(first['values'][0])
        if lookup.tag != 'index' or unparen(lookup['base']).tag != 'var':
            continue
        yes = branch['arms'][0][1]
        no = branch['other']
        if len(yes) != 1 or yes[0].tag != 'return' or no[0].tag != 'return' or (len(yes[0]['values']) != 1) or (len(no[0]['values']) != 1):
            continue
        a = unparen(yes[0]['values'][0])
        z = unparen(no[0]['values'][0])
        if a.tag != z.tag or a.tag != 'call' or unparen(a['func']).tag != 'var' or (unparen(z['func']).get('binding') != native):
            continue
        delegated = unparen(a['func']).get('binding')
        defs = model.defs.get(delegated, [])
        if len(defs) != 1 or unparen(defs[0]).tag != 'function' or len(unparen(defs[0])['params']) != 8:
            continue
        tokens = set()
        for call in walk(probe):
            if call.tag == 'call' and len(call['args']) == 4 and (unparen(call['args'][3]).tag == 'var'):
                tokens.add(unparen(call['args'][3]).get('binding'))
        if len(tokens) != 1:
            continue
        token = next(iter(tokens))
        cache = unparen(lookup['base']).get('binding')
        try:
            if alphashape(f, {cache: 'cache', token: 'token', delegated: 'delegated', native: 'native'}) == entrysig:
                entries.append({'entry': b, 'native': native, 'delegated': delegated, 'token': token})
        except programerror:
            pass
    if len(entries) != 1:
        raise programerror('native/delegated VM entry dispatcher unresolved')
    return {'getter_binding': getters[0][0], 'context_binding': getters[0][1], 'close_binding': closes[0], 'frame_binding': frame, 'slot_binding': slot, **entries[0], 'delegate_equivalence_proven': False}

@dataclass(frozen=True)
class cellreference:
    expression: node2

@dataclass(frozen=True)
class capturebuilder:
    child: int

@dataclass(frozen=True)
class childprogram:
    child: int

@dataclass(frozen=True)
class childbundle:
    child: int

@dataclass(frozen=True)
class adaptertoken:
    child: int

@dataclass(frozen=True)
class capturebundle:
    child: int
    cells: tuple

@dataclass
class opaqueadapter:
    function: node2

@dataclass
class nativeclosure:
    bundle: capturebundle
    guards: tuple
    environment: dict

@dataclass
class capturecontext:
    graph: dict
    references: list
    templates: dict
    contracts: dict
    reservednames: frozenset = frozenset()

def buildcapturetemplates(tree, decoder, graph, constantresult, *, roles=None, sourcemodel=None):
    import re
    from constantvalues import datamodel
    from largelift import sourceroles
    from largecfglift import lowercfgtemplate
    roles = sourceroles(decoder, tree) if roles is None else roles
    model = datamodel(tree) if sourcemodel is None else sourcemodel
    contracts = discovercapturecontracts(tree, decoder, roles, model)
    reserved = frozenset((c['value'].decode('ascii') for blocks in constantresult['constants'].values() for values in blocks.values() for c in values.values() if isinstance(c['value'], bytes) and re.fullmatch(b'[A-Za-z_][A-Za-z_0-9]*', c['value'])))
    templates = {}
    failures = {}
    openfailures = {}
    active = set()
    done = set()
    nodes = graph['nodes']
    context = capturecontext(graph, constantresult['child_references'], templates, contracts, reserved)

    def visit(index):
        if index in done:
            return
        if index in active:
            raise programerror('cyclic authenticated child graph')
        if type(index) != int or not 0 <= index < len(nodes) or nodes[index]['node_id'] != index:
            raise programerror('child node identity mismatch')
        active.add(index)
        program = nodes[index]
        for child in program['child_node_ids'].values():
            visit(child)
        try:
            templates[index] = lowercfgtemplate(tree, decoder, program, constantresult['constants'][index], roles=roles, sourcemodel=model, capturecontext2=context, allowloopexitflags=True)
        except programerror as error:
            failures[index] = str(error)
            if 'source helper loop is not bounded scalar control' in str(error):
                if not program['prototype']['children']:
                    from openrangelift import loweropenlineartemplate
                    try:
                        templates[index] = loweropenlineartemplate(tree, decoder, program, constantresult['constants'][index], roles=roles, sourcemodel=model, capturecontext2=context)
                        del failures[index]
                    except programerror as fallback:
                        openfailures[index] = str(fallback)
                if index not in templates:
                    from rangecfglift import lowerrangecfgtemplate
                    try:
                        templates[index] = lowerrangecfgtemplate(tree, decoder, program, constantresult['constants'][index], roles=roles, sourcemodel=model, capturecontext2=context)
                        del failures[index]
                        openfailures.pop(index, None)
                    except programerror as fallback:
                        openfailures[index] = str(fallback)
        active.remove(index)
        done.add(index)
    for index in range(len(nodes)):
        visit(index)
    return {'templates': templates, 'failures': failures, 'open_range_failures': openfailures, 'contracts': contracts, 'lowering_coverage_complete': not failures and len(templates) == len(nodes), 'standalone_program': False, 'complete_source_backend': False, 'capture_builder_equivalence_proven': False, 'adapter_admission_equivalence_proven': False}

def replacefreenames(node, replacements):
    result = copy.deepcopy(node)

    def visit(v):
        if isinstance(v, node2):
            if v.tag == 'var' and v['name'] in replacements:
                replacement = copy.deepcopy(replacements[v['name']])
                v.tag = replacement.tag
                v.d = replacement.d
                return
            for value in v.d.values():
                visit(value)
        elif isinstance(v, (list, tuple)):
            for value in v:
                visit(value)
    visit(result)
    return result

class closuretemplatelifter(templatelifter):
    capturerepresentation = 'cell_handles'

    def __init__(self, tree, program, constants, *, sourcemodel=None):
        super().__init__(tree, program, constants, sourcemodel=sourcemodel)
        self.context = program.get('_capture_context')
        if not isinstance(self.context, capturecontext):
            raise programerror('explicit capture context required')
        self.nodeid = program['node_id']
        self.contract = self.context.contracts
        self.reserved.update(self.context.reservednames)
        prefix = 'function_' + str(self.nodeid) + '_'
        while any((name.startswith(prefix) for name in self.reserved)):
            prefix = '_' + prefix
        self.registerprefix = prefix + 'register_'
        self.captureprefix = prefix + 'capture_'
        self.argumentprefix = prefix + 'argument_'
        self.valueprefix = prefix + 'value_'
        self.cellprefix = prefix + 'cell_'
        self.cellregisters = {pair[1] + 1 for index, node in program['child_node_ids'].items() for pair in self.context.graph['nodes'][node]['capture_pairs'] if pair[0] == 1}
        if any((type(i) != int or not 1 <= i <= 4096 for i in self.cellregisters)):
            raise programerror('captured register address out of bounds')
        self.slotfact = ('capture_slots_installed', self.nodeid)

    def capture(self, value):
        if not isinstance(value, expression2) or value.captured:
            return value
        self.names += 1
        name = var(self.valueprefix + str(self.names))
        self.output.append(n('local', names=[name], values=[value.node]))
        return expression2(name, True)

    def cellhandle(self, key):
        if key not in self.cellregisters:
            raise programerror('capture did not name a declared register cell')
        self.registersused.add(key)
        return var(self.cellprefix + str(key))

    def reg(self, key):
        plain = super().reg(key)
        return n('index', base=self.cellhandle(key), key=lit(1)) if key in self.cellregisters else plain

    def declarations(self):
        plain = [var(self.registerprefix + str(i)) for i in sorted(self.registersused - self.cellregisters)]
        out = [n('local', names=plain, values=[])] if plain else []
        out += [n('local', names=[self.cellhandle(i)], values=[n('table', fields=[])]) for i in sorted(self.cellregisters)]
        return out

    def closecells(self, first):
        if type(first) != int or not 1 <= first <= 4097:
            raise programerror('capture close threshold unresolved')
        for key in sorted(self.cellregisters):
            if key < first:
                continue
            handle = self.cellhandle(key)
            self.output.append(n('assign', targets=[handle], values=[n('table', fields=[(None, n('index', base=handle, key=lit(1)))])]))

    def ast(self, value):
        if isinstance(value, nativeclosure):
            for guard in value.guards:
                if not isinstance(value.environment.get(guard), opaqueadapter):
                    raise programerror('native closure escaped before its admission adapters were assigned')
            child = value.bundle.child
            if child not in self.context.templates:
                raise programerror('child template ' + str(child) + ' is incomplete')
            template = self.context.templates[child]
            if template.get('capture_representation') != 'cell_handles':
                raise programerror('child template uses incompatible capture representation')
            replacements = {}
            for i, name in template['capture_names'].items():
                if not 1 <= i <= len(value.bundle.cells):
                    raise programerror('child free capture is absent from its descriptor')
                replacements[name] = value.bundle.cells[i - 1].expression
            body = [replacefreenames(s, replacements) for s in template['body']]
            for name, original in template['helper_bindings'].items():
                if name in self.helperbindings and self.helperbindings[name] != original:
                    raise programerror('native helper binding collision')
                self.helperbindings[name] = original
            return n('function', params=[var(a) for a in template['argument_names']], variadic=template.get('variadic', False), body=body)
        return super().ast(value)

    def makefunction(self, f, env):
        body = f['body']
        if not f['params'] and f['variadic'] and (len(body) == 2) and (body[0].tag == 'if') and (body[1].tag == 'return') and (len(body[1]['values']) == 1):
            call = unparen(body[1]['values'][0])
            guard = body[0]
            if call.tag == 'call' and unparen(call['func']).tag == 'var' and (unparen(call['func']).get('binding') == self.contract['entry']) and (len(call['args']) == 9):
                if len(guard['arms']) != 1 or guard['other']:
                    raise programerror('native closure admission guard malformed')
                cond, actions = guard['arms'][0]
                cond = unparen(cond)
                if cond.tag != 'binary' or cond['op'] != 'or' or len(actions) != 1 or (actions[0].tag != 'callstat'):
                    raise programerror('native closure admission guard malformed')
                guards = []
                for side in (cond['left'], cond['right']):
                    side = unparen(side)
                    if side.tag != 'unary' or side['op'] != 'not' or unparen(side['arg']).tag != 'var':
                        raise programerror('native closure admission guard not proven')
                    guards.append(unparen(side['arg']).get('binding'))
                action = unparen(actions[0]['expr'])
                if action.tag != 'call' or len(action['args']) != 2 or self.require(action['args'][0], env) != b'Voltfuscator: C058' or (self.require(action['args'][1], env) != 0):
                    raise programerror('native closure admission error not proven')
                args = call['args']
                proto = self.require(args[0], env)
                adapter = self.require(args[1], env)
                captures = self.require(args[3], env)
                if not isinstance(proto, childprogram) or not isinstance(adapter, adaptertoken) or (not isinstance(captures, capturebundle)) or (not proto.child == adapter.child == captures.child):
                    raise programerror('native closure child/capture bundle mismatch')
                if self.require(args[2], env) is not None or [self.require(args[i], env) for i in (4, 5, 6)] != [0, 0, False] or (not isinstance(self.require(args[7], env), globals2)) or (unparen(args[8]).tag != 'vararg'):
                    raise programerror('native closure forwarding ABI not proven')
                return nativeclosure(captures, tuple(guards), env)
        return opaqueadapter(f)

    def evaluate(self, e, env):
        e = unparen(e)
        if e.tag == 'function':
            return self.makefunction(e, env)
        if e.tag == 'index':
            base = self.require(e['base'], env)
            key = self.require(e['key'], env)
            if isinstance(base, capturecell):
                if key != 1:
                    raise programerror('captured cell accessed outside its value field')
                return expression2(n('index', base=self.capturename(base.index), key=lit(1)))
            if isinstance(base, childbundle):
                if key == 1:
                    return childprogram(base.child)
                if key == 2:
                    return capturebuilder(base.child)
                if key == 3:
                    return adaptertoken(base.child)
                raise programerror('unrecognized child descriptor tuple field')
            if isinstance(base, children2):
                matches = []
                stride = self.program['prototype']['instruction_codec_parameters'][3]
                for ref in self.context.references:
                    if ref['node'] != self.nodeid or ref['pc'] != self.currentblock['pc']:
                        continue
                    di = ref['dictionary_index']
                    word = self.program['prototype']['word_dictionary'][di - 1]
                    if key == di * stride + word % 2 * 256 + 1:
                        matches.append(ref['child_node'])
                if len(matches) != 1:
                    raise programerror('closure operand does not select one authenticated child')
                return childbundle(matches[0])
        if e.tag == 'call':
            f = self.require(e['func'], env)
            if isinstance(f, marker) and f.kind == 'capture_close':
                args = [self.require(a, env) for a in e['args']]
                if len(args) != 1:
                    raise programerror('close helper arity mismatch')
                self.closecells(args[0])
                return None
            if isinstance(f, capturebuilder):
                args = [self.require(a, env) for a in e['args']]
                if len(args) != 4 or args[0] is not None or (not isinstance(args[1], captures2)) or (args[2] is not None) or (args[3] != marker('capture_factory')):
                    raise programerror('capture builder invocation ABI unresolved')
                if not env.get(self.slotfact) or not isinstance(env.get(self.contract['context_binding']), registers):
                    raise programerror('capture builder invoked without its private frame context')
                cells = []
                for kind, index in self.context.graph['nodes'][f.child]['capture_pairs']:
                    if kind == 1:
                        alias = self.capture(expression2(self.cellhandle(index + 1)))
                        cells.append(cellreference(alias.node))
                    elif kind == 0:
                        cells.append(cellreference(self.capturename(index + 1)))
                    else:
                        raise programerror('unrecognized capture descriptor kind')
                return capturebundle(f.child, tuple(cells))
        return super().evaluate(e, env)

    def writeaddress(self, target, value, env):
        if isinstance(target, tuple):
            base, key = target
            if isinstance(base, registers) and key == -1 and isinstance(value, logicalslots):
                env[self.slotfact] = True
                return
            if isinstance(base, capturecell):
                if key != 1:
                    raise programerror('captured cell write outside value field')
                self.output.append(n('assign', targets=[n('index', base=self.capturename(base.index), key=lit(1))], values=[self.ast(value)]))
                return
            if isinstance(base, unboxedcache):
                if not isinstance(key, nativeclosure) or not isinstance(value, opaqueadapter):
                    raise programerror('unrecognized private closure adapter cache write')
                return
        return super().writeaddress(target, value, env)

class children2:
    pass
