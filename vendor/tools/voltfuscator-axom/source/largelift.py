from dataclasses import dataclass
from luaast import n, var, walk, lit
from staticpasses import unparen, tablevalue, unknown2, truth, model2, namespace2, builtin2
from sourcerecovery import straightlinelifter, expression2, marker, globals2, constants2, logicalslots, unboxedcache, registerslots, readablesource
from programdecode import programerror
from semanticedges import dispatchrepeatbody

class registers:
    pass

@dataclass(frozen=True)
class capturecell:
    index: int

class captures2:
    pass

@dataclass(frozen=True)
class packedvalues:
    expression: expression2

@dataclass(frozen=True)
class rangereader:
    pass

@dataclass(frozen=True)
class logicalrangereader:
    pass

class logicalframeview:
    pass

@dataclass(frozen=True)
class fixedrange:
    values: tuple

@dataclass(frozen=True)
class openrange:
    prefix: tuple
    spread: expression2

@dataclass(frozen=True)
class registerorconstant:
    threshold: int

class templatelifter(straightlinelifter):
    capturerepresentation = 'values'
    acceptsymbolicbranches = True

    def lowerdynamicloop(self, statement, environment, start, end, step):
        return False

    def jumpnode(self, cursor, state):
        return n('jump', pc=cursor)

    def __init__(self, tree, program, constants, *, sourcemodel=None):
        super().__init__([] if sourcemodel is not None else tree, program, constants)
        if sourcemodel is not None:
            self.defs = sourcemodel.defs
            self.builders = sourcemodel.builders
            self.roots = dict(sourcemodel.roots)
        self.registersused = set()
        self.capturesused = set()
        self.runtimetables = {}
        self.helperbindings = {}

        def privateprefix(prefix):
            while any((name.startswith(prefix) for name in self.reserved)):
                prefix = '_' + prefix
            return prefix
        self.registerprefix = privateprefix('register_')
        self.captureprefix = privateprefix('capture_')
        self.argumentprefix = privateprefix('argument_')

    def require(self, e, env):
        value = self.evaluate(e, env)
        if value is unknown2:
            e = unparen(e)
            raise programerror('unresolved bound variable ' + e.get('name', '?') if e.tag == 'var' else 'unresolved source expression ' + e.tag)
        return value

    def scalar(self, value):
        if isinstance(value, openrange):
            return value.prefix[0] if value.prefix else value.spread
        return (value.values[0] if value.values else None) if isinstance(value, fixedrange) else value

    def ast(self, value):
        value = self.scalar(value)
        if isinstance(value, builtin2) and value.name.startswith('nativeenv.'):
            original = value.name[len('nativeenv.'):]
            name = 'native_' + original.replace('.', '_')
            while name in self.reserved:
                name = '_' + name
            self.helperbindings[name] = original
            return var(name)
        if isinstance(value, tablevalue):
            if id(value) not in self.runtimetables:
                anchor = self.capture(expression2(n('table', fields=[])))
                self.runtimetables[id(value)] = (value, anchor)
                for key, item in value.values.items():
                    if type(key) not in (int, float, bytes):
                        raise programerror('non-scalar internal table key escaped into source')
                    self.output.append(n('assign', targets=[n('index', base=anchor.node, key=self.ast(key))], values=[self.ast(item)]))
            return self.runtimetables[id(value)][1].node
        return super().ast(value)

    def declarations(self):
        return [n('local', names=[self.reg(i) for i in sorted(self.registersused)], values=[])] if self.registersused else []

    def reg(self, key):
        if type(key) != int or not 1 <= key <= 4096:
            raise programerror('symbolic or invalid register address')
        self.registersused.add(key)
        return var(self.registerprefix + str(key))

    def arg(self, index):
        return var(self.argumentprefix + str(index))

    def capturename(self, index):
        if type(index) != int or not 1 <= index <= 4096:
            raise programerror('invalid capture index')
        self.capturesused.add(index)
        return var(self.captureprefix + str(index))

    def evaluate(self, e, env):
        e = unparen(e)
        if e.tag == 'table':
            values = {}
            index = 1
            for position, (key, value) in enumerate(e['fields']):
                field = self.scalar(self.require(key, env)) if key is not None else index
                if key is None:
                    index += 1
                if type(field) not in (int, float, bytes):
                    raise programerror('non-scalar constructor key requires runtime table lowering')
                item = self.require(value, env)
                if key is None and position == len(e['fields']) - 1 and (unparen(value).tag in ('call', 'method', 'vararg')) and (value.tag != 'paren'):
                    raise programerror('constructor trailing result expansion requires further lowering')
                item = self.capture(self.scalar(item))
                if item is None:
                    values.pop(field, None)
                else:
                    values[field] = item
            return tablevalue(values)
        if e.tag == 'index':
            base = self.scalar(self.require(e['base'], env))
            key = self.scalar(self.require(e['key'], env))
            if isinstance(base, namespace2) and isinstance(key, bytes):
                if base.name == 'env' and key in (b'math', b'string', b'table', b'bit32', b'bit'):
                    return namespace2('bit32' if key == b'bit' else key.decode('ascii'))
                if base.name == 'env' and key in (b'type', b'pcall', b'getmetatable', b'next', b'error', b'select', b'rawget', b'rawset', b'unpack'):
                    return builtin2('nativeenv.' + key.decode('ascii'))
                return model2.evaluate(self, e, env)
            if isinstance(base, packedvalues):
                if key != b'n' and (type(key) != int or key < 1):
                    raise programerror('invalid packed result field')
                return expression2(n('index', base=base.expression.node, key=self.ast(key)))
            if isinstance(base, tablevalue) and (id(base) in self.runtimetables or isinstance(key, expression2) or type(key) == bool):
                return expression2(n('index', base=self.ast(base), key=self.ast(key)))
            if isinstance(base, registers):
                return expression2(self.reg(key))
            if isinstance(base, captures2):
                self.capturename(key)
                return capturecell(key)
            if isinstance(base, capturecell):
                if key != 1:
                    raise programerror('capture cell field is not its value')
                return expression2(self.capturename(base.index))
        if e.tag == 'unary':
            value = self.scalar(self.require(e['arg'], env))
            if e['op'] == '#' and isinstance(value, tablevalue):
                indices = {k for k in value.values if type(k) == int and k >= 1}
                dense = indices == set(range(1, len(indices) + 1))
                if id(value) in self.runtimetables or not dense or any((isinstance(value.values[k], expression2) for k in indices)):
                    return expression2(n('unary', op='#', arg=self.ast(value)))
                return len(indices)
            if isinstance(value, expression2):
                return expression2(n('unary', op=e['op'], arg=value.node))
            if value is None or type(value) in (bool, int, float, bytes):
                return model2.evaluate(self, n('unary', op=e['op'], arg=lit(value)), env)
        if e.tag == 'binary':
            left = self.scalar(self.require(e['left'], env))
            if e['op'] in ('and', 'or'):
                if isinstance(left, expression2):
                    before = len(self.output)
                    right = self.scalar(self.require(e['right'], env))
                    if len(self.output) != before:
                        raise programerror('short-circuit RHS produced unconditional effects')
                    return expression2(n('binary', op=e['op'], left=left.node, right=self.ast(right)))
                if e['op'] == 'and' and (not truth(left)) or (e['op'] == 'or' and truth(left)):
                    return left
                return self.scalar(self.require(e['right'], env))
            right = self.scalar(self.require(e['right'], env))
            if isinstance(left, expression2) or isinstance(right, expression2):
                return expression2(n('binary', op=e['op'], left=self.ast(left), right=self.ast(right)))
            if (left is None or type(left) in (bool, int, float, bytes)) and (right is None or type(right) in (bool, int, float, bytes)):
                return model2.evaluate(self, n('binary', op=e['op'], left=lit(left), right=lit(right)), env)
        if e.tag == 'call':
            f = self.require(e['func'], env)
            if isinstance(f, builtin2):
                args = [self.require(a, env) for a in e['args']]
                if f.name.startswith('nativeenv.') or any((isinstance(a, (expression2, fixedrange, openrange)) for a in args)):
                    native = f if f.name.startswith('nativeenv.') else builtin2('nativeenv.' + f.name)
                    return expression2(n('call', func=self.ast(native), args=self.argumentnodes(args)))
            if isinstance(f, marker) and f.kind == 'empty_frame_close':
                args = [self.require(a, env) for a in e['args']]
                if self.program['prototype']['children'] or len(args) != 1 or type(args[0]) != int:
                    raise programerror('capture close cannot be eliminated')
                return None
            if isinstance(f, marker) and f.kind == 'pack_native_results':
                args = [self.require(a, env) for a in e['args']]
                if len(args) != 1 or not isinstance(args[0], expression2) or args[0].node.tag not in ('call', 'method'):
                    raise programerror('native result pack does not wrap exactly one call')
                name = 'native_pack'
                while name in self.reserved:
                    name = '_' + name
                self.helperbindings[name] = 'table.pack'
                return packedvalues(self.capture(expression2(n('call', func=var(name), args=[args[0].node]))))
            if isinstance(f, registerorconstant):
                args = [self.require(a, env) for a in e['args']]
                if len(args) != 1 or type(args[0]) != int:
                    raise programerror('RK accessor argument unresolved')
                key = args[0]
                if key >= f.threshold:
                    stride = self.program['prototype']['instruction_codec_parameters'][3]
                    encoded = key - f.threshold
                    if encoded % stride or encoded // stride not in self.constants:
                        raise programerror('RK constant reference unresolved')
                    return self.constants[encoded // stride]['value']
                return expression2(self.reg(key + 1))
            if isinstance(f, rangereader):
                args = [self.require(a, env) for a in e['args']]
                if len(args) != 4 or not isinstance(args[0], registers) or (not isinstance(args[1], logicalslots)):
                    raise programerror('register range storage ABI unresolved')
                return self.registerrange(*args[2:])
            if isinstance(f, logicalrangereader):
                args = [self.require(a, env) for a in e['args']]
                if len(args) != 3 or not isinstance(args[0], logicalframeview):
                    raise programerror('logical return range storage ABI unresolved')
                return self.registerrange(*args[1:])
            if isinstance(f, marker) and f.kind == 'logical_frame_view':
                if e['args']:
                    raise programerror('logical frame view arity mismatch')
                return logicalframeview()
            if isinstance(f, expression2):
                args = [self.require(a, env) for a in e['args']]
                return expression2(n('call', func=f.node, args=self.argumentnodes(args)))
        return super().evaluate(e, env)

    def registerrange(self, first, last):
        if type(first) != int or type(last) != int or (not 1 <= first <= 4097) or (not 0 <= last <= 4096):
            raise programerror('open argument/result range requires multiple-result lowering')
        return fixedrange(tuple((expression2(self.reg(i)) for i in range(first, last + 1))))

    def argumentnodes(self, values):
        result = []
        for i, value in enumerate(values):
            if isinstance(value, openrange):
                if i == len(values) - 1:
                    result.extend([self.ast(v) for v in value.prefix] + [value.spread.node])
                else:
                    result.append(self.ast(self.scalar(value)))
            elif isinstance(value, fixedrange):
                result.extend((self.ast(v) for v in value.values)) if i == len(values) - 1 else result.append(self.ast(value.values[0] if value.values else None))
            else:
                result.append(self.ast(value))
        return result

    def address(self, target, env):
        target = unparen(target)
        if target.tag == 'var':
            return target
        if target.tag != 'index':
            raise programerror('unrecognized source write address')
        return (self.require(target['base'], env), self.require(target['key'], env))

    def writeaddress(self, target, value, env):
        if not isinstance(target, tuple):
            return self.setvar(target, value, env)
        base, key = target
        if isinstance(base, registers):
            self.output.append(n('assign', targets=[self.reg(key)], values=[self.ast(value)]))
        elif isinstance(base, capturecell):
            if key != 1:
                raise programerror('capture cell write to non-value field')
            self.output.append(n('assign', targets=[self.capturename(base.index)], values=[self.ast(value)]))
        elif isinstance(base, tablevalue):
            if id(base) in self.runtimetables or isinstance(key, expression2) or key is None or (type(key) == bool):
                self.output.append(n('assign', targets=[n('index', base=self.ast(base), key=self.ast(key))], values=[self.ast(value)]))
            elif value is None:
                base.values.pop(key, None)
            else:
                base.values[key] = self.capture(value)
        elif isinstance(base, expression2):
            self.output.append(n('assign', targets=[n('index', base=base.node, key=self.ast(key))], values=[self.ast(value)]))
        else:
            raise programerror('unrecognized indexed source write')

    def block(self, body, env):
        for s in body:
            if s.tag in ('local', 'assign'):
                targets = s.get('names', s.get('targets', []))
                values = [self.require(v, env) for v in s['values']]
                if any((isinstance(v, openrange) for v in values)):
                    raise programerror('open range assignment requires further lowering')
                if any((isinstance(v, fixedrange) for v in values)):
                    adjusted = []
                    for i, value in enumerate(values):
                        if isinstance(value, fixedrange):
                            adjusted.extend(value.values) if i == len(values) - 1 else adjusted.append(value.values[0] if value.values else None)
                        else:
                            adjusted.append(value)
                    values = (adjusted + [None] * len(targets))[:len(targets)]
                if s['values'] and len(targets) != len(values):
                    if len(values) != 1 or not isinstance(values[0], expression2) or values[0].node.tag not in ('call', 'method'):
                        raise programerror('multiple-result assignment requires a proven native call')
                    names = []
                    for value2 in targets:
                        self.names += 1
                        while 'value_' + str(self.names) in self.reserved:
                            self.names += 1
                        names.append(var('value_' + str(self.names)))
                    self.output.append(n('local', names=names, values=[values[0].node]))
                    values = [expression2(name, True) for name in names]
                elif len(targets) > 1:
                    values = [self.capture(v) for v in values]
                addresses = [self.address(t, env) for t in targets]
                if len(targets) > 1:
                    addresses = [(self.capture(a[0]), self.capture(a[1])) if isinstance(a, tuple) else a for a in addresses]
                for i, target in enumerate(addresses):
                    self.writeaddress(target, values[i] if i < len(values) else None, env)
            elif s.tag == 'if':
                chosen = s['other']
                for condition, branch in s['arms']:
                    test = self.scalar(self.require(condition, env))
                    if isinstance(test, expression2):
                        raise programerror('runtime-dependent handler branch requires CFG structuring')
                    if truth(test):
                        chosen = branch
                        break
                result = self.block(chosen, env)
                if result[0]:
                    return result
            elif s.tag == 'return':
                values = [self.require(v, env) for v in s['values']]
                self.output.append(n('return', values=self.argumentnodes(values)))
                self.terminated = True
                return (True, None)
            elif s.tag == 'repeat':
                inner = dispatchrepeatbody(s, self.abi, self.currentblock['instructions'][0]['opcode'])
                if inner is None:
                    raise programerror('unrecognized cursor repeat')
                result = self.block(inner, env)
                if result[0]:
                    return result
            else:
                result = super().block([s], env)
                if result[0]:
                    return result
        return (False, None)

def sourceroles(decoder, tree):
    f = decoder.function
    params = f['params']
    model = model2([], {})
    env = registerslots(f, tree, includetables=True)
    frames = []
    rks = []
    for s in f['body']:
        if s.tag == 'local' and len(s['names']) == len(s['values']) == 1:
            value = unparen(s['values'][0])
            if value.tag == 'call' and len(value['args']) == 1:
                size = unparen(value['args'][0])
                if size.tag == 'binary' and size['op'] == '+' and (unparen(size['left']).tag == 'var') and (unparen(size['left']).get('binding') == params[5].get('binding')) and (model.evaluate(size['right'], {}) == 16):
                    frames.append(s['names'][0].get('binding'))
    if len(frames) != 1:
        raise programerror('source register allocation ABI unresolved')
    frame = frames[0]
    env[frame] = registers()
    for s in f['body']:
        if s.tag != 'localfunc':
            continue
        helper = s['func']
        if len(helper['params']) != 1 or len(helper['body']) != 1 or helper['body'][0].tag != 'if':
            continue
        branch = helper['body'][0]
        if len(branch['arms']) != 1 or len(branch['other']) != 1:
            continue
        cond, yes = branch['arms'][0]
        cond = unparen(cond)
        if cond.tag != 'binary' or cond['op'] != '>=' or unparen(cond['left']).tag != 'var' or (unparen(cond['left']).get('binding') != helper['params'][0].get('binding')):
            continue
        if len(yes) != 1 or yes[0].tag != 'return' or branch['other'][0].tag != 'return':
            continue
        if len(yes[0]['values']) != 1 or len(branch['other'][0]['values']) != 1:
            continue
        cv = unparen(yes[0]['values'][0])
        rv = unparen(branch['other'][0]['values'][0])
        if cv.tag != 'index' or unparen(cv['base']).tag != 'var' or unparen(cv['base']).get('binding') != params[0].get('binding'):
            continue
        if rv.tag != 'index' or unparen(rv['base']).tag != 'var' or unparen(rv['base']).get('binding') != frame:
            continue
        from sourcerecovery import canonical
        from luaast import parser2, binder2
        expected = parser2('return function(k) if k>=threshold then return constants[k-(threshold-1)] else return frame[slots[k+1]] end end').parse()
        binder2().block(expected)
        ef = expected[0]['values'][0]
        ec, ey = ef['body'][0]['arms'][0]
        key = helper['params'][0].get('binding')
        threshold = unparen(cond['right'])
        if threshold.tag != 'var':
            continue
        slots = next((b for b, v in env.items() if isinstance(v, logicalslots)), None)

        def shape(e, bindings):
            e = unparen(e)
            if e.tag == 'var':
                return ('v', bindings.get(e.get('binding'), '?'))
            if e.tag == 'lit':
                return ('lit', e['value'])
            if e.tag == 'binary':
                return ('bin', e['op'], shape(e['left'], bindings), shape(e['right'], bindings))
            if e.tag == 'index':
                return ('idx', shape(e['base'], bindings), shape(e['key'], bindings))
            return ('unsupported', e.tag)
        sourcebindings = {key: 'k', params[0].get('binding'): 'constants', frame: 'frame', slots: 'slots', threshold.get('binding'): 'threshold'}
        constkey = unparen(cv['key'])
        if constkey.tag != 'binary' or constkey['op'] != '-' or unparen(constkey['left']).get('binding') != key:
            continue
        decrement = unparen(constkey['right'])
        if decrement.tag != 'var':
            continue
        found = False
        for d in f['body']:
            if d.tag != 'local':
                continue
            for name, value in zip(d['names'], d['values']):
                value = unparen(value)
                if name.get('binding') == decrement.get('binding') and value.tag == 'binary' and (value['op'] == '-') and (unparen(value['left']).get('binding') == threshold.get('binding')) and (model.evaluate(value['right'], {}) == 1):
                    found = True
        if not found:
            continue
        expectedrv = ef['body'][0]['other'][0]['values'][0]
        if shape(rv, sourcebindings) != shape(expectedrv, {'g:frame': 'frame', 'g:slots': 'slots', ef['params'][0].get('binding'): 'k'}):
            continue
        from constantvalues import datamodel
        scalar = datamodel(tree)
        from staticpasses import builtin2
        for d in f['body']:
            if d.tag != 'local':
                continue
            for name, value in zip(d['names'], d['values']):
                if name.get('binding') != threshold.get('binding'):
                    continue
                value = unparen(value)
                if value.tag != 'call' or unparen(value['func']).tag != 'var':
                    continue
                fb = unparen(value['func']).get('binding')
                defs = scalar.defs.get(fb, [])
                if not defs:
                    continue
                try:
                    initial = scalar.evaluate(defs[0], {})
                except programerror:
                    continue
                if initial != builtin2('bit32.band'):
                    continue
                valid = True
                for later in defs[1:]:
                    later = unparen(later)
                    if later.tag != 'binary' or later['op'] != 'or' or unparen(later['left']).tag != 'var' or (unparen(later['left']).get('binding') != fb):
                        valid = False
                        break
                if valid:
                    scalar.roots[fb] = initial
        try:
            v = scalar.evaluate(threshold, {})
        except programerror:
            continue
        if type(v) != int or v != 256:
            continue
        rks.append(s['name'].get('binding'))
    if len(rks) != 1:
        raise programerror('source RK accessor unresolved')
    env[rks[0]] = registerorconstant(256)
    caches = set()
    for handler in decoder.handlers.values():
        localfunctions = {s['name'].get('binding') for s in walk(handler['body']) if s.tag == 'localfunc'}
        localfunctions |= {t.get('binding') for s in walk(handler['body']) if s.tag in ('assign', 'local') for t, v in zip(s.get('targets', s.get('names', [])), s['values']) if t.tag == 'var' and unparen(v).tag == 'function'}
        for s in walk(handler['body']):
            if s.tag != 'assign':
                continue
            for target, value in zip(s['targets'], s['values']):
                target = unparen(target)
                value = unparen(value)
                if target.tag == 'index' and unparen(target['base']).tag == 'var' and (unparen(target['key']).tag == 'var') and (unparen(target['key']).get('binding') in localfunctions) and (value.tag == 'var') and (value.get('binding') in localfunctions):
                    caches.add(unparen(target['base']).get('binding'))
    for cache in caches:
        env[cache] = unboxedcache()
    for s in f['body']:
        if s.tag != 'localfunc':
            continue
        h = s['func']
        hb = h['body']
        if len(h['params']) != 1 or len(hb) != 2 or hb[0].tag != 'local' or (len(hb[0]['names']) != len(hb[0]['values'])) or (len(hb[0]['names']) != 1) or (hb[1].tag != 'if'):
            continue
        guard = hb[1]
        value = unparen(hb[0]['values'][0])
        if value.tag != 'index' or unparen(value['base']).tag != 'var' or unparen(value['base']).get('binding') != frame or (model.evaluate(value['key'], {}) != -2):
            continue
        if len(guard['arms']) != 1 or guard['other']:
            continue
        cond = unparen(guard['arms'][0][0])
        if cond.tag == 'var' and cond.get('binding') == hb[0]['names'][0].get('binding'):
            env[s['name'].get('binding')] = marker('empty_frame_close')
    from staticpasses import namespace2
    from constantvalues import datamodel
    packmodel = datamodel(tree)
    for binding, defs in packmodel.defs.items():
        if len(defs) != 2:
            continue
        first = unparen(defs[0])
        second = unparen(defs[1])
        if first.tag != 'index' or model.evaluate(first['key'], {}) != b'pack':
            continue
        try:
            base = packmodel.evaluate(first['base'], {})
        except programerror:
            continue
        if base != namespace2('table'):
            continue
        if second.tag != 'binary' or second['op'] != 'or' or unparen(second['left']).tag != 'var' or (unparen(second['left']).get('binding') != binding):
            continue
        fallback = unparen(second['right'])
        if fallback.tag != 'function' or fallback['params'] or (not fallback['variadic']) or (len(fallback['body']) != 1):
            continue
        ret = fallback['body'][0]
        if ret.tag != 'return' or len(ret['values']) != 1:
            continue
        table = unparen(ret['values'][0])
        if table.tag != 'table' or len(table['fields']) != 2:
            continue
        (key, count), (sequence, item) = table['fields']
        count = unparen(count)
        item = unparen(item)
        if model.evaluate(key, {}) != b'n' or sequence is not None or item.tag != 'vararg' or (count.tag != 'call') or (len(count['args']) != 2) or (model.evaluate(count['args'][0], {}) != b'#') or (unparen(count['args'][1]).tag != 'vararg'):
            continue
        try:
            select = packmodel.evaluate(count['func'], {})
        except programerror:
            continue
        if select == builtin2('select'):
            env[binding] = marker('pack_native_results')
    from rangelift import discoverfixedranges, discoverframeviews
    env.update(discoverfixedranges(packmodel))
    env.update(discoverframeviews(decoder, env, packmodel))
    return env

def lowerlineartemplate(tree, decoder, program, constants, *, roles=None, sourcemodel=None):
    proto = program['prototype']
    fm = proto['function_metadata']
    if proto['children'] or fm[2]:
        raise programerror('nested closures/varargs require further lifting')
    if program['unresolved_edges']:
        raise programerror('prototype graph has unresolved edges')
    env = dict(sourceroles(decoder, tree) if roles is None else roles)
    lifter = templatelifter(tree, program, {i: c for bs in constants.values() for i, c in bs.items()}, sourcemodel=sourcemodel)
    lifter.abi = decoder.abi
    program = dict(program)
    program['callback_manifest'] = decoder.manifest
    lifter.program = program
    for param, value in zip(decoder.function['params'], (constants2(), None, tablevalue({}), captures2(), fm[0], fm[1], False, globals2())):
        env[param.get('binding')] = value
    packedaliases = [s['names'][0].get('binding') for s in decoder.function['body'] if s.tag == 'local' and len(s['names']) == len(s['values']) == 1 and (unparen(s['values'][0]).tag == 'var') and (unparen(s['values'][0]).get('binding') == decoder.function['params'][2].get('binding'))]
    if len(packedaliases) != 1:
        raise programerror('native versus packed invocation mode unresolved')
    env[packedaliases[0]] = None
    prefix = [n('assign', targets=[lifter.reg(i)], values=[lifter.arg(i)]) for i in range(1, fm[0] + 1)]
    loaders = [s for s in decoder.function['body'] if s.tag == 'assign' and len(s['targets']) == 13 and (len(s['values']) == 1)]
    if len(loaders) != 1:
        raise programerror('source initialization tuple unresolved')
    env[loaders[0]['targets'][10].get('binding')] = marker('cleanup')
    env[loaders[0]['targets'][12].get('binding')] = None
    for s in decoder.function['body']:
        if s.tag == 'local':
            if not s['values']:
                for k in s['names']:
                    env.setdefault(k.get('binding'), None)
            if len(s['names']) == len(s['values']):
                vals = [model2([], {}).evaluate(v, {}) for v in s['values']]
                for k, v in zip(s['names'], vals):
                    if v is not unknown2 and (v is None or type(v) in (bool, int, float, bytes)):
                        env.setdefault(k.get('binding'), v)
    blocks = {b['pc']: b for b in program['decoded_blocks']}
    edges = {}
    for e in program['recovered_edges']:
        edges.setdefault(e['from'], set()).add(e['to'])
    pc = 1
    visited = set()
    while pc not in visited:
        if pc not in blocks:
            raise programerror('linear path reached an undecoded block')
        visited.add(pc)
        b = blocks[pc]
        op = b['instructions'][0]['opcode']
        lifter.currentblock = b
        lifter.constants = constants[pc]
        env[decoder.abi['cursor']] = pc + 4
        env[decoder.abi['origin']] = pc
        for key, value in zip(decoder.abi['read']['targets'], (op, *b['word_values'][1:4], marker('callback'), 0, False, 0)):
            env[key.get('binding')] = value
        try:
            lifter.block(decoder.handlers[op]['body'], env)
        except programerror as error:
            raise programerror('pc ' + str(pc) + ' opcode ' + str(op) + ': ' + str(error)) from error
        if lifter.terminated:
            declarations = [n('local', names=[lifter.reg(i) for i in sorted(lifter.registersused)], values=[])] if lifter.registersused else []
            return {'body': declarations + prefix + lifter.output, 'argument_count': fm[0], 'capture_indices': sorted(lifter.capturesused), 'capture_names': {i: lifter.capturename(i)['name'] for i in sorted(lifter.capturesused)}, 'argument_names': [lifter.arg(i)['name'] for i in range(1, fm[0] + 1)], 'helper_bindings': dict(lifter.helperbindings), 'visited_pcs': sorted(visited), 'standalone_program': False}
        nexts = edges.get(pc, set())
        target = env.get(decoder.abi['cursor'])
        if len(nexts) != 1 or (target is not None and target not in nexts):
            raise programerror('nonlinear prototype needs CFG structuring')
        pc = next(iter(nexts))
    raise programerror('linear prototype contains a backedge')
