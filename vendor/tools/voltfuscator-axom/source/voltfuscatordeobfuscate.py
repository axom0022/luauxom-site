from __future__ import annotations
import argparse
import base64
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path as path2
if __name__ == '__main__':
    sys.modules.setdefault('voltfuscatordeobfuscate', sys.modules[__name__])
version = '0.5.0'
outputheader = '--[[\n\ndeobfuscated by Axomic voltfuscator deobfuscator\n\nour yt channel : https://youtube.com/@axos0022\n\nour discord servers:\n\nhttps://discord.gg/Sps39CydcZ\n\nhttps://discord.gg/hX4sbTbXyM\n\n]]\n\n'
maxinput = 32 * 1024 * 1024
id2 = '[A-Za-z_][A-Za-z_0-9]*'
idre = re.compile(id2)
longre = re.compile('\\[(=*)\\[')
numberre = re.compile('(?:0[xX][0-9a-fA-F]+(?:\\.(?!\\.)[0-9a-fA-F]*)?(?:[pP][+-]?\\d+)?|0[bB][01]+|\\d+(?:\\.(?!\\.)\\d*)?(?:[eE][+-]?\\d+)?)')

class decodeerror(ValueError):
    pass

@dataclass
class token2:
    kind: str
    text: str
    start: int
    end: int
    value: object = None

def integer(text):
    return int(text, 16 if text.lower().startswith('0x') else 2 if text.lower().startswith('0b') else 10)

def stringbytes(text):
    if text.startswith('['):
        m = re.match('\\[(=*)\\[', text)
        body = text[m.end():-len(m[1]) - 2]
        body = body.replace('\r\n', '\n').replace('\r', '\n')
        if body.startswith('\n'):
            body = body[1:]
        return body.encode('utf-8')
    out = bytearray()
    i = 1
    escapes = {'a': 7, 'b': 8, 'f': 12, 'n': 10, 'r': 13, 't': 9, 'v': 11, '\\': 92, '"': 34, "'": 39}
    while i < len(text) - 1:
        c = text[i]
        i += 1
        if c != '\\':
            out.extend(c.encode('utf-8'))
            continue
        c = text[i]
        i += 1
        if c in escapes:
            out.append(escapes[c])
        elif c.isdigit():
            m = re.match('\\d{0,2}', text[i:])
            digits = c + m[0]
            v = int(digits)
            if v > 255:
                raise decodeerror('Lua decimal escape exceeds 255')
            out.append(v)
            i += len(m[0])
        elif c == 'x':
            out.append(int(text[i:i + 2], 16))
            i += 2
        elif c == 'z':
            while i < len(text) - 1 and text[i].isspace():
                i += 1
        elif c in '\r\n':
            if c == '\r' and text[i:i + 1] == '\n':
                i += 1
            out.append(10)
        elif c == 'u' and text[i:i + 1] == '{':
            end = text.index('}', i)
            out.extend(chr(int(text[i + 1:end], 16)).encode('utf-8'))
            i = end + 1
        else:
            raise decodeerror(f'Unsupported Lua escape: \\{c}')
    return bytes(out)

def lex(source):
    tokens = []
    i = 0
    while i < len(source):
        start = i
        if source[i].isspace():
            i += 1
            while i < len(source) and source[i].isspace():
                i += 1
            continue
        comment = source.startswith('--', i)
        if comment:
            i += 2
        long = longre.match(source, i) if source[i:i + 1] == '[' else None
        if long:
            close = ']' + long[1] + ']'
            end = source.find(close, long.end())
            if end == -1:
                raise decodeerror(f'Unterminated long literal at {start}')
            i = end + len(close)
            if not comment:
                text = source[start:i]
                tokens.append(token2('string', text, start, i, stringbytes(text)))
            continue
        if comment:
            end = source.find('\n', i)
            i = len(source) if end < 0 else end + 1
            continue
        if source[i] in '"\'':
            q = source[i]
            i += 1
            while i < len(source):
                if source[i] == '\\':
                    i += 2
                elif source[i] == q:
                    i += 1
                    break
                else:
                    i += 1
            else:
                raise decodeerror(f'Unterminated string at {start}')
            text = source[start:i]
            tokens.append(token2('string', text, start, i, stringbytes(text)))
            continue
        m = numberre.match(source, i) if source[i].isdigit() else None
        if m:
            text = m[0]
            i += len(text)
            try:
                value = integer(text)
            except ValueError:
                value = None
            tokens.append(token2('number', text, start, i, value))
            continue
        m = idre.match(source, i)
        if m:
            text = m[0]
            i += len(text)
            tokens.append(token2('id', text, start, i))
            continue
        op = next((x for x in ('...', '..=', '//=', '==', '~=', '<=', '>=', '+=', '-=', '*=', '/=', '%=', '^=', '..', '//', '::', '->') if source.startswith(x, i)), source[i])
        i += len(op)
        tokens.append(token2('symbol', op, start, i))
    return tokens

