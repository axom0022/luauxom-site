from dataclasses import dataclass
import math
import struct
from luaast import walk
from staticpasses import model2, tablevalue, builtin2, namespace2, unknown2, unparen, truth, number, rootbinding
from programdecode import programerror, m2

@dataclass
class helper2:
    node: object

class datamodel(model2):

    def __init__(self, tree):
        super().__init__(tree, {})
        self.defs = {}
        self.resolving = set()
        self.budget = 0
        self.depth = 0
        self.initialized = {}
        self.builders = {}
        for loop in walk(tree):
            if loop.tag == 'fornum':
                for stmt in walk(loop['body']):
                    if stmt.tag == 'assign':
                        for target in stmt['targets']:
                            if unparen(target).tag == 'index':
                                binding = rootbinding(target)
                                if binding and loop not in self.builders.setdefault(binding, []):
                                    self.builders[binding].append(loop)
        for s in walk(tree):
            if s.tag in ('assign', 'local'):
                for k, v in zip(s.get('targets', s.get('names', [])), s['values']):
                    if k.tag == 'var':
                        self.defs.setdefault(k.get('binding'), []).append(v)
            elif s.tag == 'localfunc':
                self.defs.setdefault(s['name'].get('binding'), []).append(s['func'])

    def tick(self):
        self.budget += 1
        if self.budget > 500000:
            raise programerror('byte transform modeling budget exceeded')

    def require(self, e, env):
        value = self.evaluate(e, env)
        if value is unknown2:
            raise programerror('unsupported byte-transform expression: ' + unparen(e).tag)
        return value

    def evaluate(self, e, env):
        self.tick()
        e = unparen(e)
        if e.tag == 'var':
            b = e.get('binding')
            if b in env:
                return env[b]
            if b in self.roots:
                return self.roots[b]
            if b in self.initialized:
                return self.initialized[b]
            values = self.defs.get(b, [])
            if len(values) == 1 and b not in self.resolving:
                self.resolving.add(b)
                try:
                    result = self.evaluate(values[0], {})
                    if isinstance(result, tablevalue) and (not result.values) and (b in self.builders):
                        for loop in self.builders[b]:
                            self.block([loop], {b: result})
                    if result is not unknown2:
                        self.initialized[b] = result
                    return result
                finally:
                    self.resolving.remove(b)
            return unknown2
        if e.tag == 'function':
            return helper2(e)
        if e.tag == 'call':
            f = self.require(e['func'], env)
            args = [self.require(x, env) for x in e['args']]
            if isinstance(f, helper2):
                return self.invoke(f.node, args)
            if isinstance(f, builtin2):
                name = f.name
                if name not in {'type', 'math.floor', 'math.abs', 'bit32.bxor', 'bit32.band', 'bit32.bor', 'string.byte', 'string.char', 'table.concat', 'select'}:
                    return unknown2
                if name == 'select':
                    return len(args) - 1 if args and args[0] == b'#' else unknown2
                if name == 'table.concat':
                    if len(args) != 1 or not isinstance(args[0], tablevalue):
                        return unknown2
                    a = args[0].values
                    return b''.join((a[i] for i in range(1, len(a) + 1)))
                return self.builtin(name, args)
            return unknown2
        if e.tag == 'index':
            base = self.evaluate(e['base'], env)
            key = self.evaluate(e['key'], env)
            if isinstance(base, namespace2) and isinstance(key, bytes):
                if base.name == 'table' and key == b'concat':
                    return builtin2('table.concat')
        return super().evaluate(e, env)

    def setvar(self, target, value, env):
        target = unparen(target)
        if target.tag == 'var':
            env[target.get('binding')] = value
        elif target.tag == 'index':
            base = self.require(target['base'], env)
            key = self.require(target['key'], env)
            if not isinstance(base, tablevalue):
                raise programerror('byte helper may only modify data tables')
            if isinstance(key, (helper2, namespace2, tablevalue)) or key is None:
                raise programerror('invalid byte table key')
            base.values[key] = value
            if len(base.values) > 100000:
                raise programerror('byte table limit')
        else:
            raise programerror('unsupported byte helper assignment')

    def block(self, body, env):
        for s in body:
            self.tick()
            t = s.tag
            if t in ('local', 'assign'):
                values = [self.require(v, env) for v in s['values']]
                for i, k in enumerate(s.get('names', s.get('targets', []))):
                    self.setvar(k, values[i] if i < len(values) else None, env)
            elif t == 'fornum':
                start, end, step = [self.require(s[k], env) for k in ('start', 'end', 'step')]
                if not all((number(v) and int(v) == v for v in (start, end, step))) or step == 0:
                    raise programerror('unsupported byte-helper loop')
                if abs(end - start) > 100000:
                    raise programerror('byte-helper loop limit')
                for i in range(int(start), int(end) + (1 if step > 0 else -1), int(step)):
                    env[s['name'].get('binding')] = i
                    found, value = self.block(s['body'], env)
                    if found:
                        return (found, value)
            elif t == 'forin':
                if len(s['values']) != 1 or len(s['names']) != 2:
                    raise programerror('unsupported byte-helper iteration')
                call = unparen(s['values'][0])
                if call.tag != 'call' or len(call['args']) != 1:
                    raise programerror('unsupported byte-helper iterator')
                fn = unparen(call['func'])
                if fn.tag != 'index' or self.require(fn['key'], env) != b'ipairs' or self.require(fn['base'], env) != namespace2('env'):
                    raise programerror('iterator is not standard ipairs')
                table = self.require(call['args'][0], env)
                if not isinstance(table, tablevalue):
                    raise programerror('ipairs requires local data')
                i = 1
                while i in table.values and table.values[i] is not None:
                    env[s['names'][0].get('binding')] = i
                    env[s['names'][1].get('binding')] = table.values[i]
                    found, value = self.block(s['body'], env)
                    if found:
                        return (found, value)
                    i += 1
            elif t == 'if':
                chosen = s['other']
                for cond, branch in s['arms']:
                    if truth(self.require(cond, env)):
                        chosen = branch
                        break
                found, value = self.block(chosen, env)
                if found:
                    return (found, value)
            elif t == 'do':
                found, value = self.block(s['body'], env)
                if found:
                    return (found, value)
            elif t == 'callstat':
                self.require(s['expr'], env)
            elif t == 'return':
                if len(s['values']) > 1:
                    raise programerror('multiple byte-helper returns unsupported')
                return (True, self.require(s['values'][0], env) if s['values'] else None)
            else:
                raise programerror('unsupported byte-helper statement ' + t)
        return (False, None)

    def invoke(self, f, args):
        if len(args) != len(f['params']) or f['variadic']:
            raise programerror('unsupported byte-helper arguments')
        if self.depth >= 12:
            raise programerror('byte-helper recursion limit')
        self.depth += 1
        try:
            return self.block(f['body'], dict(zip((x.get('binding') for x in f['params']), args)))[1]
        finally:
            self.depth -= 1

