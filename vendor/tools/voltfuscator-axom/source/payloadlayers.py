import hashlib
from luaast import walk
from staticpasses import unparen, number

def decodedirectory(blob, threshold, radix, offset):
    entries = []
    i = 0
    while i < len(blob):
        start = i
        size = 0
        scale = 1
        for value2 in range(12):
            if i >= len(blob):
                raise ValueError('truncated prefix')
            b = blob[i]
            i += 1
            if b >= threshold:
                digit = b - threshold
                if not 0 <= digit < radix:
                    raise ValueError('invalid continued digit')
                size += digit * scale
                scale *= radix
            else:
                digit = b - offset
                if not 0 <= digit < radix:
                    raise ValueError('invalid final digit')
                size += digit * scale
                break
        else:
            raise ValueError('prefix overflow')
        if size > len(blob) - i:
            raise ValueError('entry exceeds directory')
        entries.append({'prefix_offset': start, 'data_offset': i, 'length': size, 'bytes': blob[i:i + size]})
        i += size
    return entries

def extractdirectories(tree):
    codecs = set()
    for loop in walk(tree):
        if loop.tag != 'while':
            continue
        tests = []
        subtractions = []
        multipliers = []
        for x in walk(loop['body']):
            if x.tag == 'binary':
                a, b = (unparen(x['left']), unparen(x['right']))
                if a.tag == 'var' and b.tag == 'lit' and number(b['value']):
                    value = b['value']
                    if x['op'] == '>=':
                        tests.append((a.get('binding'), value))
                    if x['op'] == '-':
                        subtractions.append((a.get('binding'), value))
                    if x['op'] == '*':
                        multipliers.append(value)
        for binding, threshold in tests:
            offsets = [v for k, v in subtractions if k == binding and v < threshold]
            if (binding, threshold) not in subtractions:
                continue
            for offset in offsets:
                radix = threshold - offset
                if 2 <= radix <= 94 and radix in multipliers:
                    codecs.add((int(threshold), int(radix), int(offset)))
    blobs = {}
    for x in walk(tree):
        if x.tag == 'lit' and isinstance(x['value'], bytes) and (len(x['value']) > 256):
            blobs[hashlib.sha256(x['value']).hexdigest()] = x['value']
    found = []
    for digest, blob in blobs.items():
        for threshold, radix, offset in sorted(codecs):
            try:
                entries = decodedirectory(blob, threshold, radix, offset)
            except ValueError:
                continue
            if len(entries) < 2:
                continue
            found.append({'blob_sha256': digest, 'encoded_length': len(blob), 'codec': {'threshold': threshold, 'radix': radix, 'offset': offset}, 'entries': entries, 'validation': 'every prefix and entry is in bounds; directory consumes literal exactly', 'scope': 'literal_directory_not_verified_instruction_stream'})
    return found
