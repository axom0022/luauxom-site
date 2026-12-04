from dataclasses import dataclass
import copy
import re
from luaast import parser2, binder2, node2, n, lit, var, walk, emit
from staticpasses import model2, tablevalue, builtin2, namespace2, unknown2, unparen, truth, rootbinding
from handlerir import opcodecatalog
from programdecode import programerror, extractprograms
from constantvalues import resolveconstants, datamodel

@dataclass
class expression2:
    node: node2
    captured: bool = False

@dataclass
class marker:
    kind: str

class globals2:
    pass

class constants2:
    pass

class logicalslots:
    pass

class unboxedcache:
    pass

class straightlinelifter(datamodel):

    def __init__(self, tree, program, constants):
        super().__init__(tree)
        self.program = program
        self.constants = constants
        self.output = []
        self.names = 0
        self.terminated = False
        self.reserved = {c['value'].decode('ascii') for c in constants.values() if isinstance(c['value'], bytes) and re.fullmatch(b'[A-Za-z_][A-Za-z_0-9]*', c['value'])}

    def capture(self, value):
        if not isinstance(value, expression2) or value.captured:
            return value
        self.names += 1
        while 'value_' + str(self.names) in self.reserved:
            self.names += 1
        name = var('value_' + str(self.names))
        self.output.append(n('local', names=[name], values=[value.node]))
        return expression2(name, True)

    def ast(self, value):
        if isinstance(value, expression2):
            return value.node
        if value is None or type(value) in (bool, int, float, bytes):
            return lit(value)
        raise programerror('unresolved value reached recovered source')

    def evaluate(self, e, env):
        self.tick()
        e = unparen(e)
        if e.tag == 'var':
            if e.get('binding') in env:
                return env[e.get('binding')]
            value = datamodel.evaluate(self, e, {})
            return value if isinstance(value, (builtin2, namespace2)) else unknown2
        if e.tag == 'index':
            base = self.require(e['base'], env)
            key = self.require(e['key'], env)
            if isinstance(base, globals2):
                if not isinstance(key, bytes) or not re.fullmatch(b'[A-Za-z_][A-Za-z_0-9]*', key):
                    raise programerror('unsupported non-identifier global name')
                name = key.decode('ascii')
                if name in {'and', 'break', 'do', 'else', 'elseif', 'end', 'false', 'for', 'function', 'if', 'in', 'local', 'nil', 'not', 'or', 'repeat', 'return', 'then', 'true', 'until', 'while', 'continue'}:
                    raise programerror('global name is reserved')
                return expression2(var(name))
            if isinstance(base, constants2):
                stride = self.program['prototype']['instruction_codec_parameters'][3]
                if not isinstance(key, int) or (key - 1) % stride:
                    raise programerror(f'unresolved constant-reference bias: {key}, stride={stride}')
                i = (key - 1) // stride
                if i not in self.constants:
                    raise programerror('constant reference not decoded')
                return self.constants[i]['value']
            if isinstance(base, expression2):
                return expression2(n('index', base=base.node, key=self.ast(key)))
            if isinstance(base, unboxedcache):
                return None
            if isinstance(base, logicalslots):
                return key
            if isinstance(base, tablevalue):
                return base.values.get(key)
            raise programerror('unsupported indexed handler value')
        if e.tag == 'call':
            f = self.require(e['func'], env)
            args = [self.require(x, env) for x in e['args']]
            if isinstance(f, marker):
                if f.kind == 'callback':
                    if len(args) not in (2, 3):
                        raise programerror('unrecognized callback argument layout')
                    slot = args[1]
                    block = getattr(self, 'currentblock', self.program['decoded_blocks'][0])
                    op = block['instructions'][0]['opcode']
                    manifest = self.program['callback_manifest'][op]
                    indices = manifest['slots'].get(slot)
                    if indices is None:
                        raise programerror('callback slot is not in authenticated manifest')
                    if indices == [-3]:
                        from branchrules import branchtarget, brancherror
                        if len(args) != 3 or not isinstance(args[2], tablevalue) or op not in self.branchrules:
                            raise programerror('branch callback arguments unresolved')
                        try:
                            target = branchtarget(self.branchrules[op], block['pc'], args[2])
                        except brancherror as error:
                            raise programerror(str(error)) from error
                        args[2].values[1] = None
                        args[2].values[2] = None
                        args[2].values[3] = target
                        return 0
                    if indices == [-1]:
                        if len(args) != 3 or type(args[2]) != int or (not 0 <= args[2] <= len(block['instructions']) * 4) or (args[2] % 4 == 1):
                            raise programerror('invalid dynamic callback word')
                        i = args[2]
                        return tablevalue({1: True if i == 0 else block['word_values'][i - 1] + manifest['auxiliary_bias']})
                    if not indices:
                        values = [True] + [x + manifest['operand_bias'] for x in block['word_values'][1:4]]
                    else:
                        if not all((0 < i <= len(block['instructions']) * 4 and i % 4 != 1 for i in indices)):
                            raise programerror('invalid callback word request')
                        values = [block['word_values'][i - 1] + manifest['auxiliary_bias'] for i in indices]
                    return tablevalue(dict(enumerate(values, 1)))
                if f.kind == 'symbolic_invoke':
                    if not args or not isinstance(args[0], expression2):
                        raise programerror('boxed invocation target unresolved')
                    return expression2(n('call', func=args[0].node, args=[self.ast(a) for a in args[1:]]))
                if f.kind == 'constant_function':
                    if len(args) != 1:
                        raise programerror('constant accessor arity')
                    stride = self.program['prototype']['instruction_codec_parameters'][3]
                    key = args[0]
                    if type(key) != int or (key - 1) % stride:
                        raise programerror('constant accessor reference bias unresolved')
                    i = (key - 1) // stride
                    if i not in self.constants:
                        raise programerror('constant accessor index unresolved')
                    return self.constants[i]['value']
                if f.kind == 'register_cell':
                    if len(args) != 1 or type(args[0]) != int or (not 0 <= args[0] <= 4096):
                        raise programerror('register-cell index unresolved')
                    return self.registercells.setdefault(args[0], tablevalue({1: None}))
                if f.kind == 'word_reader':
                    if len(args) != 2 or args[0] != 0 or type(args[1]) != int or (not 1 <= args[1] <= len(self.currentblock['instructions']) * 4) or (args[1] % 4 == 1):
                        raise programerror('delegated operand-word request unresolved')
                    return self.currentblock['word_values'][args[1] - 1] + self.auxiliarybias
                if f.kind == 'cleanup':
                    return None
                raise programerror('unknown internal runtime operation')
            if isinstance(f, builtin2):
                value = self.builtin(f.name, args)
                if value is unknown2:
                    raise programerror('unresolved builtin handler operation')
                return value
            if isinstance(f, expression2):
                return expression2(n('call', func=f.node, args=[self.ast(x) for x in args]))
            raise programerror('unresolved handler call')
        if e.tag == 'unary' and isinstance(self.require(e['arg'], env), expression2):
            raise programerror('runtime-dependent unary operation needs expression lifting')
        if e.tag == 'binary':
            left = self.require(e['left'], env)
            if isinstance(left, expression2):
                raise programerror('runtime-dependent binary operation needs expression lifting')
            if e['op'] not in ('and', 'or') and isinstance(self.require(e['right'], env), expression2):
                raise programerror('runtime-dependent binary operation needs expression lifting')
        return model2.evaluate(self, e, env)

    def setvar(self, target, value, env):
        target = unparen(target)
        if target.tag == 'var':
            env[target.get('binding')] = self.capture(value)
        elif target.tag == 'index':
            base = self.require(target['base'], env)
            key = self.require(target['key'], env)
            if isinstance(base, tablevalue):
                base.values[key] = self.capture(value)
            elif isinstance(base, expression2):
                self.output.append(n('assign', targets=[n('index', base=base.node, key=self.ast(key))], values=[self.ast(value)]))
            else:
                raise programerror('unsupported handler write')
        else:
            raise programerror('unsupported handler assignment')

    def block(self, body, env):
        for s in body:
            self.tick()
            t = s.tag
            if t in ('local', 'assign'):
                if len(s['values']) != len(s.get('names', s.get('targets', []))) and s['values']:
                    raise programerror('unsupported handler multiple-result assignment')
                values = [self.require(v, env) for v in s['values']]
                targets = []
                for k in s.get('names', s.get('targets', [])):
                    k = unparen(k)
                    if k.tag == 'index':
                        targets.append((self.require(k['base'], env), self.require(k['key'], env)))
                    else:
                        targets.append(k)
                for i, target in enumerate(targets):
                    value = values[i] if i < len(values) else None
                    if isinstance(target, tuple):
                        base, key = target
                        if isinstance(base, tablevalue):
                            base.values[key] = self.capture(value)
                        elif isinstance(base, expression2):
                            self.output.append(n('assign', targets=[n('index', base=base.node, key=self.ast(key))], values=[self.ast(value)]))
                        else:
                            raise programerror('unsupported handler indexed assignment')
                    else:
                        self.setvar(target, value, env)
            elif t == 'if':
                chosen = s['other']
                for cond, branch in s['arms']:
                    v = self.require(cond, env)
                    if isinstance(v, expression2):
                        raise programerror('runtime-dependent handler branch requires CFG structuring')
                    if truth(v):
                        chosen = branch
                        break
                found, value = self.block(chosen, env)
                if found:
                    return (found, value)
            elif t == 'do':
                found, value = self.block(s['body'], env)
                if found:
                    return (found, value)
            elif t == 'fornum':
                found, value = datamodel.block(self, [s], env)
                if found:
                    return (found, value)
            elif t == 'callstat':
                value = self.require(s['expr'], env)
                if isinstance(value, expression2):
                    self.output.append(n('callstat', expr=value.node))
            elif t == 'return':
                self.output.append(n('return', values=[self.ast(self.require(x, env)) for x in s['values']]))
                self.terminated = True
                return (True, None)
            else:
                raise programerror('unsupported handler control flow ' + t)
        return (False, None)