def constantticket(prototype, block, dictionaryindex, bias=0, codec=(33087052, 131072, 16384)):
    q = prototype['instruction_codec_parameters']
    key = block['key']
    pc = block['pc']
    salt = prototype['function_metadata'][3]
    if not prototype['signed_dictionary_entries'] < dictionaryindex <= len(prototype['word_dictionary']):
        raise programerror('operand is not a constant ticket')
    w = prototype['word_dictionary'][dictionaryindex - 1]
    state = (key + pc * q[1]) % m2 * q[0] % m2
    wide = state % 2097152 * 2147483648 + state * q[0] % m2
    pointer = (key * 131 + pc * 257 + salt * 65537) % m2
    mask = pointer * 1048576 + (key + pc * 17 + salt * 257) % m2 % 1048576
    value = (w // 2 - wide) % 4503599627370496 - bias - w % 2 * 256
    count = len(prototype['constant_ciphertexts'])
    if not count:
        raise programerror('constant ticket without constants')
    index = (value % 1048576 - mask % 1048576 - salt * 257) % 1048576 % count
    offset, split, scale = codec
    seed = (value // 1048576 - 1 - mask - salt * 65537 - index * 131 - offset) % m2
    seed = seed % split * scale + seed // split
    return (index, seed)

def decodeconstant(cipher, seed, variant):
    if len(cipher) < 9:
        raise programerror('short constant ciphertext')
    multiplier = (48271, 16807, 69621)[variant % 3]
    s = seed % m2
    plain = bytearray()
    for b in cipher:
        s = s * multiplier % m2
        plain.append((b - s % 256) % 256)
    tag = (plain[0] % 9 - variant % 9) * (1, 5, 7, 2, 4, 8)[variant // 9 % 6] % 9
    if tag == 0:
        return None
    if tag == 1:
        return False
    if tag == 2:
        return True
    if tag == 4:
        return float('inf')
    if tag == 5:
        return float('-inf')
    if tag == 6:
        return float('nan')
    if tag == 7:
        return -0.0
    order = 'big' if variant // 54 % 2 else 'little'
    if tag == 3:
        length = int.from_bytes(plain[1:5], order) % (len(cipher) - 4)
        if length > len(cipher) - 5:
            raise programerror('constant string length exceeds ciphertext')
        return bytes(plain[5:5 + length])
    low = int.from_bytes(plain[1:5], order)
    high = int.from_bytes(plain[5:9], order)
    if variant // 54 >= 2:
        low, high = (high, low)
    return struct.unpack('<d', low.to_bytes(4, 'little') + high.to_bytes(4, 'little'))[0]

def discoverstringtransform(tree):
    model = datamodel(tree)
    candidates = []
    for f in walk(tree):
        if f.tag != 'function' or len(f['params']) != 1:
            continue
        parameter = f['params'][0].get('binding')
        calls = []
        valid = True

        def scan(body):
            nonlocal valid
            for s in body:
                if s.tag == 'do':
                    scan(s['body'])
                elif s.tag == 'if':
                    chosen = s['other']
                    for cond, arm in s['arms']:
                        test = model.evaluate(cond, {})
                        if test is unknown2:
                            valid = False
                            return
                        if truth(test):
                            chosen = arm
                            break
                    scan(chosen)
                elif s.tag == 'callstat':
                    c = unparen(s['expr'])
                    if c.tag != 'call' or len(c['args']) != 1 or unparen(c['args'][0]).tag != 'var' or (unparen(c['args'][0]).get('binding') != parameter):
                        valid = False
                        return
                    calls.append(c)
                else:
                    valid = False
                    return
        scan(f['body'])
        if valid and len(calls) >= 2:
            candidates.append(f)
    if len(candidates) != 1:
        raise programerror('ambiguous or unsupported constant byte-transform chain')
    return (model, candidates[0])

def discoverticketcodec(tree):
    model = model2(tree, {})
    candidates = []
    for f in walk(tree):
        if f.tag != 'function' or len(f['params']) != 7:
            continue
        literals = {e['value'] for e in walk(f) if e.tag == 'lit' and type(e['value']) == int}
        if 4503599627370496 not in literals:
            continue
        offsets = []
        splits = []
        scales = []
        for s in walk(f['body']):
            if s.tag != 'assign' or len(s['values']) != 1:
                continue
            e = unparen(s['values'][0])
            if e.tag == 'binary' and e['op'] == '%' and (model.evaluate(e['right'], {}) == m2):
                inner = unparen(e['left'])
                if inner.tag == 'binary' and inner['op'] == '-' and (unparen(inner['left']).tag == 'var'):
                    value = model.evaluate(inner['right'], {})
                    if type(value) == int:
                        offsets.append(value)
            for x in walk(e):
                if x.tag == 'binary' and x['op'] == '%':
                    value = model.evaluate(x['right'], {})
                    if type(value) == int and 1024 <= value <= 131072 and (value & value - 1 == 0):
                        splits.append(value)
                if x.tag == 'binary' and x['op'] == '*':
                    value = model.evaluate(x['right'], {})
                    if type(value) == int and 1024 <= value <= 131072 and (value & value - 1 == 0):
                        scales.append(value)
        pairs = {(a, b) for a in splits for b in scales if a * b == 2 ** 31}
        if len(offsets) == 1 and len(pairs) == 1:
            a, b = pairs.pop()
            candidates.append((offsets[0], a, b))
    if len(set(candidates)) != 1:
        raise programerror('constant ticket rotation not recognized')
    return candidates[0]

def resolveconstants(tree, program):
    proto = program['prototype']
    model, transform = discoverstringtransform(tree)
    out = {}
    codec = discoverticketcodec(tree)
    for block in program['decoded_blocks']:
        values = {}
        for record in block['instructions']:
            for operand in record['operands']:
                i = operand['dictionary_index']
                if operand['kind'] != 'encoded_constant_reference' or i in values:
                    continue
                index, seed = constantticket(proto, block, i, codec=codec)
                value = decodeconstant(proto['constant_ciphertexts'][index], seed, proto['instruction_codec_parameters'][19])
                if isinstance(value, bytes):
                    data = tablevalue({1: tablevalue(dict(enumerate(value, 1))), b'_index': index + 1 + proto['function_metadata'][3]})
                    model.invoke(transform, [data])
                    value = data.values[1]
                    if not isinstance(value, bytes):
                        raise programerror('constant transform did not return a string')
                values[i] = {'constant_index': index + 1, 'seed': seed, 'value': value}
        out[block['pc']] = values
    return out

def discoverflatticketcodec(tree):
    candidates = set()
    model = model2([], {})

    def scan(body):
        for i, s in enumerate(body):
            if s.tag == 'assign' and len(s['values']) == 1:
                e = unparen(s['values'][0])
                if e.tag == 'binary' and e['op'] == '%':
                    left = unparen(e['left'])
                    mod = model.evaluate(e['right'], {})
                    if mod == m2 and left.tag == 'binary' and (left['op'] == '-') and (unparen(left['left']).tag == 'var'):
                        offset = model.evaluate(left['right'], {})
                        if type(offset) == int and offset > 100000:
                            for following in body[i + 1:i + 5]:
                                for value in following.get('values', []):
                                    value = unparen(value)
                                    if value.tag != 'binary' or value['op'] != '+':
                                        continue
                                    a = unparen(value['left'])
                                    if a.tag != 'binary' or a['op'] != '*':
                                        continue
                                    rem = unparen(a['left'])
                                    scale = model.evaluate(a['right'], {})
                                    if rem.tag != 'binary' or rem['op'] != '%':
                                        continue
                                    split = model.evaluate(rem['right'], {})
                                    if type(split) == type(scale) == int and split * scale == 2 ** 31 and (split & split - 1 == 0):
                                        candidates.add((offset, split, scale))
            if s.tag == 'if':
                for cond, arm in s['arms']:
                    scan(arm)
                scan(s['other'])
            elif s.tag in ('function', 'while', 'do', 'fornum'):
                scan(s['body'])
    for f in walk(tree):
        if f.tag == 'function' and len(f['params']) == 12:
            scan(f['body'])
    if len(candidates) != 1:
        raise programerror('flattened ticket rotation is ambiguous')
    return next(iter(candidates))

def resolvedirectconstants(tree, program):
    codec = discoverflatticketcodec(tree)
    proto = program['prototype']
    result = {}
    if any((e.tag == 'lit' and e['value'] == b'_index' for e in walk(tree))):
        raise programerror('additional constant transform requires separate modeling')
    for block in program['decoded_blocks']:
        values = {}
        for record in block['instructions']:
            for operand in record['operands']:
                i = operand['dictionary_index']
                if operand['kind'] != 'encoded_constant_reference' or i in values:
                    continue
                index, seed = constantticket(proto, block, i, codec=codec)
                value = decodeconstant(proto['constant_ciphertexts'][index], seed, proto['instruction_codec_parameters'][19])
                values[i] = {'constant_index': index + 1, 'seed': seed, 'value': value}
        result[block['pc']] = values
    return result
