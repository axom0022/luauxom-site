from dataclasses import dataclass
from collections import Counter as counter2, defaultdict
import copy
import math
from luaast import node2, n, lit, walk, expr, emit, binder2
unknown2 = object()

@dataclass(frozen=True)
class builtin2:
    name: str

@dataclass(frozen=True)
class namespace2:
    name: str

@dataclass
class tablevalue:
    values: dict

@dataclass
class alias2:
    target: node2

def unparen(e):
    while e.tag == 'paren':
        e = e['expr']
    return e

def scalar(v):
    return v is None or isinstance(v, (bool, int, float, bytes))

def number(v):
    return isinstance(v, (int, float)) and (not isinstance(v, bool))

def truth(v):
    return v is not None and v is not False

def same(a, b):
    if a is unknown2 or b is unknown2:
        return a is b
    if number(a) and number(b):
        return a == b
    return type(a) == type(b) and a == b

def merge(envs):
    if not envs:
        return {}
    return {k: v for k, v in envs[0].items() if scalar(v) and all((k in e and same(v, e[k]) for e in envs[1:]))}

def rootbinding(e):
    e = unparen(e)
    while e.tag == 'index':
        e = unparen(e['base'])
    return e.get('binding') if e.tag == 'var' else None

def writesin(body):
    out = set()
    for s in walk(body):
        if s.tag in ('local', 'assign'):
            out.update((rootbinding(x) for x in s.get('names', s.get('targets', [])) if rootbinding(x)))
        elif s.tag == 'localfunc':
            out.add(s['name'].get('binding'))
        elif s.tag == 'compound' and rootbinding(s['target']):
            out.add(rootbinding(s['target']))
        elif s.tag == 'fornum':
            out.add(s['name'].get('binding'))
        elif s.tag == 'forin':
            out.update((x.get('binding') for x in s['names']))
    return out