def normalized(tokens):
    return ' '.join(('S' + str(i) + 'S' if t.kind == 'string' else str(t.value) if t.kind == 'number' and t.value is not None else t.text for i, t in enumerate(tokens)))

def require(pattern, text, label):
    m = re.search(pattern, text)
    if not m:
        raise decodeerror('Unsupported layout: cannot identify ' + label)
    return m

def djb(data, seed=5381):
    for b in data:
        seed = (seed * 33 + b) % 2147483647
    return seed

def varints(data, shift, multiplier, signed=False):
    values = []
    acc, scale = (0, 1)
    for b in data:
        digit = (b - 33 - shift) * multiplier % 84
        acc += digit % 42 * scale
        if acc > 2147483646 or scale > 2147483647:
            raise decodeerror('Base42 integer overflow')
        if digit >= 42:
            scale *= 42
        else:
            values.append(acc // 2 if acc % 2 == 0 else -(acc + 1) // 2) if signed else values.append(acc)
            acc, scale = (0, 1)
    if scale != 1 or acc:
        raise decodeerror('Truncated base42 stream')
    return values

def ascii85(data):
    if len(data) % 5:
        raise decodeerror('Base85 record length is not divisible by five')
    out = bytearray()
    for i in range(0, len(data), 5):
        n = 0
        for b in data[i:i + 5]:
            if not 33 <= b <= 117:
                raise decodeerror('Invalid base85 digit')
            n = n * 85 + b - 33
        if n >= 2 ** 32:
            raise decodeerror('Base85 block overflow')
        out.extend(n.to_bytes(4, 'big'))
    return bytes(out)

def decryptrecord(cipher, key, salt, seed, multiplier, increment):
    state = (key + seed + salt) % 65521
    checksum = (key + seed + salt) % 2147483647
    plain = bytearray()
    for i, c in enumerate(cipher):
        state = (state * multiplier + increment + i) % 65521
        b = (c - state % 256) % 256
        state = (state + c) % 65521
        plain.append(b)
        if i < 4 or i >= 8:
            checksum = (checksum * 33 + b) % 2147483647
        if i == 3:
            length = int.from_bytes(plain, 'little')
            if not 0 <= len(cipher) - 8 - length <= 3:
                raise decodeerror('Record length validation failed')
    if len(plain) < 8:
        raise decodeerror('Record is too short')
    length = int.from_bytes(plain[:4], 'little')
    if int.from_bytes(plain[4:8], 'little') != checksum:
        raise decodeerror('Record checksum validation failed')
    return bytes(plain[8:8 + length])

def lualiteral(data):
    parts = ['"']
    for b in data:
        if b in (34, 92):
            parts.append('\\' + chr(b))
        elif b == 10:
            parts.append('\\n')
        elif b == 13:
            parts.append('\\r')
        elif b == 9:
            parts.append('\\t')
        elif 32 <= b < 127:
            parts.append(chr(b))
        else:
            parts.append('\\%03d' % b)
    return ''.join(parts) + '"'

def printable(data):
    return bool(data) and sum((b in (9, 10, 13) or 32 <= b < 127 for b in data)) / len(data) >= 0.9

def discover(source, tokens):
    code = normalized(tokens)
    m = require('local (\\w+) = \\( (\\w+) \\+ (\\d+) \\+ \\( (\\w+) or 0 \\) \\) % 65521 ; local (\\w+) = \\( \\2 \\+ (\\d+) \\+ \\( \\4 or 0 \\) \\) % 2147483647', code, 'record decoder')
    state, key, seed, saltvar, hashvar, hashseed = m.groups()
    if seed != hashseed:
        raise decodeerror('Different state/hash seeds are not supported')
    end = require('return (\\w+) , function \\( (\\w+) \\) ' + re.escape(saltvar) + ' = \\2 end end end', code[m.end():], 'decoder boundary')
    decoder = code[m.start():m.end() + end.end()]
    stream = require(re.escape(state) + ' = \\( ' + re.escape(state) + ' \\* (\\d+) \\+ (\\d+) \\+ (\\w+) \\) % 65521', decoder, 'stream constants')
    fields = re.findall('(\\w+) = (\\w+) \\. (\\w+) ; if # \\1 ~= (\\d+)', decoder)
    if len(fields) != 2:
        raise decodeerror('Expected index and data fields')
    indexfield, indexlen = (fields[0][2], int(fields[0][3]))
    datafield, datalen = (fields[1][2], int(fields[1][3]))
    im = require('local (\\w+) = \\( \\( \\w+ - 33 - (\\d+) \\) \\* (\\d+) \\) % 84', decoder, 'index codec')
    modulus = int(require('local \\w+ = \\w+ % (\\d+) ; local \\w+ = \\(', decoder, 'index packing')[1])
    check = require('if \\w+ ~= nil or \\w+ ~= 1 or \\w+ ~= 0 or \\w+ ~= (\\d+) or \\w+ ~= (\\d+) or \\w+ ~= (\\d+) then', decoder, 'index integrity checks')
    fieldstovalues = {}
    for i in range(len(tokens) - 2):
        if tokens[i].kind == 'id' and tokens[i + 1].text == '=' and (tokens[i + 2].kind == 'string'):
            fieldstovalues.setdefault(tokens[i].text, []).append(tokens[i + 2].value)

    def field(name, length):
        choices = [b for b in fieldstovalues.get(name, []) if len(b) == length]
        if len(choices) != 1:
            raise decodeerror('Missing or ambiguous encoded field ' + name)
        return choices[0]
    indexdata = field(indexfield, indexlen)
    blob = field(datafield, datalen)
    count, total, indexhash = map(int, check.groups())
    if djb(indexdata) != indexhash:
        raise decodeerror('Index checksum mismatch')
    if total != len(blob):
        raise decodeerror('Encoded data size mismatch')
    entries = varints(indexdata, int(im[2]), int(im[3]))
    if len(entries) != count * 2:
        raise decodeerror('Index count mismatch')
    records = {}
    offset = 0
    for k, length in zip(entries[::2], entries[1::2]):
        if k < 1 or k in records or length < 10 or length % 5 or (length >= modulus) or (offset + length > len(blob)):
            raise decodeerror('Malformed string index')
        records[k] = ascii85(blob[offset:offset + length])
        offset += length
    if offset != len(blob):
        raise decodeerror('Index does not consume encoded data')
    candidates = [0]
    dispatches = re.findall('return \\( \\{ \\[ (\\d+) \\] = \\w+ \\} \\)', code)
    if dispatches:
        candidates.append(int(dispatches[-1]))
    candidates.extend((int(x) for x in re.findall('return \\w+ , (\\d+) \\+', code)))
    return dict(seed=int(seed), multiplier=int(stream[1]), increment=int(stream[2]), index_field=indexfield, data_field=datafield, records=records, salts=list(dict.fromkeys(candidates)), code=code, index_count=count, index_checksum=indexhash)

def formatlua(tokens, replacements, assets):
    lines = ['-- Static decoded VM wrapper; NOT recovered original source.', '-- Input was never executed. Extracted byte strings are in assets/.']
    buf = []
    indent = 0
    blocks = []
    parendepth = 0
    functionheaders = []
    waitingfunction = False
    elseifheader = False

    def flush():
        nonlocal buf
        if buf:
            lines.append('    ' * max(indent, 0) + ' '.join(buf))
            buf = []
    for i, t in enumerate(tokens):
        if i in replacements:
            text = replacements[i]
            if text is None:
                continue
        elif t.kind == 'string':
            text = lualiteral(t.value)
            if len(t.value) > 256:
                text += ' --[[ extracted: ' + assets.get(i, 'byte string') + ' ]]'
        elif t.kind == 'number' and t.value is not None:
            text = str(t.value)
        else:
            text = t.text
        if text in ('end', 'until'):
            flush()
            if blocks:
                blocks.pop()
                indent = max(0, indent - 1)
        elif text in ('else', 'elseif'):
            flush()
            indent = max(0, indent - 1)
            elseifheader = text == 'elseif'
        elif text in ('local', 'return') and buf:
            flush()
        buf.append(text)
        if text == 'function':
            waitingfunction = True
        elif text == '(':
            parendepth += 1
            if waitingfunction:
                functionheaders.append(parendepth)
                waitingfunction = False
        elif text == ')':
            if functionheaders and functionheaders[-1] == parendepth:
                functionheaders.pop()
                flush()
                blocks.append('function')
                indent += 1
            parendepth -= 1
        elif text == 'then':
            flush()
            if not elseifheader:
                blocks.append('if')
            elseifheader = False
            indent += 1
        elif text in ('do', 'repeat'):
            flush()
            blocks.append(text)
            indent += 1
        elif text == 'else':
            flush()
            indent += 1
        elif text in ('end', ';'):
            flush()
    flush()
    return '\n'.join(lines) + '\n'

def numerictables(info, decoded):
    tables = {}
    pattern = 'local (\\w+) = \\{ \\} ; do local (\\w+) = (\\w+) \\( (\\d+) \\) ; local \\w+ = \\( S\\d+S \\) \\. byte ; for \\w+ = 1 , # \\2 , 7 do'
    for m in re.finditer(pattern, info['code']):
        key = int(m[4])
        if key not in decoded:
            continue
        data = decoded[key][0]
        if len(data) % 7:
            continue
        tables[m[1]] = {'pool_key': key, 'word_bytes': 7, 'endianness': 'little', 'values': [int.from_bytes(data[i:i + 7], 'little') for i in range(0, len(data), 7)]}
    return tables

def analyze(path, output, extrasalts=(), advanced=True):
    raw = path.read_bytes()
    if len(raw) > maxinput:
        raise decodeerror(f'Input exceeds {maxinput} bytes')
    try:
        source = raw.decode('utf-8-sig')
    except UnicodeDecodeError as e:
        raise decodeerror('Input must be UTF-8 Lua text') from e
    tokens = lex(source)
    info = discover(source, tokens)
    salts = list(dict.fromkeys(info['salts'] + list(extrasalts)))
    decoded = {}
    failures = []
    for key, cipher in info['records'].items():
        for salt in salts:
            try:
                value = decryptrecord(cipher, key, salt, info['seed'], info['multiplier'], info['increment'])
                decoded[key] = (value, salt)
                break
            except decodeerror:
                pass
        else:
            failures.append(key)
    if not decoded:
        raise decodeerror('No records validated; salt or codec is unsupported (try --salt)')
    output.mkdir(parents=True, exist_ok=True)
    (output / 'assets').mkdir(exist_ok=True)
    (output / 'strings').mkdir(exist_ok=True)
    calls = {}
    for i in range(len(tokens) - 3):
        a, b, c, d = tokens[i:i + 4]
        if a.kind == 'id' and b.text == '(' and (c.kind == 'number') and (c.value is not None) and (d.text == ')'):
            if i and tokens[i - 1].text in ('.', ':', 'function'):
                continue
            calls.setdefault(a.text, []).append((i, c.value))
    aliases = {name: items for name, items in calls.items() if items and all((k in decoded for value2, k in items))}
    aliases = {name: items for name, items in aliases.items() if len({k for value2, k in items}) >= 2}
    replacements = {}
    replaced = 0
    for name, items in aliases.items():
        for i, key in items:
            value = decoded[key][0]
            replacements[i] = lualiteral(value)
            for j in range(i + 1, i + 4):
                replacements[j] = None
            replaced += 1
    tables = numerictables(info, decoded)
    constantreferences = 0
    for i in range(len(tokens) - 3):
        a, b, c, d = tokens[i:i + 4]
        if a.text in tables and b.text == '[' and (c.kind == 'number') and isinstance(c.value, int) and (d.text == ']'):
            values = tables[a.text]['values']
            if 1 <= c.value <= len(values) and (i + 4 == len(tokens) or tokens[i + 4].text not in ('=', '+=', '-=', '*=', '/=', '%=', '^=', '..=')):
                replacements[i] = str(values[c.value - 1])
                for j in range(i + 1, i + 4):
                    replacements[j] = None
                constantreferences += 1
    (output / 'numeric_tables.json').write_text(json.dumps(tables, indent=2) + '\n')
    records = []
    for key, (value, salt) in sorted(decoded.items()):
        filename = f'strings/{key}.bin'
        (output / filename).write_bytes(value)
        rec = {'key': key, 'salt': salt, 'length': len(value), 'sha256': hashlib.sha256(value).hexdigest(), 'base64': base64.b64encode(value).decode(), 'lua': lualiteral(value), 'file': filename}
        try:
            rec['utf8'] = value.decode('utf-8')
        except UnicodeDecodeError:
            pass
        records.append(rec)
    (output / 'strings.json').write_text(json.dumps(records, indent=2, ensure_ascii=True) + '\n')
    (output / 'strings.txt').write_text('\n'.join((f'{key}\t{salt}\t{lualiteral(value)}' for key, (value, salt) in sorted(decoded.items()))) + '\n')
    assetmap = {}
    assetinfo = []
    fieldvalues = {tokens[i].text: tokens[i + 2].value for i in range(len(tokens) - 2) if tokens[i + 1].text == '=' and tokens[i + 2].kind == 'string'}
    for i, t in enumerate(tokens):
        if t.kind == 'string' and len(t.value) > 256:
            filename = f'assets/literal_{i:06d}.bin'
            (output / filename).write_bytes(t.value)
            assetmap[i] = filename
            assetinfo.append({'file': filename, 'length': len(t.value), 'source_offset': t.start, 'sha256': hashlib.sha256(t.value).hexdigest(), 'kind': 'encoded_index' if t.value == fieldvalues.get(info['index_field']) else 'encoded_records' if t.value == fieldvalues.get(info['data_field']) else 'literal'})
    (output / 'decoded_vm.lua').write_text(formatlua(tokens, replacements, assetmap))
    report = {'tool_version': version, 'input': path.name, 'input_sha256': hashlib.sha256(raw).hexdigest(), 'detected_version': (re.search('Voltfuscator v([\\d.]+)', source) or [None, 'unknown'])[1], 'status': 'static_layers_decoded' if not failures else 'partial', 'original_source_recovered': False, 'input_executed': False, 'codec': {k: info[k] for k in ('seed', 'multiplier', 'increment', 'index_field', 'data_field', 'index_count', 'index_checksum')}, 'salts_tried': salts, 'salts_validated': sorted({salt for value2, salt in decoded.values()}), 'records_total': len(info['records']), 'records_decoded': len(decoded), 'failed_keys': failures, 'decoder_alias_candidates': sorted(aliases), 'calls_replaced': replaced, 'numeric_tables_decoded': len(tables), 'constant_references_replaced': constantreferences, 'assets': assetinfo, 'limitations': ['VM bytecode and its interpreter remain; this is not original-source decompilation.', 'Alias detection is heuristic and does not prove lexical binding; decoded_vm.lua is an analysis artifact, not a verified executable.', 'Data-dependent runtime values and VM payload decryption are not reconstructed; extracted payload literals may remain encoded.']}
    if advanced:
        from advancedanalysis import runadvanced
        report['advanced'] = runadvanced(output)
        report['status'] = 'partial_devirtualization_analysis'
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    return report

class recoveryincomplete(decodeerror):
    pass

def recoverscript(path, extrasalts=()):
    import tempfile
    from luaast import parser2, binder2
    from programdecode import extractprograms, programerror
    from sourcerecovery import recoverstraightline
    with tempfile.TemporaryDirectory(prefix='volt-recovery-') as tmp:
        report = analyze(path2(path), path2(tmp), extrasalts, advanced=True)
        native = report.get('advanced', {}).get('native_program_decode', {})
        blocks = native.get('decoded_block_count', 0)
        try:
            wrapper = path2(tmp) / 'decrypted_wrapper.lua'
            if not wrapper.exists():
                raise programerror('no recognized program wrapper')
            tree = parser2(wrapper.read_text()).parse()
            binder2().block(tree)
            if report.get('failed_keys'):
                raise programerror('unresolved outer string records')
            programs, errors = extractprograms(tree)
            if len(programs) > 1:
                raise programerror('encrypted program layout is ambiguous')
            if programs:
                if errors:
                    raise programerror('; '.join(errors))
                program = programs[0]
                if len(program['prototype']['blocks']) == 1:
                    return recoverstraightline(tree, program)
                from pathrecovery import recoverconcretepath
                return recoverconcretepath(tree, program)[0]
            from statetickets import decodestatetickets
            state = decodestatetickets(tree)
            if state['failed_calls'] or not state['contexts_authenticated']:
                raise programerror('flattened loader admission or state tickets unresolved')
            from loadercontracts import loaderdigest, ultracontracts
            kind = ultracontracts.get(loaderdigest(tree))
            if kind is None:
                raise programerror('flattened loader ABI, nested prototypes and general CFG lifting remain unsupported')
            from containerprobe import extractflatprogram
            from delegaterecovery import recoverdelegate, recoverboxeddelegate
            program = extractflatprogram(tree)
            return (recoverdelegate if kind == 'direct-frame' else recoverboxeddelegate)(tree, program)
        except programerror as error:
            raise recoveryincomplete(f'Original-program recovery is incomplete ({blocks} serialized blocks decoded): {error}. No output file was written.') from error

def main(argv=None):
    parser = argparse.ArgumentParser(description='Recover one readable original Lua script or fail without exporting analysis artifacts.')
    parser.add_argument('input', type=path2, help='One obfuscated Lua/Luau/text file')
    parser.add_argument('-o', '--output', type=path2, default=path2('readable.lua'), help='Single recovered script path (default: readable.lua)')
    parser.add_argument('--salt', action='append', default=[], type=lambda s: int(s, 0), help='Additional effective salt, decimal or 0xHEX; repeatable')
    parser.add_argument('--force', action='store_true', help='Allow replacing an existing output file, only after recovery succeeds')
    parser.add_argument('--require-full', action='store_true', help='Compatibility option: full original-program recovery is now always required')
    parser.add_argument('--version', action='version', version=version)
    args = parser.parse_args(argv)
    if not args.input.is_file():
        parser.error('Input must be one existing file, not a directory')
    if args.output.suffix.lower() not in ('.lua', '.luau'):
        parser.error('Output must be a .lua or .luau file')
    if args.input.resolve() == args.output.resolve():
        parser.error('Output must not overwrite the input')
    if args.output.exists() and (not args.force):
        parser.error('Output already exists; choose another path or use --force')
    try:
        source = recoverscript(args.input, args.salt)
        if not isinstance(source, str) or not source.strip():
            raise recoveryincomplete('No recovered original script; no output file was written.')
        while source.startswith(outputheader):
            source = source[len(outputheader):]
        source = outputheader + source
        from luaast import parser2
        parser2(source).parse()
        mode = 'w' if args.force else 'x'
        with args.output.open(mode, encoding='utf-8', newline='\n') as f:
            f.write(source)
    except recoveryincomplete as e:
        print(f'RECOVERY INCOMPLETE: {e}', file=sys.stderr)
        return 2
    except (decodeerror, OSError, ValueError) as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 1
    print(f'Recovered script: {args.output}')
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
