import hashlib, struct
from luaast import walk, node2, lit
from staticpasses import unparen, model2, unknown2, tablevalue
from payloadlayers import decodedirectory
mask2 = 4294967295

class poolerror(ValueError):
    pass

def rol(x, n):
    return (x << n | x >> 32 - n) & mask2

def chachablock(key, counter=1, nonce0=0, nonce1=0, nonce2=0):
    if len(key) != 8:
        raise poolerror('ChaCha key must have eight words')
    initial = [1634760805, 857760878, 2036477234, 1797285236] + [int(x) & mask2 for x in key] + [counter & mask2, nonce0 & mask2, nonce1 & mask2, nonce2 & mask2]
    x = initial[:]

    def quarter(a, b, c, d):
        x[a] = x[a] + x[b] & mask2
        x[d] = rol(x[d] ^ x[a], 16)
        x[c] = x[c] + x[d] & mask2
        x[b] = rol(x[b] ^ x[c], 12)
        x[a] = x[a] + x[b] & mask2
        x[d] = rol(x[d] ^ x[a], 8)
        x[c] = x[c] + x[d] & mask2
        x[b] = rol(x[b] ^ x[c], 7)
    for value2 in range(10):
        quarter(0, 4, 8, 12)
        quarter(1, 5, 9, 13)
        quarter(2, 6, 10, 14)
        quarter(3, 7, 11, 15)
        quarter(0, 5, 10, 15)
        quarter(1, 6, 11, 12)
        quarter(2, 7, 8, 13)
        quarter(3, 4, 9, 14)
    return [a + b & mask2 for a, b in zip(x, initial)]

def crypt(data, key, counter=1):
    out = bytearray()
    for start in range(0, len(data), 64):
        stream = struct.pack('<16I', *chachablock(key, counter))
        out.extend((a ^ b for a, b in zip(data[start:start + 64], stream)))
        counter = counter + 1 & mask2
    return bytes(out)

def decode85(data, alphabet):
    if len(alphabet) != 85 or len(set(alphabet)) != 85:
        raise poolerror('invalid custom base85 alphabet')
    mapping = {c: i for i, c in enumerate(alphabet)}
    out = bytearray()
    for i in range(0, len(data), 5):
        block = data[i:i + 5]
        if len(block) == 1:
            raise poolerror('truncated base85 block')
        try:
            value = 0
            for j in range(5):
                value = value * 85 + (mapping[block[j]] if j < len(block) else 84)
        except KeyError:
            raise poolerror('bad custom base85 digit')
        if value > mask2:
            raise poolerror('base85 block overflow')
        out.extend(value.to_bytes(4, 'big')[:len(block) - 1])
    return bytes(out)

def keywords(node, model):
    value = model.evaluate(node, {})
    if not isinstance(value, tablevalue) or set(value.values) != set(range(1, 9)):
        return None
    words = [value.values[i] for i in range(1, 9)]
    if not all((type(v) == int and 0 <= v <= mask2 for v in words)):
        return None
    return words