class model2:

    def __init__(self, tree, writes):
        self.writes = writes
        self.roots = {}
        self.aliases = {}
        self.steps = 0
        keys = defaultdict(set)
        for e in walk(tree):
            if e.tag == 'index':
                base = unparen(e['base'])
                key = unparen(e['key'])
                if base.tag == 'var' and key.tag == 'lit' and isinstance(key['value'], bytes):
                    keys[base.get('binding')].add(key['value'])
        envkeys = {b'math', b'string', b'table', b'type', b'pcall', b'getfenv', b'_ENV', b'_G', b'select', b'error'}
        for binding, names in keys.items():
            if len(names & envkeys) >= 4:
                self.roots[binding] = namespace2('env')
        for s in walk(tree):
            if s.tag in ('assign', 'local'):
                targets = s.get('targets', s.get('names', []))
                for target, value in zip(targets, s['values']):
                    value = unparen(value)
                    if target.tag == 'var' and value.tag == 'table':
                        names = {unparen(k)['value'] for k, v in value['fields'] if k is not None and unparen(k).tag == 'lit'}
                        if {b'bxor', b'band'}.issubset(names):
                            self.roots[target.get('binding')] = namespace2('bit32')
        self.assumptions = ['Standard Lua/Luau math, string and bit32 semantics are modeled for structurally identified environment/bit-table bindings.', 'Generated source is an analysis artifact; custom or monkey-patched libraries are not modeled.']

    def path(self, e):
        e = unparen(e)
        if e.tag == 'var':
            return self.roots.get(e.get('binding'), unknown2)
        return unknown2

    def evaluate(self, e, env):
        self.steps += 1
        if self.steps > 10000000:
            return unknown2
        e = unparen(e)
        t = e.tag
        try:
            if t == 'lit':
                return e['value']
            if t == 'var':
                value = env.get(e.get('binding'), self.roots.get(e.get('binding'), unknown2))
                if isinstance(value, alias2):
                    return self.evaluate(value.target, env)
                return value
            if t == 'unary':
                a = self.evaluate(e['arg'], env)
                if a is unknown2:
                    return unknown2
                if e['op'] == 'not':
                    return not truth(a)
                if e['op'] == '-' and number(a):
                    return -a
                if e['op'] == '#' and isinstance(a, bytes):
                    return len(a)
                if e['op'] == '#' and isinstance(a, tablevalue):
                    i = 0
                    while i + 1 in a.values:
                        i += 1
                    return i
                return unknown2
            if t == 'binary':
                a = self.evaluate(e['left'], env)
                op = e['op']
                if a is unknown2:
                    return unknown2
                if op == 'and':
                    return self.evaluate(e['right'], env) if truth(a) else a
                if op == 'or':
                    return a if truth(a) else self.evaluate(e['right'], env)
                b = self.evaluate(e['right'], env)
                if b is unknown2:
                    return unknown2
                if op in ('==', '~='):
                    if not scalar(a) or not scalar(b):
                        return unknown2
                    return same(a, b) if op == '==' else not same(a, b)
                if op in ('<', '>', '<=', '>='):
                    if not (number(a) and number(b) or (isinstance(a, bytes) and isinstance(b, bytes))):
                        return unknown2
                    return {'<': lambda: a < b, '>': lambda: a > b, '<=': lambda: a <= b, '>=': lambda: a >= b}[op]()
                if op == '..':
                    if isinstance(a, bytes) and isinstance(b, bytes) and (len(a) + len(b) <= 1000000):
                        return a + b
                    return unknown2
                if not number(a) or not number(b):
                    return unknown2
                if op == '^' and (abs(b) > 64 or abs(a) > 2 ** 32):
                    return unknown2
                if op in ('/', '//', '%') and b == 0:
                    return unknown2
                value = {'+': lambda: a + b, '-': lambda: a - b, '*': lambda: a * b, '/': lambda: a / b, '//': lambda: math.floor(a / b), '%': lambda: a % b, '^': lambda: a ** b}[op]()
                return value if number(value) and math.isfinite(value) and (abs(value) <= 2 ** 53) else unknown2
            if t == 'index':
                base = self.evaluate(e['base'], env)
                key = self.evaluate(e['key'], env)
                if key is unknown2:
                    return unknown2
                if isinstance(base, tablevalue):
                    return base.values.get(key, None)
                if isinstance(base, bytes) and isinstance(key, bytes):
                    return builtin2('string.' + key.decode()) if key in (b'char', b'byte', b'sub', b'len', b'reverse', b'rep') else unknown2
                if isinstance(base, namespace2) and isinstance(key, bytes):
                    key = key.decode()
                    if base.name == 'env':
                        if key in ('math', 'string', 'table', 'bit32', 'bit'):
                            return namespace2('bit32' if key == 'bit' else key)
                        if key in ('_ENV', '_G'):
                            return namespace2('env')
                        if key in ('type', 'typeof', 'getfenv', 'getgenv', 'tonumber', 'tostring', 'select', 'unpack'):
                            return builtin2(key)
                    elif base.name in ('math', 'string', 'bit32'):
                        return builtin2(base.name + '.' + key)
                return unknown2
            if t == 'table':
                values = {}
                idx = 1
                for key, value in e['fields']:
                    k = self.evaluate(key, env) if key is not None else idx
                    if key is None:
                        idx += 1
                    val = self.evaluate(value, env)
                    if k is unknown2 or val is unknown2 or (not scalar(k)):
                        return unknown2
                    values[k] = val
                return tablevalue(values)
            if t == 'call':
                f = unparen(e['func'])
                if f.tag == 'function':
                    names = {x['value'] for x in walk(f) if x.tag == 'lit' and isinstance(x['value'], bytes)}
                    globals3 = {x['name'] for x in walk(f) if x.tag == 'var' and x.get('binding', '').startswith('g:')}
                    if {b'getfenv', b'_ENV', b'_G'}.issubset(names) or {'getfenv', '_ENV', '_G'}.issubset(globals3):
                        return namespace2('env')
                    return unknown2
                fn = self.evaluate(f, env)
                if not isinstance(fn, builtin2):
                    return unknown2
                args = [self.evaluate(a, env) for a in e['args']]
                if any((x is unknown2 for x in args)):
                    return unknown2
                return self.builtin(fn.name, args)
            return unknown2
        except (ArithmeticError, ValueError, TypeError, KeyError, OverflowError, UnicodeError):
            return unknown2

    def builtin(self, name, args):
        if name == 'type' and len(args) == 1:
            v = args[0]
            if isinstance(v, builtin2):
                return b'function'
            if isinstance(v, (tablevalue, namespace2)):
                return b'table'
            if v is None:
                return b'nil'
            if isinstance(v, bool):
                return b'boolean'
            if number(v):
                return b'number'
            if isinstance(v, bytes):
                return b'string'
        if name == 'tonumber' and 1 <= len(args) <= 2:
            if number(args[0]):
                return args[0]
            if isinstance(args[0], bytes):
                try:
                    return int(args[0], int(args[1]) if len(args) > 1 else 10)
                except ValueError:
                    try:
                        return float(args[0]) if len(args) == 1 else None
                    except ValueError:
                        return None
        if name in ('getfenv', 'getgenv') and (not args):
            return namespace2('env')
        if name.startswith('math.') and all((number(x) for x in args)):
            f = {'floor': math.floor, 'ceil': math.ceil, 'abs': abs, 'min': min, 'max': max, 'sqrt': math.sqrt, 'fmod': math.fmod, 'ldexp': math.ldexp}.get(name[5:])
            if f:
                value = f(*args)
                return value if math.isfinite(value) and abs(value) <= 2 ** 53 else unknown2
        if name.startswith('bit32.') and all((number(x) and int(x) == x for x in args)):
            a = [int(x) & 4294967295 for x in args]
            op = name[6:]
            mask = 4294967295
            if op in ('bxor', 'band', 'bor'):
                value = mask if op == 'band' else 0
                for v in a:
                    value = value ^ v if op == 'bxor' else value & v if op == 'band' else value | v
                return value
            if op == 'bnot' and len(a) == 1:
                return ~a[0] & mask
            if op in ('lrotate', 'rrotate', 'lrot', 'rrot', 'rol', 'ror') and len(a) == 2:
                b = int(args[1]) % 32
                if op in ('rrotate', 'rrot', 'ror'):
                    b = -b % 32
                return (a[0] << b | a[0] >> (32 - b) % 32) & mask
            if op in ('lshift', 'rshift') and len(a) == 2:
                b = int(args[1])
                left = op == 'lshift'
                if b < 0:
                    b = -b
                    left = not left
                if b >= 32:
                    return 0
                return a[0] << b & mask if left else a[0] >> b
        if name == 'string.char' and all((number(x) and int(x) == x and (0 <= x <= 255) for x in args)):
            return bytes(map(int, args))
        if name == 'string.len' and len(args) == 1 and isinstance(args[0], bytes):
            return len(args[0])
        if name == 'string.reverse' and len(args) == 1 and isinstance(args[0], bytes):
            return args[0][::-1]
        if name == 'string.sub' and 2 <= len(args) <= 3 and isinstance(args[0], bytes):
            s = args[0]
            i = int(args[1])
            j = int(args[2]) if len(args) > 2 else -1
            i = i if i >= 0 else len(s) + i + 1
            j = j if j >= 0 else len(s) + j + 1
            return s[max(i, 1) - 1:min(j, len(s))] if max(i, 1) <= min(j, len(s)) else b''
        if name == 'string.byte' and len(args) in (1, 2) and isinstance(args[0], bytes):
            s = args[0]
            i = int(args[1]) if len(args) > 1 else 1
            i = i if i >= 0 else len(s) + i + 1
            return s[i - 1] if 1 <= i <= len(s) else None
        return unknown2

