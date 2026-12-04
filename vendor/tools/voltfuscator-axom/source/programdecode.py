import struct, hashlib, math
from luaast import walk
from staticpasses import unparen, model2, unknown2, number, tablevalue
from encryptedpool2 import poolerror
m2 = 2147483647

class programerror(ValueError):
    pass

class provencursortargets(set):
    pass

class reader:

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def byte(self):
        if self.pos >= len(self.data):
            raise programerror('truncated data')
        b = self.data[self.pos]
        self.pos += 1
        return b

    def uint(self):
        value = 0
        scale = 1
        for value2 in range(8):
            b = self.byte()
            value += b % 128 * scale
            if value > 2 ** 53 - 1:
                raise programerror('varint precision overflow')
            if b < 128:
                return value
            scale *= 128
        raise programerror('varint overflow')

    def array(self, count, signed=False):
        if not 0 <= count <= 1000000:
            raise programerror('array size limit')
        a = [self.uint() for value2 in range(count)]
        return [v // 2 if v % 2 == 0 else -(v + 1) // 2 for v in a] if signed else a

    def string(self):
        length = self.uint()
        if length > len(self.data) - self.pos:
            raise programerror('string length out of bounds')
        out = self.data[self.pos:self.pos + length]
        self.pos += length
        return out

    def finish(self):
        if self.pos != len(self.data):
            raise programerror('trailing serialized bytes')

def section(blob, start, compressed, raw, seed, increment, checksum):
    if not (1 <= start and 0 <= compressed <= 16000000 and (0 <= raw <= 16000000)):
        raise programerror('section bounds')
    chars = (compressed + 3) // 4 * 5
    encoded = blob[start - 1:start - 1 + chars]
    if len(encoded) != chars:
        raise programerror('section extends past payload')
    cipher = bytearray()
    for i in range(0, len(encoded), 5):
        value = 0
        for c in encoded[i:i + 5]:
            if not 33 <= c <= 117:
                raise programerror('invalid ASCII85 payload byte')
            value = value * 85 + c - 33
        if value >= 2 ** 32:
            raise programerror('ASCII85 payload block overflow')
        cipher.extend(value.to_bytes(4, 'big'))
    cipher = cipher[:compressed]
    plain = bytearray()
    h = 5381
    state = seed
    for i, c in enumerate(cipher, 1):
        b = (c - state % 256) % 256
        state = (state * 48271 + c + increment + i % 251) % m2
        h = (h * 33 + b) % m2
        plain.append(b)
    if h != checksum:
        raise programerror('section rolling checksum mismatch')
    if compressed == raw:
        return bytes(plain)
    r = reader(bytes(plain))
    out = bytearray()
    while len(out) < raw:
        flags = r.byte()
        for value2 in range(8):
            if len(out) == raw:
                break
            bit = flags % 2
            flags //= 2
            if not bit:
                out.append(r.byte())
            else:
                distance = r.byte() + r.byte() * 256
                length = r.byte() + 3
                if distance == 0 or distance > len(out) or len(out) + length > raw:
                    raise programerror('invalid LZ backreference')
                for value2 in range(length):
                    out.append(out[-distance])
    r.finish()
    return bytes(out)

def parseprototype(data, *, adaptervariant=False):
    r = reader(data)
    p = {}
    seen = set()
    while r.pos < len(data):
        tag = r.uint()
        if tag in seen:
            raise programerror('duplicate prototype section')
        seen.add(tag)
        if tag == 1:
            p['constant_ciphertexts'] = [r.string() for value2 in range(r.uint())]
        elif tag == 2:
            p['instruction_word_count'] = r.uint()
            width = r.uint()
            signed = r.uint()
            words = r.array(signed, True)
            words += r.array(r.uint())
            p['word_dictionary'] = words
            p['operand_byte_width'] = width
            p['signed_dictionary_entries'] = signed
            blocks = []
            starts = set()
            for value2 in range(r.uint()):
                pc = r.uint()
                cipher = r.string()
                meta = r.array(3)
                if pc < 1 or (pc - 1) % 4 or pc in starts:
                    raise programerror('bad block start')
                starts.add(pc)
                blocks.append({'pc': pc, 'ciphertext': cipher, 'metadata': meta})
            p['blocks'] = blocks
        elif tag == 3:
            count = r.uint()
            if count > 100000:
                raise programerror('child prototype directory size limit')
            p['children'] = [{'encrypted_descriptor': r.string()} for value2 in range(count)]
        elif tag == 5:
            p['function_metadata'] = r.array(4)
            p['adapter_seed'] = r.uint()
            if adaptervariant:
                flag = r.uint()
                if flag not in (0, 1):
                    raise programerror('invalid prototype adapter variant flag')
                p['adapter_variant'] = bool(flag)
            p['instruction_codec_parameters'] = r.array(21)
        else:
            raise programerror('unrecognized prototype section ' + str(tag))
    r.finish()
    if seen != {1, 2, 3, 5}:
        raise programerror('missing prototype sections')
    if not 1 <= p['operand_byte_width'] <= 8 or not p['word_dictionary']:
        raise programerror('bad operand codec')
    return p

def parsecallbackmanifest(cipher, seed):
    state = seed
    plain = bytearray()
    for b in cipher:
        state = state * 48271 % m2
        plain.append((b - state % 256) % 256)
    if len(plain) < 4:
        raise programerror('short callback manifest')
    h = 5381
    for b in plain[:-4]:
        h = (h * 33 + b) % m2
    if h != int.from_bytes(plain[-4:], 'big'):
        raise programerror('callback manifest checksum')
    r = reader(bytes(plain[:-4]))
    out = {}
    for value2 in range(r.uint()):
        op = r.uint()
        bias1 = r.uint()
        bias2 = r.uint()
        slots = {}
        if op in out:
            raise programerror('duplicate callback opcode')
        for value2 in range(r.uint()):
            slot = r.uint()
            if slot in slots:
                raise programerror('duplicate callback slot')
            slots[slot] = r.array(r.uint(), True)
        out[op] = {'operand_bias': bias1, 'auxiliary_bias': bias2, 'slots': slots}
    r.finish()
    return out

def decodeblock(prototype, block, key, opcodemap):
    q = prototype['instruction_codec_parameters']
    mult, keyfactor, value2, stride, lane1, lane2, lane3 = q[:7]
    inverse, opadd, opfactor, lanefactor = q[15:19]
    constantseed = prototype['function_metadata'][3]
    start = block['pc']
    cipher = block['ciphertext']
    count = block['metadata'][0]
    width = prototype['operand_byte_width']
    dictionary = prototype['word_dictionary']
    signed = prototype['signed_dictionary_entries']
    if count < 1 or len(cipher) < count * (1 + 3 * width):
        raise programerror('instruction block size')
    state = (key + start * keyfactor) % m2
    plain = bytearray()
    for j, c in enumerate(cipher, 1):
        previous = constantseed if j == 1 else cipher[j - 2]
        state = (state * mult + previous * 257 + j) % m2
        plain.append((c - state % 256) % 256)
    rawwords = []
    instructions = []
    for idx in range(count * 4):
        lane = idx % 4
        group = idx // 4
        if lane == 0:
            offset = group * (1 + 3 * width)
            size = 1
        else:
            offset = group * (1 + 3 * width) + 1 + ([lane1, lane2, lane3][lane - 1] + ((start - 1) // 4 + group) * lanefactor) % 3 * width
            size = width
        value = int.from_bytes(plain[offset:offset + size], 'little')
        if lane == 0:
            high, low = divmod(value, 16)
            low = (low - high * high - opadd) % 16
            high = (high - low * low - opfactor) % 16
            physical = (high * 16 + low - opadd - (start + idx) * opfactor) * inverse % 256
            decoded = opcodemap.get(physical, physical)
            rawwords.append(decoded)
            instructions.append({'pc': start + idx, 'opcode': decoded, 'physical_opcode': physical, 'operands': []})
        else:
            dictionaryindex = value % len(dictionary) + 1
            word = dictionary[dictionaryindex - 1]
            decoded = word if dictionaryindex <= signed else dictionaryindex * stride + word % 2 * 256
            rawwords.append(decoded)
            instructions[-1]['operands'].append({'value': decoded, 'dictionary_index': dictionaryindex, 'dictionary_word': word, 'kind': 'immediate' if dictionaryindex <= signed else 'encoded_constant_reference'})
    tail = plain[count * (1 + 3 * width):]
    if len(tail) % 4:
        raise programerror('misaligned block edge words')
    rawwords.extend((int.from_bytes(tail[i:i + 4], 'little') % m2 for i in range(0, len(tail), 4)))
    return {'pc': start, 'key': key, 'word_values': rawwords, 'instructions': instructions, 'tail_words': rawwords[count * 4:]}

def decodesuccessorchain(prototype, header, opcodemap, branchrules=None, targetresolver=None):
    blocksbypc = {b['pc']: b for b in prototype['blocks']}
    rootkey = (header[7] - header[3]) % m2
    queue = [(1, rootkey)]
    keys = {}
    decoded = []
    edges = []
    frontiers = []
    q = prototype['instruction_codec_parameters']
    constseed = prototype['function_metadata'][3]
    while queue:
        pc, key = queue.pop(0)
        if pc in keys:
            if keys[pc] != key:
                raise programerror('inconsistent instruction-block key on a recovered edge')
            continue
        if pc not in blocksbypc:
            raise programerror('successor does not name a serialized block')
        block = blocksbypc[pc]
        d = decodeblock(prototype, block, key, opcodemap)
        keys[pc] = key
        decoded.append(d)
        count, successors, first = block['metadata']
        if successors not in (0, 1, 2):
            raise programerror('invalid serialized successor count')
        if len(d['tail_words']) != successors:
            raise programerror('edge-key word count does not match successor metadata')
        targets = [first] if successors else []
        if successors == 2:
            rule = (branchrules or {}).get(d['instructions'][0]['opcode'])
            if rule or targetresolver is not None:
                resolved = None if rule else targetresolver(d)
                candidates = {pc + offset for offset in rule['offsets']} if rule else set(resolved)
                if first in candidates and len(candidates) == 1 and isinstance(resolved, provencursortargets):
                    d['statically_excluded_second_successor'] = True
                else:
                    if first not in candidates or len(candidates) != 2:
                        raise programerror('semantic targets disagree with serialized first successor')
                    targets.append(next(iter(candidates - {first})))
            else:
                frontiers.append({'from': pc, 'kind': 'unresolved_second_successor', 'encrypted_key_word': d['tail_words'][1], 'reason': 'second target requires semantic branch-operand lifting; no target guessed'})
        for edgeindex, target in enumerate(targets):
            edgeword = d['tail_words'][edgeindex]
            ptrkey = (key * 131 + pc * 257 + constseed * 65537) % m2
            value = (edgeword - ptrkey - target * q[2] - pc * q[1] - d['instructions'][0]['opcode'] * q[20]) % m2
            bits = q[17] % 29 + 1
            nextkey = value % 2 ** bits * 2 ** (31 - bits) + value // 2 ** bits
            edges.append({'from': pc, 'to': target, 'kind': 'serialized_first_successor' if edgeindex == 0 else 'callback_second_successor', 'key': nextkey})
            queue.append((target, nextkey))
    return (decoded, edges, frontiers, sorted(set(blocksbypc) - set(keys)))

def extractprograms(tree):
    model = model2([], {})
    programs = []
    errors = []
    payloads = []
    for call in walk(tree):
        if call.tag != 'call' or len(call['args']) < 5:
            continue
        a, b = (unparen(call['args'][3]), unparen(call['args'][4]))
        if a.tag == b.tag == 'lit' and isinstance(a['value'], bytes) and isinstance(b['value'], bytes) and (len(a['value']) > 100) and (10 < len(b['value']) < 256):
            payloads.append((a['value'], b['value']))
    for factory in walk(tree):
        if factory.tag != 'function' or len(factory['params']) != 6:
            continue
        params = factory['params']
        seeds = None
        headercall = None
        opcodemap = None
        callbacks = None
        for stmt in walk(factory):
            if stmt.tag == 'local' and len(stmt['names']) == 5 and (len(stmt['values']) == 1):
                val = unparen(stmt['values'][0])
                if val.tag == 'call':
                    f = unparen(val['func'])
                    if f.tag == 'function':
                        for ret in f['body']:
                            if ret.tag == 'return' and len(ret['values']) == 5:
                                vals = [model.evaluate(x, {}) for x in ret['values'][:4]]
                                if all((type(x) == int for x in vals)):
                                    seeds = (dict(zip((x.get('binding') for x in stmt['names'][:4]), vals)), vals)
            if stmt.tag == 'local':
                for value in stmt['values']:
                    value = unparen(value)
                    if value.tag == 'table' and len(value['fields']) >= 32:
                        pairs = [(model.evaluate(k, {}), model.evaluate(v, {})) for k, v in value['fields'] if k is not None]
                        if len(pairs) == len(value['fields']) and all((type(k) == type(v) == int and 0 <= k <= 255 and (0 <= v <= 255) for k, v in pairs)):
                            opcodemap = dict(pairs)
        if seeds is None:
            continue
        env, seedvalues = seeds
        for call in walk(factory):
            if call.tag == 'call' and len(call['args']) == 7:
                a = unparen(call['args'][0])
                if a.tag == 'var' and a.get('binding') == params[4].get('binding'):
                    vals = [model.evaluate(x, env) for x in call['args'][1:]]
                    if all((type(x) == int for x in vals)):
                        headercall = vals
        if headercall is None:
            continue
        for f in walk(factory):
            if f.tag != 'function':
                continue
            for i, s in enumerate(f['body']):
                if s.tag == 'local' and len(s['values']) == 3:
                    values = [model.evaluate(v, {}) for v in s['values']]
                    if values[0] == 1 and values[1] == 5381 and (type(values[2]) == int):
                        for prev in f['body'][:i]:
                            if prev.tag == 'local':
                                for v in prev['values']:
                                    v = unparen(v)
                                    if v.tag == 'lit' and isinstance(v['value'], bytes):
                                        try:
                                            callbacks = parsecallbackmanifest(v['value'], values[2])
                                        except programerror:
                                            pass
        for payload, descriptor in payloads:
            try:
                headerbytes = section(descriptor, *headercall)
                hr = reader(headerbytes)
                header = hr.array(9)
                root = hr.uint()
                hr.finish()
                if root != 1 or header[8] != 1:
                    raise programerror('unsupported descriptor protocol')
                pdata = section(payload, header[0], header[1], header[2], header[5], header[6], header[3])
                proto = parseprototype(pdata)
                blocks = []
                rootblock = next((b for b in proto['blocks'] if b['pc'] == 1), None)
                if rootblock is None:
                    raise programerror('missing entry instruction block')
                entrykey = (header[7] - header[3]) % m2
                from branchrules import discoverbranches
                blocks, edges, frontiers, undecoded = decodesuccessorchain(proto, header, opcodemap or {}, discoverbranches(tree))
                programs.append({'payload': payload, 'descriptor': descriptor, 'header': header, 'prototype': proto, 'decoded_blocks': blocks, 'callback_manifest': callbacks or {}, 'opcode_map': opcodemap or {}, 'payload_sha256': hashlib.sha256(payload).hexdigest(), 'entry_key': entrykey, 'recovered_edges': edges, 'unresolved_edges': frontiers, 'undecoded_block_pcs': undecoded})
            except programerror as e:
                errors.append(str(e))
    return (programs, errors)