def canonical(e, model, arg, seed, locals2):
    e = unparen(e)
    if e.tag == 'var':
        b = e.get('binding')
        if b == arg:
            return ('var', 'index')
        if b == seed:
            return ('var', 'seed')
        if b in locals2:
            return canonical(locals2[b], model, arg, seed, locals2)
        value = model.evaluate(e, {})
        if isinstance(value, builtin2):
            return ('builtin', value.name)
        raise programerror('unknown register permutation variable')
    if e.tag == 'lit':
        return ('lit', e['value'])
    if e.tag == 'binary':
        return ('binary', e['op'], canonical(e['left'], model, arg, seed, locals2), canonical(e['right'], model, arg, seed, locals2))
    if e.tag == 'call':
        return ('call', canonical(e['func'], model, arg, seed, locals2), tuple((canonical(a, model, arg, seed, locals2) for a in e['args'])))
    raise programerror('unsupported register permutation expression')

def proveregisterpermutation(function, tree):
    model = datamodel(tree)
    arg = 'g:index'
    seed = 'g:seed'
    floor = 'g:floor'
    model.roots[floor] = builtin2('math.floor')
    signatures = {}
    for base in range(1, 16, 2):
        expected = parser2('return floor((index-1)/16)*16+(((index-1)*(' + str(base) + '+2*(seed%8))+seed)%16)+1').parse()
        binder2().block(expected)
        signatures[canonical(expected[0]['values'][0], model, arg, seed, {})] = base
    permutations = []
    for f in walk(function['body']):
        if f.tag != 'function' or len(f['params']) != 1 or len(f['body']) != 2:
            continue
        a, b = f['body']
        if a.tag != 'local' or len(a['names']) != 1 or len(a['values']) != 1 or (b.tag != 'return') or (len(b['values']) != 1):
            continue
        locals2 = {a['names'][0].get('binding'): a['values'][0]}
        param = f['params'][0].get('binding')
        unknown = {x.get('binding') for x in walk(b['values'][0]) if x.tag == 'var' and x.get('binding') not in (param, *locals2) and (model.evaluate(x, {}) is unknown2)}
        if len(unknown) != 1:
            continue
        try:
            signature = canonical(b['values'][0], model, param, next(iter(unknown)), locals2)
            if signature in signatures:
                permutations.append({'function': f, 'odd_base': signatures[signature], 'width': 16})
        except programerror:
            pass
    if len(permutations) != 1:
        raise programerror('register permutation was not proven')
    return permutations[0]

