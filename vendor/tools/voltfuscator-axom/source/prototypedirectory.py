from luaast import walk
from staticpasses import model2, unparen
from programdecode import m2, reader, programerror, section

def ticketcodeccandidates(tree):
    model = model2([], {})
    found = set()

    def scan(body):
        for i, s in enumerate(body):
            if s.tag == 'assign':
                for v in s['values']:
                    v = unparen(v)
                    if v.tag != 'binary' or v['op'] != '%' or model.evaluate(v['right'], {}) != m2:
                        continue
                    sub = unparen(v['left'])
                    if sub.tag != 'binary' or sub['op'] != '-' or unparen(sub['left']).tag != 'var':
                        continue
                    offset = model.evaluate(sub['right'], {})
                    if type(offset) != int or not 100000 < offset < m2:
                        continue
                    b = unparen(sub['left']).get('binding')
                    for following in body[i + 1:i + 5]:
                        for expr in following.get('values', []):
                            expr = unparen(expr)
                            if expr.tag != 'binary' or expr['op'] != '+':
                                continue
                            left, right = map(unparen, (expr['left'], expr['right']))
                            if left.tag != 'binary' or left['op'] != '*' or right.tag != 'call' or (len(right['args']) != 1):
                                continue
                            rem = unparen(left['left'])
                            scale = model.evaluate(left['right'], {})
                            if rem.tag != 'binary' or rem['op'] != '%' or unparen(rem['left']).tag != 'var' or (unparen(rem['left']).get('binding') != b):
                                continue
                            split = model.evaluate(rem['right'], {})
                            div = unparen(right['args'][0])
                            if div.tag != 'binary' or div['op'] != '/' or unparen(div['left']).tag != 'var' or (unparen(div['left']).get('binding') != b) or (model.evaluate(div['right'], {}) != split):
                                continue
                            if type(split) == type(scale) == int and split > 0 and (split & split - 1 == 0) and (split * scale == 2 ** 31):
                                found.add((offset, split, scale))
            if s.tag == 'if':
                for cond, arm in s['arms']:
                    scan(arm)
                scan(s['other'])
            elif s.tag in ('do', 'while', 'fornum'):
                scan(s['body'])
    for f in walk(tree):
        if f.tag == 'function' and len(f['params']) == 12:
            scan(f['body'])
    return sorted(found)

def childticket(prototype, block, index, codec):
    q = prototype['instruction_codec_parameters']
    key = block['key']
    pc = block['pc']
    salt = prototype['function_metadata'][3]
    if not prototype['signed_dictionary_entries'] < index <= len(prototype['word_dictionary']):
        raise programerror('not an encoded child ticket')
    w = prototype['word_dictionary'][index - 1]
    state = (key + pc * q[1]) % m2 * q[0] % m2
    wide = state % 2097152 * 2147483648 + state * q[0] % m2
    pointer = (key * 131 + pc * 257 + salt * 65537) % m2
    mask = pointer * 1048576 + (key + pc * 17 + salt * 257) % m2 % 1048576
    value = (w // 2 - wide) % 4503599627370496 - w % 2 * 256
    child = (value % 1048576 - mask % 1048576 - salt * 257) % 1048576
    if not 0 <= child < len(prototype['children']):
        raise programerror('child ticket index out of range')
    offset, split, scale = codec
    seed = (value // 1048576 - 1 - mask - salt * 65537 - child * 131 - 257 - offset) % m2
    return (child, seed % split * scale + seed // split)

def decodechilddescriptor(cipher, seed):
    if len(cipher) < 5:
        raise programerror('short child descriptor')
    state = seed
    plain = bytearray()
    for c in cipher:
        state = state * 48271 % m2
        plain.append((c - state % 256) % 256)
    h = 5381
    for c in plain[:-4]:
        h = (h * 33 + c) % m2
    if h != int.from_bytes(plain[-4:], 'big'):
        raise programerror('child descriptor checksum mismatch')
    r = reader(plain[:-4])
    prefix = r.array(2)
    if prefix[0] != 3 or prefix[1] != len(plain) - r.pos - 4:
        raise programerror('child descriptor envelope type/length mismatch')
    header = r.array(9)
    count = r.uint()
    if count > 100000:
        raise programerror('capture descriptor count limit')
    captures = [r.array(2) for value2 in range(count)]
    r.finish()
    if any((pair[0] not in (0, 1) for pair in captures)):
        raise programerror('unknown child capture kind')
    return {'prefix_values': prefix, 'header': header, 'capture_pairs': captures}

def recoverchildsections(tree, program, *, codecs=None, blobs=None):
    if codecs is None:
        codecs = ticketcodeccandidates(tree)
    if blobs is None:
        blobs = {x['value'] for x in walk(tree) if x.tag == 'lit' and isinstance(x['value'], bytes) and (len(x['value']) > 256) and all((33 <= b <= 117 for b in x['value']))}
    proto = program['prototype']
    found = {}
    tested = set()
    for b in program['decoded_blocks']:
        for instruction in b['instructions']:
            for op in instruction['operands']:
                if op['kind'] != 'encoded_constant_reference':
                    continue
                for codec in codecs:
                    try:
                        index, seed = childticket(proto, b, op['dictionary_index'], codec)
                        if (index, seed) in tested:
                            continue
                        tested.add((index, seed))
                        packet = decodechilddescriptor(proto['children'][index]['encrypted_descriptor'], seed)
                    except programerror:
                        continue
                    h = packet['header']
                    matches = []
                    for blob in blobs:
                        try:
                            data = section(blob, *h[:3], h[5], h[6], h[3])
                            matches.append((blob, data))
                        except programerror:
                            continue
                    if len(matches) != 1:
                        raise programerror('child section checksum does not select one payload')
                    value = packet | {'descriptor_seed': seed, 'ticket_codec': codec, 'section_bytes': matches[0][1], 'payload': matches[0][0]}
                    if index in found and found[index] != value:
                        raise programerror('conflicting validated child descriptors')
                    found[index] = value
    return found
