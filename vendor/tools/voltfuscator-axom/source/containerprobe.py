import base64
from luaast import walk
from staticpasses import unparen
from programdecode import reader, m2, programerror, section, parseprototype, decodesuccessorchain, parsecallbackmanifest
from flattenedmetadata import opcodemaps
import hashlib

def payloadpairs(tree):
    pairs = set()
    for call in walk(tree):
        if call.tag != 'call' or len(call['args']) < 5:
            continue
        a, b = map(unparen, call['args'][3:5])
        if a.tag == b.tag == 'lit' and isinstance(a['value'], bytes) and isinstance(b['value'], bytes) and (len(a['value']) > 100) and (10 < len(b['value']) < 256):
            pairs.add((a['value'], b['value']))
    return pairs

def sourcemanifests(tree):
    integers = {x['value'] for x in walk(tree) if x.tag == 'lit' and type(x['value']) == int and (0 < x['value'] < m2)}
    integers.add(5381)
    blobs = {x['value'] for x in walk(tree) if x.tag == 'lit' and isinstance(x['value'], bytes) and (9 < len(x['value']) < 16000) and any((v >= 128 for v in x['value']))}
    results = []
    for blob in blobs:
        for seed in integers:
            if not 1 <= (blob[0] - seed * 48271 % m2 % 256) % 256 <= 100:
                continue
            try:
                manifest = parsecallbackmanifest(blob, seed)
            except programerror:
                continue
            results.append((manifest, seed, blob))
    return results

def probecontainers(tree):
    literals = {x['value'] for x in walk(tree) if x.tag == 'lit' and type(x['value']) == int and (0 < x['value'] < m2)}
    results = []
    unresolved = []
    for payload, descriptor in payloadpairs(tree):
        try:
            cipher = base64.a85decode(descriptor)
        except (ValueError, OverflowError):
            continue
        if not cipher:
            continue
        seeds = [v for v in literals if v % 256 == (cipher[0] - 1) % 256]
        if len(seeds) > 128:
            raise programerror('descriptor candidate seed budget exceeded')
        for seed in seeds:
            for increment in range(256):
                state = seed
                plain = bytearray()
                h = 5381
                hashes = []
                for i, c in enumerate(cipher, 1):
                    b = (c - state % 256) % 256
                    state = (state * 48271 + c + increment + i % 251) % m2
                    plain.append(b)
                    h = (h * 33 + b) % m2
                    hashes.append(h)
                for length in range(max(1, len(plain) - 3), len(plain) + 1):
                    try:
                        r = reader(bytes(plain[:length]))
                        header = r.array(9)
                        root = r.uint()
                        r.finish()
                        if root != 1 or header[8] != 1 or header[0] != 1:
                            continue
                        if hashes[length - 1] not in literals:
                            continue
                        data = section(payload, *header[:3], header[5], header[6], header[3])
                        try:
                            proto = parseprototype(data)
                        except programerror as error:
                            unresolved.append({'header': header, 'reason': str(error)})
                            continue
                        results.append({'payload': payload, 'descriptor': descriptor, 'header': header, 'prototype': proto, 'descriptor_codec': {'seed': seed, 'increment': increment, 'length': length, 'checksum': hashes[length - 1]}})
                    except programerror:
                        continue
    return (results, unresolved)

def extractflatprogram(tree):
    containers, unresolved = probecontainers(tree)
    if len(containers) != 1:
        reason = unresolved[0]['reason'] if unresolved else 'descriptor not recognized'
        raise programerror('flattened program container unresolved: ' + reason)
    program = containers[0]
    maps = opcodemaps(tree)
    manifests = sourcemanifests(tree)
    choices = []
    for mapping in maps:
        try:
            blocks, edges, frontiers, undecoded = decodesuccessorchain(program['prototype'], program['header'], mapping)
        except programerror:
            continue
        root = blocks[0]['instructions'][0]['opcode']
        for manifest, seed, blob in manifests:
            if root in manifest:
                choices.append((mapping, blocks, edges, frontiers, undecoded, manifest))
    if len(choices) != 1:
        raise programerror('opcode map and callback manifest do not uniquely match the program')
    mapping, blocks, edges, frontiers, undecoded, manifest = choices[0]
    program.update({'decoded_blocks': blocks, 'recovered_edges': edges, 'unresolved_edges': frontiers, 'undecoded_block_pcs': undecoded, 'callback_manifest': manifest, 'opcode_map': mapping, 'payload_sha256': hashlib.sha256(program['payload']).hexdigest(), 'entry_key': blocks[0]['key']})
    return program