class encryptedpool:

    def __init__(self, records, master, metadata, datakey, index, indexkey, alphabet, bias, name, binding):
        self.records = records
        self.master = master
        self.alphabet = alphabet
        self.bias = bias
        self.name = name
        self.binding = binding
        self.cache = {}
        raw = crypt(decode85(index, alphabet), indexkey)
        if len(raw) % 4:
            raise poolerror('metadata directory word alignment')
        self.tickets = {}
        offset = 0
        for seq in range(len(raw) // 4):
            word = struct.unpack_from('<I', raw, seq * 4)[0]
            ticket = word & 65535
            length = word >> 16
            if ticket in self.tickets or length < 1 or offset + length > len(metadata):
                raise poolerror('invalid metadata ticket directory')
            block = crypt(decode85(metadata[offset:offset + length], alphabet), datakey, seq + 1)
            if len(block) not in (8, 40):
                raise poolerror('metadata ticket record size')
            self.tickets[ticket] = list(struct.unpack('<' + 'I' * (len(block) // 4), block))
            offset += length
        if offset != len(metadata):
            raise poolerror('metadata does not consume ciphertext')

    def decode(self, biased, ticket, aad):
        logical = biased + self.bias
        args = (biased, ticket, aad)
        if args in self.cache:
            return self.cache[args]
        if not all((type(x) == int for x in args)):
            raise poolerror('noninteger pool call')
        if not (0 <= logical <= len(self.records) and 4096 <= ticket <= 65535 and (0 <= aad <= 2 ** 53 - 1)):
            raise poolerror('pool call bounds')
        words = self.tickets.get(ticket)
        if words is None:
            raise poolerror('missing ticket')
        mask = chachablock(self.master, 0, ticket, aad & mask2, aad >> 32)
        if logical == 0:
            if len(words) != 2 or words[0] != logical ^ mask[0] or words[1] != mask[9]:
                raise poolerror('admission ticket mismatch')
            value = True
        else:
            if len(words) != 10 or words[0] != logical ^ mask[0] or words[9] != mask[9]:
                raise poolerror('content ticket mismatch')
            key = [a ^ b for a, b in zip(words[1:9], mask[1:9])]
            value = crypt(decode85(self.records[logical - 1], self.alphabet), key)
        self.cache[args] = value
        return value

def discoverpools(tree):
    model = model2([], {})
    pools = []
    errors = []
    for function in walk(tree):
        if function.tag != 'function':
            continue
        body = function['body']
        alphabet = None
        master = None
        meta = None
        poolblob = None
        decoder = None
        bias = None
        permutation = None
        for s in body:
            if s.tag == 'local':
                for target, value in zip(s['names'], s['values']):
                    val = unparen(value)
                    if val.tag == 'lit' and isinstance(val['value'], bytes) and (len(val['value']) > 256):
                        try:
                            records = decodedirectory(val['value'], 80, 45, 35)
                            if len(records) >= 2:
                                poolblob = records
                        except ValueError:
                            pass
                    k = keywords(value, model)
                    if k:
                        master = k
                    if val.tag == 'call' and len(val['args']) == 4:
                        args = val['args']
                        a = unparen(args[0])
                        b = unparen(args[2])
                        k1 = keywords(args[1], model)
                        k2 = keywords(args[3], model)
                        if a.tag == 'lit' and isinstance(a['value'], bytes) and (b.tag == 'lit') and isinstance(b['value'], bytes) and k1 and k2:
                            meta = (a['value'], k1, b['value'], k2)
                    indices = [x for x in walk(value) if x.tag == 'index' and unparen(x['key']).tag == 'lit' and (unparen(x['key'])['value'] in (b'admit', b'resolve'))]
                    if len(indices) >= 2:
                        for f in walk(value):
                            if f.tag == 'function' and len(f['params']) == 3:
                                first = f['params'][0].get('binding')
                                found = []
                                for a in walk(f):
                                    if a.tag == 'assign' and len(a['targets']) == len(a['values']) == 1 and (a['targets'][0].tag == 'var') and (a['targets'][0].get('binding') == first):
                                        rhs = unparen(a['values'][0])
                                        if rhs.tag == 'binary' and rhs['op'] == '+':
                                            l, r = (unparen(rhs['left']), unparen(rhs['right']))
                                            if l.tag == 'var' and l.get('binding') == first:
                                                constant = model.evaluate(r, {})
                                                if type(constant) == int:
                                                    found.append(constant)
                                if found and len(set(found)) == 1:
                                    decoder = target
                                    bias = found[0]
            if s.tag == 'localfunc':
                literals = {x['value'] for x in walk(s['func']) if x.tag == 'lit' and isinstance(x['value'], bytes) and (len(x['value']) == 85) and (len(set(x['value'])) == 85)}
                if len(literals) == 1:
                    alphabet = next(iter(literals))
            if s.tag == 'forin':
                for v in s['values']:
                    v = unparen(v)
                    if v.tag == 'call' and len(v['args']) == 1:
                        table = model.evaluate(v['args'][0], {})
                        if isinstance(table, tablevalue) and table.values and all((isinstance(x, tablevalue) and set(x.values) == {1, 2} for x in table.values.values())):
                            permutation = [(x.values[1], x.values[2]) for value2, x in sorted(table.values.items())]
        if all((x is not None for x in (alphabet, master, meta, poolblob, decoder, bias, permutation))):
            try:
                records = [e['bytes'] for e in poolblob]
                for a, b in permutation:
                    if not (type(a) == type(b) == int and 1 <= a <= b <= len(records)):
                        raise poolerror('pool permutation bounds')
                    records[a - 1:b] = reversed(records[a - 1:b])
                pools.append(encryptedpool(records, master, *meta, alphabet, bias, decoder['name'], decoder.get('binding')))
            except poolerror as e:
                errors.append({'decoder': decoder['name'], 'reason': str(e)})
    return (pools, errors)

def decodepools(tree):
    pools, errors = discoverpools(tree)
    bybinding = {p.binding: p for p in pools}
    model = model2([], {})
    calls = 0
    failed = []
    for e in list(walk(tree)):
        if e.tag != 'call':
            continue
        f = unparen(e['func'])
        if f.tag != 'var' or f.get('binding') not in bybinding or len(e['args']) != 3:
            continue
        pool = bybinding[f.get('binding')]
        args = [model.evaluate(x, {}) for x in e['args']]
        if not all((type(x) == int for x in args)):
            continue
        try:
            value = pool.decode(*args)
        except poolerror as err:
            failed.append({'decoder': pool.name, 'arguments': args, 'reason': str(err)})
            continue
        e.tag = 'lit'
        e.d = {'value': value}
        calls += 1
    return {'pools': pools, 'discovery_errors': errors, 'calls_decoded': calls, 'failed_calls': failed}