def registerslots(function, tree, includetables=False):
    proof = proveregisterpermutation(function, tree)
    permutation = proof['function']
    bindings = set()
    for s in walk(function['body']):
        if s.tag == 'localfunc' and s['func'] is permutation:
            bindings.add(s['name'].get('binding'))
        if s.tag in ('assign', 'local'):
            for k, v in zip(s.get('targets', s.get('names', [])), s['values']):
                if unparen(v) is permutation:
                    bindings.add(k.get('binding'))
    slotenv = {}
    for s in walk(function['body']):
        if s.tag != 'local' or len(s['names']) < 4 or len(s['names']) != len(s['values']):
            continue
        vals = [unparen(x) for x in s['values']]
        if not all((x.tag == 'index' and unparen(x['base']).tag == 'var' and (unparen(x['key']).tag == 'lit') and (type(unparen(x['key'])['value']) == int) for x in vals)):
            continue
        base = unparen(vals[0]['base']).get('binding')
        if not all((unparen(x['base']).get('binding') == base for x in vals)):
            continue
        declaration = next((d for d in walk(function['body']) if d.tag == 'if' and any((c.tag == 'call' and unparen(c['func']).tag == 'var' and (unparen(c['func']).get('binding') in bindings) for c in walk(d)))), None)
        if declaration is None or not any((x.tag == 'assign' and any((rootbinding(t) == base for t in x['targets'])) for x in walk(declaration))):
            continue
        if includetables:
            slotenv[base] = logicalslots()
        for k, v in zip(s['names'], vals):
            slotenv[k.get('binding')] = unparen(v['key'])['value']
    if not slotenv:
        raise programerror('logical register slots not identified')
    return slotenv