class passes2:

    def __init__(self, tree):
        self.binder = binder2().block(tree)
        byname = defaultdict(set)
        existing = {x['name'] for x in walk(tree) if x.tag == 'var'}
        for x in walk(tree):
            if x.tag == 'var' and x.get('binding', '').startswith('b'):
                byname[x['name']].add(x['binding'])
        self.renames = {}
        for name, bindings in byname.items():
            if len(bindings) < 2:
                continue
            for binding in sorted(bindings):
                candidate = name + '__volt_' + binding
                while candidate in existing:
                    candidate += '_'
                existing.add(candidate)
                self.renames[binding] = {'from': name, 'to': candidate}
        for x in walk(tree):
            if x.tag == 'var' and x.get('binding') in self.renames:
                x.d['original_name'] = x['name']
                x.d['name'] = self.renames[x['binding']]['to']
        self.model = model2(tree, self.binder.writes)
        self.stats = counter2()
        self.dispatchers = []
        if self.renames:
            self.stats['bindings_alpha_renamed'] = len(self.renames)

    def fold(self, e, env):
        t = e.tag
        if t == 'function':
            stable = {k: v for k, v in env.items() if self.binder.writes.get(k) == 1 and (not isinstance(v, tablevalue))}
            e.d['body'] = self.block(e['body'], stable)[0]
            return e
        if t == 'var':
            value = env.get(e.get('binding'), unknown2)
            if isinstance(value, alias2):
                self.stats['aliases_propagated'] += 1
                return copy.deepcopy(value.target)
        for k, value in list(e.d.items()):
            if isinstance(value, node2):
                e.d[k] = self.fold(value, env)
            elif isinstance(value, list):
                e.d[k] = [self.fold(x, env) if isinstance(x, node2) else tuple((self.fold(y, env) if isinstance(y, node2) else y for y in x)) if isinstance(x, tuple) else x for x in value]
        if t not in ('function', 'table', 'vararg'):
            value = self.model.evaluate(e, env)
            if scalar(value) and (not isinstance(value, float) or math.isfinite(value)) and (not isinstance(value, bytes) or len(value) <= 256):
                if e.tag != 'lit':
                    self.stats['constants_folded'] += 1
                return lit(value)
        return e

    def effectful(self, e, env):
        if e.tag == 'function':
            return False
        if e.tag == 'method':
            return True
        if e.tag == 'call':
            f = self.model.evaluate(e['func'], env)
            if not isinstance(f, builtin2):
                return True
            pure = {'type', 'typeof', 'tonumber', 'select', 'getfenv', 'getgenv', 'math.floor', 'math.ceil', 'math.abs', 'math.min', 'math.max', 'math.sqrt', 'math.fmod', 'math.ldexp', 'math.frexp', 'string.char', 'string.byte', 'string.sub', 'string.len', 'string.reverse', 'string.rep', 'bit32.bxor', 'bit32.band', 'bit32.bor', 'bit32.bnot', 'bit32.lshift', 'bit32.rshift', 'bit32.lrotate', 'bit32.rrotate'}
            if f.name not in pure:
                return True
        if e.tag == 'index':
            base = self.model.evaluate(e['base'], env)
            if not isinstance(base, (namespace2, tablevalue, bytes)):
                return True
        if e.tag in ('binary', 'unary') and e['op'] not in ('and', 'or', 'not') and (self.model.evaluate(e, env) is unknown2):
            return True
        for value in e.d.values():
            if isinstance(value, node2) and self.effectful(value, env):
                return True
            if isinstance(value, list):
                for item in value:
                    for child in item if isinstance(item, tuple) else (item,):
                        if isinstance(child, node2) and self.effectful(child, env):
                            return True
        return False

    def safeenv(self, env, expressions):
        if any((self.effectful(e, env) for e in expressions)):
            return {k: v for k, v in env.items() if self.binder.writes.get(k) == 1 and (not isinstance(v, tablevalue))}
        return env

    def assign(self, s, env, fold=True):
        values = s['values']
        targets = s.get('names', s.get('targets', []))
        safe = self.safeenv(env, values)
        if safe is not env:
            env.clear()
            env.update(safe)
        newvalues = [self.fold(x, env) for x in values] if fold else values
        vals = [self.model.evaluate(x, env) for x in newvalues]
        before = env.copy()
        for i, target in enumerate(targets):
            if target.tag != 'var':
                continue
            binding = target.get('binding')
            value = vals[i] if i < len(vals) else unknown2 if newvalues and newvalues[-1].tag in ('call', 'method', 'vararg') else None
            if isinstance(value, tablevalue):
                value = unknown2
            if value is unknown2 and i < len(newvalues):
                rhs = unparen(newvalues[i])
                if rhs.tag == 'var' and self.binder.writes.get(rhs.get('binding')) == 1 and rhs.get('binding', '').startswith('b'):
                    value = alias2(rhs)
            if value is unknown2:
                env.pop(binding, None)
            else:
                env[binding] = value
        s.d['values'] = newvalues
        for target in targets:
            if target.tag == 'index':
                binding = rootbinding(target)
                env.pop(binding, None)
                for k in list(env):
                    if isinstance(env[k], tablevalue):
                        env.pop(k, None)
                target.d['base'] = self.fold(target['base'], before)
                target.d['key'] = self.fold(target['key'], before)
        return s

    def block(self, body, env):
        env = env.copy()
        out = []
        for s in body:
            t = s.tag
            if t in ('local', 'assign'):
                self.assign(s, env)
                out.append(s)
            elif t == 'localfunc':
                s.d['func'] = self.fold(s['func'], env)
                env.pop(s['name'].get('binding'), None)
                out.append(s)
            elif t == 'compound':
                target = s['target']
                env = self.safeenv(env, [s['value']])
                value = self.fold(s['value'], env)
                s.d['value'] = value
                if target.tag == 'var':
                    result = self.model.evaluate(n('binary', op=s['op'], left=target, right=value), env)
                    if result is unknown2:
                        env.pop(target.get('binding'), None)
                    else:
                        env[target.get('binding')] = result
                if target.tag == 'index':
                    env.pop(rootbinding(target), None)
                    for k in list(env):
                        if isinstance(env[k], tablevalue):
                            env.pop(k, None)
                out.append(s)
            elif t == 'if':
                env = self.safeenv(env, [c for c, b in s['arms']])
                arms = []
                branches = []
                chosen = None
                unknown = False
                for cond, branch in s['arms']:
                    cond = self.fold(cond, env)
                    value = self.model.evaluate(cond, env)
                    if not unknown and value is not unknown2 and (not truth(value)):
                        self.stats['dead_branches_removed'] += 1
                        continue
                    newbranch, newenv = self.block(branch, env)
                    if not unknown and value is not unknown2 and truth(value):
                        chosen = (newbranch, newenv)
                        break
                    if value is unknown2:
                        unknown = True
                    arms.append((cond, newbranch))
                    branches.append(newenv)
                if chosen is not None:
                    self.stats['branches_selected'] += 1
                    out.append(n('do', body=chosen[0]))
                    env = chosen[1]
                elif not arms:
                    other, newenv = self.block(s['other'], env)
                    out.append(n('do', body=other))
                    env = newenv
                else:
                    other, newenv = self.block(s['other'], env)
                    branches.append(newenv)
                    s.d['arms'] = arms
                    s.d['other'] = other
                    out.append(s)
                    env = merge(branches)
            elif t == 'while':
                flattened = self.deflatten(s, env)
                if flattened is not None:
                    flat, newenv = flattened
                    newbody, env = self.block(flat, newenv)
                    out.extend(newbody)
                else:
                    changed = writesin(s['body'])
                    sub = {k: v for k, v in env.items() if k not in changed}
                    s.d['cond'] = self.fold(s['cond'], sub)
                    s.d['body'] = self.block(s['body'], sub)[0]
                    for k in changed:
                        env.pop(k, None)
                    out.append(s)
            elif t in ('fornum', 'forin', 'repeat'):
                changed = writesin(s['body'])
                if t == 'fornum':
                    changed.add(s['name'].get('binding'))
                elif t == 'forin':
                    changed.update((x.get('binding') for x in s['names']))
                sub = {k: v for k, v in env.items() if k not in changed}
                if t == 'fornum':
                    for k in ('start', 'end', 'step'):
                        s.d[k] = self.fold(s[k], env)
                elif t == 'forin':
                    s.d['values'] = [self.fold(x, env) for x in s['values']]
                s.d['body'] = self.block(s['body'], sub)[0]
                if t == 'repeat':
                    s.d['cond'] = self.fold(s['cond'], sub)
                for k in changed:
                    env.pop(k, None)
                out.append(s)
            elif t == 'do':
                s.d['body'], env = self.block(s['body'], env)
                out.append(s)
            elif t == 'callstat':
                env = self.safeenv(env, [s['expr']])
                s.d['expr'] = self.fold(s['expr'], env)
                out.append(s)
                env = {k: v for k, v in env.items() if self.binder.writes.get(k) == 1 and (not isinstance(v, tablevalue))}
            elif t == 'return':
                env = self.safeenv(env, s['values'])
                s.d['values'] = [self.fold(x, env) for x in s['values']]
                out.append(s)
            else:
                out.append(s)
        return (out, env)

    def advance(self, body, env, state, budget):
        for s in body:
            budget[0] -= 1
            if budget[0] < 0:
                return 'budget'
            t = s.tag
            if t in ('local', 'assign'):
                targets = s.get('names', s.get('targets', []))
                vals = [self.model.evaluate(x, env) for x in s['values']]
                for i, target in enumerate(targets):
                    if target.tag == 'var':
                        value = vals[i] if i < len(vals) else unknown2
                        if value is unknown2:
                            env.pop(target.get('binding'), None)
                        else:
                            env[target.get('binding')] = value
            elif t == 'compound' and s['target'].tag == 'var':
                binding = s['target'].get('binding')
                value = self.model.evaluate(n('binary', op=s['op'], left=s['target'], right=s['value']), env)
                if value is unknown2:
                    env.pop(binding, None)
                else:
                    env[binding] = value
            elif t == 'do':
                status = self.advance(s['body'], env, state, budget)
                if status:
                    return status
            elif t == 'if':
                selected = None
                for cond, branch in s['arms']:
                    value = self.model.evaluate(cond, env)
                    if value is unknown2:
                        for k in writesin(s):
                            env.pop(k, None)
                        selected = []
                        break
                    if truth(value):
                        selected = branch
                        break
                if selected is None:
                    selected = s['other']
                status = self.advance(selected, env, state, budget)
                if status:
                    return status
            elif t == 'fornum':
                values = [self.model.evaluate(s[k], env) for k in ('start', 'end', 'step')]
                if all((number(v) and int(v) == v for v in values)) and values[2] != 0:
                    a, b, c = map(int, values)
                    count = max(0, (b - a) // c + 1)
                    if count > 1024:
                        return 'loop-budget'
                    for value in range(a, b + (1 if c > 0 else -1), c):
                        env[s['name'].get('binding')] = value
                        status = self.advance(s['body'], env, state, budget)
                        if status == 'break':
                            break
                        if status:
                            return status
                else:
                    for k in writesin(s):
                        env.pop(k, None)
            elif t in ('while', 'repeat', 'forin'):
                for k in writesin(s):
                    env.pop(k, None)
            elif t == 'break':
                return 'break'
            elif t == 'return':
                return 'return'
            elif t == 'continue':
                return 'continue'
        return None

    def deflatten(self, s, env):
        if self.model.evaluate(s['cond'], env) is not True or len(s['body']) != 1 or s['body'][0].tag != 'if':
            return None
        dispatch = s['body'][0]
        mapping = {}
        binding = None
        name = None
        for condition, branch in dispatch['arms']:
            condition = unparen(condition)
            if condition.tag != 'binary' or condition['op'] != '==':
                return None
            a, b = (unparen(condition['left']), unparen(condition['right']))
            if a.tag == 'lit' and b.tag == 'var':
                a, b = (b, a)
            if a.tag != 'var' or b.tag != 'lit' or (not number(b['value'])):
                return None
            if binding is None:
                binding = a.get('binding')
                name = a['name']
            if binding != a.get('binding') or b['value'] in mapping:
                return None
            mapping[b['value']] = branch
        if len(mapping) < 3:
            return None
        initial = env.get(binding, unknown2)
        report = {'id': len(self.dispatchers), 'selector': name, 'binding': binding, 'initial_state': initial if scalar(initial) else None, 'states_total': len(mapping), 'status': 'unresolved', 'path': [], 'edges': []}
        for e in walk(dispatch):
            if e.tag == 'function' and any((x.tag == 'var' and x.get('binding') == binding for x in walk(e))):
                report['reason'] = 'selector is captured by a nested function'
                self.dispatchers.append(report)
                return None
        if not number(initial):
            report['reason'] = 'initial state is not a proven number'
            self.dispatchers.append(report)
            return None
        state = initial
        seen = set()
        flat = []
        concrete = env.copy()
        budget = [100000]
        for value2 in range(2048):
            if state in seen:
                report['reason'] = 'dispatcher path cycles; preserved original loop'
                break
            seen.add(state)
            if state not in mapping:
                report['reason'] = 'transition leaves the known equality arms'
                break
            branch = mapping[state]
            report['path'].append(state)
            concrete[binding] = state
            status = self.advance(branch, concrete, binding, budget)
            if status not in (None, 'break', 'return'):
                report['reason'] = 'unsupported exit: ' + status
                break
            copied = copy.deepcopy(branch)
            if copied and copied[-1].tag == 'break':
                copied.pop()
            elif status == 'break':
                report['reason'] = 'conditional/nested break requires CFG restructuring'
                break
            flat.append(n('do', body=copied))
            if status in ('break', 'return'):
                report.update(status='deflattened', terminal=status, states_visited=len(seen), unvisited_states=sorted(set(mapping) - seen))
                self.dispatchers.append(report)
                self.stats['dispatchers_deflattened'] += 1
                self.stats['dispatcher_states_linearized'] += len(seen)
                return (flat, env)
            nextstate = concrete.get(binding, unknown2)
            if not number(nextstate):
                report['reason'] = 'next-state expression is not statically resolved'
                break
            report['edges'].append([state, nextstate])
            state = nextstate
        else:
            report['reason'] = 'state traversal budget exceeded'
        report['states_visited'] = len(seen)
        self.dispatchers.append(report)
        return None

    def run(self, tree):
        return self.block(tree, {})[0]