def recoverstraightline(tree, program):
    if len(program['prototype']['blocks']) != 1 or len(program['decoded_blocks']) != 1 or program['undecoded_block_pcs'] or program['unresolved_edges']:
        raise programerror('program needs multi-block control-flow recovery')
    if program['prototype']['blocks'][0]['metadata'][1] != 0:
        raise programerror('terminal block has successors')
    if program['prototype']['children'] or program['prototype']['function_metadata'][0] != 0:
        raise programerror('closures or arguments require additional lifting')
    block = program['decoded_blocks'][0]
    opcode = block['instructions'][0]['opcode']
    constants = resolveconstants(tree, program)[block['pc']]
    catalog = opcodecatalog(tree)
    choices = []
    for vm in catalog:
        for handler in vm['handlers']:
            if handler['opcode'] == opcode:
                choices.append((vm, handler))
    if len(choices) != 1:
        raise programerror('ambiguous interpreter handler')
    vm, handler = choices[0]
    functions = [f for f in walk(tree) if f.tag == 'function' and len(f['params']) == 8 and any((x.tag == 'var' and x.get('binding') == vm['selector_binding'] for x in walk(f['body'])))]
    if len(functions) != 1:
        raise programerror('interpreter calling convention not recognized')
    f = functions[0]
    env = registerslots(f, tree)
    lifter = straightlinelifter(tree, program, constants)
    env[f['params'][0].get('binding')] = constants2()
    env[f['params'][7].get('binding')] = globals2()
    loaders = [s for s in walk(f['body']) if s.tag == 'assign' and len(s['targets']) == 13 and (len(s['values']) == 1)]
    reads = [s for s in f['body'] if s.tag == 'assign' and len(s['targets']) == 8 and (len(s['values']) == 1)]
    if len(loaders) != 1 or len(reads) != 1:
        raise programerror('VM initialization tuples not recognized')
    env[loaders[0]['targets'][10].get('binding')] = marker('cleanup')
    env[loaders[0]['targets'][12].get('binding')] = None
    values = [opcode, *block['word_values'][1:4], marker('callback'), 0, False, 0]
    for k, v in zip(reads[0]['targets'], values):
        env[k.get('binding')] = v
    for s in f['body']:
        if s.tag == 'local' and (not s['values']):
            for k in s['names']:
                env.setdefault(k.get('binding'), None)
        if s.tag == 'local' and len(s['names']) == 2 and (len(s['values']) == 2):
            if all((unparen(v).tag == 'lit' and unparen(v)['value'] == 0 for v in s['values'])):
                for k in s['names']:
                    env[k.get('binding')] = 0
        if s.tag == 'local' and len(s['names']) == 1 and (len(s['values']) == 1):
            value = unparen(s['values'][0])
            if value.tag == 'call' and len(value['args']) == 1:
                a = unparen(value['args'][0])
                if a.tag == 'binary' and a['op'] == '+' and (unparen(a['left']).tag == 'var') and (unparen(a['left']).get('binding') == f['params'][5].get('binding')) and (unparen(a['right']).tag == 'lit') and (unparen(a['right'])['value'] == 16):
                    env[s['names'][0].get('binding')] = tablevalue({})
    for k, v in zip(reads[0]['targets'], values):
        env[k.get('binding')] = v
    lifter.block(handler['body'], env)
    if not lifter.terminated:
        raise programerror('handler did not terminate the protected program')
    return readablesource(lifter.output)

def readablesource(body):
    from collections import Counter as counter2
    from luaast import expr as fallback
    body = copy.deepcopy(body)

    def varname(e):
        return e['name'] if isinstance(e, node2) and e.tag == 'var' else None

    def methods(e):
        if not isinstance(e, node2):
            return
        for v in e.d.values():
            if isinstance(v, node2):
                methods(v)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, node2):
                        methods(x)
        if e.tag == 'call' and e['func'].tag == 'index' and e['args']:
            base = e['func']['base']
            key = e['func']['key']
            first = e['args'][0]
            if varname(base) and varname(base) == varname(first) and (key.tag == 'lit') and isinstance(key['value'], bytes) and re.fullmatch(b'[A-Za-z_][A-Za-z_0-9]*', key['value']):
                e.tag = 'method'
                e.d = {'base': base, 'name': key['value'].decode('ascii'), 'args': e['args'][1:]}

    def firstevaluated(e, name):
        if e.tag == 'var':
            return e['name'] == name
        if e.tag == 'index':
            return firstevaluated(e['base'], name)
        if e.tag == 'call':
            return firstevaluated(e['func'], name)
        if e.tag == 'method':
            return firstevaluated(e['base'], name)
        return False

    def substitute(e, name, value):
        if e.tag == 'var' and e['name'] == name:
            e.tag = value.tag
            e.d = copy.deepcopy(value.d)
            return
        for v in e.d.values():
            if isinstance(v, node2):
                substitute(v, name, value)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, node2):
                        substitute(x, name, value)
    changed = True
    while changed:
        for s in body:
            methods(s)
        changed = False
        counts = counter2((x['name'] for s in body for x in walk(s.get('values', []) if s.tag == 'local' else s) if x.tag == 'var'))
        for i in range(len(body) - 1):
            a, b = body[i:i + 2]
            if a.tag != 'local' or len(a['names']) != len(a['values']) or len(a['names']) != 1:
                continue
            if b.tag == 'local' and len(b['values']) == 1:
                destination = b['values'][0]
            elif b.tag == 'callstat':
                destination = b['expr']
            else:
                continue
            name = a['names'][0]['name']
            if counts[name] == 1 and firstevaluated(destination, name):
                substitute(destination, name, a['values'][0])
                body.pop(i)
                changed = True
                break

    def pretty(e):
        if e.tag == 'index':
            key = e['key']
            if key.tag == 'lit' and isinstance(key['value'], bytes) and re.fullmatch(b'[A-Za-z_][A-Za-z_0-9]*', key['value']):
                return pretty(e['base']) + '.' + key['value'].decode('ascii')
            return pretty(e['base']) + '[' + pretty(key) + ']'
        if e.tag == 'call':
            return pretty(e['func']) + '(' + ', '.join((pretty(a) for a in e['args'])) + ')'
        if e.tag == 'method':
            return pretty(e['base']) + ':' + e['name'] + '(' + ', '.join((pretty(a) for a in e['args'])) + ')'
        return fallback(e)
    used = {x['name'] for s in body for x in walk(s) if x.tag == 'var'}
    renames = {}
    for s in body:
        if s.tag != 'local' or len(s['names']) != 1 or len(s['values']) != 1:
            continue
        e = s['values'][0]
        candidate = None
        if e.tag in ('call', 'method') and e['args'] and (e['args'][0].tag == 'lit') and isinstance(e['args'][0]['value'], bytes):
            text = e['args'][0]['value']
            if re.fullmatch(b'[A-Za-z][A-Za-z_0-9]*', text):
                candidate = text[:1].lower().decode('ascii') + text[1:].decode('ascii')
        if candidate and candidate not in used and (candidate not in {'local', 'return', 'end', 'function', 'nil', 'false', 'true', 'repeat', 'until', 'if', 'then', 'else', 'elseif', 'do', 'while', 'for', 'in', 'and', 'or', 'not', 'break', 'continue'}):
            renames[s['names'][0]['name']] = candidate
            used.add(candidate)
    for s in body:
        for e in walk(s):
            if e.tag == 'var' and e['name'] in renames:
                e.d['name'] = renames[e['name']]
    lines = []
    for s in body:
        if s.tag == 'local':
            lines.append('local ' + ', '.join((pretty(x) for x in s['names'])) + ' = ' + ', '.join((pretty(v) for v in s['values'])))
        elif s.tag == 'assign':
            lines.append(', '.join((pretty(x) for x in s['targets'])) + ' = ' + ', '.join((pretty(v) for v in s['values'])))
        elif s.tag == 'return':
            lines.append('return' + (' ' + ', '.join((pretty(x) for x in s['values'])) if s['values'] else ''))
        elif s.tag == 'callstat':
            lines.append(pretty(s['expr']))
        else:
            raise programerror('unsupported readable-source statement')
    source = '\n'.join(lines) + '\n'
    parser2(source).parse()
    return source
