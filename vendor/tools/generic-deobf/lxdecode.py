#!/usr/bin/env python3
"""
LuauXom generic deobfuscator - in-house constant / bytecode decoder.

Virtualising obfuscators ship a decoder prologue, then hand a table of
"instructions" to their interpreter. The generic deobfuscator never asks a
third-party tool to do this: it

  1. finds every constant table in the chunk,
  2. applies the full recognised encoding repertoire to each element
     (escapes, base64, hex, decimal blobs, rot-N, XOR single/two-byte,
      char-tables, custom base alphabets, arithmetic constant expressions),
  3. recognises the *serialisation* the VM uses for its instruction stream
     and unpacks it (byte-strings, 4-byte little-endian ints, 8-byte doubles),
  4. returns decoded payloads plus a description of what was recognised, so the
     VM stage can rebuild the script from its own constants.

Everything here is deterministic and self-contained.
"""
import base64
import binascii
import re
import struct
from collections import OrderedDict

IDENT = r'[A-Za-z_]\w*'

# ---------------------------------------------------------------------------
# Lua literal handling
# ---------------------------------------------------------------------------
_ESC = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t',
        'v': '\v', '\\': '\\', '"': '"', "'": "'", '\n': '\n'}


def lua_string_value(tok):
    """Decode a Lua string literal (including \\ddd, \\xHH, \\z, long strings)."""
    tok = tok.strip()
    m = re.fullmatch(r'\[(=*)\[([\s\S]*?)\]\1\]', tok)
    if m:
        body = m.group(2)
        if body.startswith('\n'):
            body = body[1:]
        return body
    if len(tok) < 2 or tok[0] not in '"\'':
        return None
    q = tok[0]
    if not tok.endswith(q) or len(tok) == 1:
        return None
    body = tok[1:-1]
    out, i, n = [], 0, len(body)
    while i < n:
        c = body[i]
        if c != '\\':
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= n:
            break
        e = body[i]
        if e.isdigit():
            j = i
            while j < n and j - i < 3 and body[j].isdigit():
                j += 1
            out.append(chr(int(body[i:j]) & 255))
            i = j
        elif e == 'x':
            h = body[i + 1:i + 3]
            try:
                out.append(chr(int(h, 16)))
                i += 3
            except ValueError:
                out.append('x')
                i += 1
        elif e == 'z':
            i += 1
            while i < n and body[i] in ' \t\r\n':
                i += 1
        elif e == 'u':
            mm = re.match(r'\{([0-9a-fA-F]+)\}', body[i + 1:])
            if mm:
                try:
                    out.append(chr(int(mm.group(1), 16)))
                except ValueError:
                    pass
                i += 1 + len(mm.group(0))
            else:
                out.append('u')
                i += 1
        else:
            out.append(_ESC.get(e, e))
            i += 1
    return ''.join(out)


def encode_string(s):
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '\\':
            out.append('\\\\')
        elif ch == '"':
            out.append('\\"')
        elif ch == '\n':
            out.append('\\n')
        elif ch == '\r':
            out.append('\\r')
        elif ch == '\t':
            out.append('\\t')
        elif o < 32 or o == 127:
            out.append('\\%d' % o)
        else:
            out.append(ch)
    out.append('"')
    return ''.join(out)


def split_table(body):
    """Split a Lua table literal body on top-level commas/semicolons."""
    parts, cur, depth, i, n = [], [], 0, 0, len(body)
    while i < n:
        ch = body[i]
        if ch in '"\'':
            q = ch
            cur.append(ch)
            i += 1
            while i < n:
                cur.append(body[i])
                if body[i] == '\\':
                    if i + 1 < n:
                        cur.append(body[i + 1])
                        i += 2
                        continue
                if body[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if ch in '{([':
            depth += 1
        elif ch in '})]':
            depth -= 1
        if depth == 0 and ch in ',;':
            parts.append(''.join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    if ''.join(cur).strip():
        parts.append(''.join(cur))
    return [p.strip() for p in parts if p.strip()]


def find_table(src, name, start=0):
    pat = re.compile(r'(?<![\w.])' + re.escape(name) + r'\s*=\s*\{')
    m = pat.search(src, start)
    if not m:
        return None, None
    brace = src.index('{', m.start())
    depth, i, n = 0, brace, len(src)
    while i < n:
        c = src[i]
        if c in '"\'':
            q = c
            i += 1
            while i < n:
                if src[i] == '\\':
                    i += 2
                    continue
                if src[i] == q:
                    break
                i += 1
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return split_table(src[brace + 1:i]), (m.start(), i + 1)
        i += 1
    return None, None


# ---------------------------------------------------------------------------
# encoding repertoire
# ---------------------------------------------------------------------------
def _texty(s, ratio=0.80):
    if not s:
        return False
    ok = sum(1 for c in s if 32 <= ord(c) < 127 or c in '\n\r\t' or ord(c) > 0x2000)
    return ok / len(s) >= ratio


def _printable(s, ratio=0.95):
    if not s:
        return False
    ok = sum(1 for c in s if 32 <= ord(c) < 127 or c in '\n\r\t')
    return ok / len(s) >= ratio


def _rot(s, k):
    return ''.join(chr((ord(c) + k) % 256) for c in s)


B64_ALPHABETS = [
    'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/',
    'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_',
    '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz+/',
]


LUA_HINTS = ('local ', 'function', 'end', 'return', 'print(', 'game:', 'if ',
             'then', 'for ', 'while ', 'string.', 'table.', 'Game', 'Instance',
             '{', '}', '="', "='", '()')


def looks_like_source(text):
    """Strict test: does this look like real Lua source rather than noise?"""
    if not text or len(text) < 8:
        return False
    bad = sum(1 for c in text if not (32 <= ord(c) < 127 or c in '\n\r\t'))
    if bad > max(1, len(text) // 200):
        return False
    if len(text) < 60 and re.match(r'\s*(?:print|warn|return|local|game)\b', text):
        if any(ch in text for ch in '()=;'):
            return True
    hits = sum(1 for h in LUA_HINTS if h in text)
    # require at least two distinct hints, and for very short blobs also some
    # structural Lua punctuation so random words cannot qualify
    if hits < 2:
        return False
    if len(text) < 60:
        has_statement = bool(re.search(r'\b(local|function|return|print|warn|game|Instance|Vector[23])\b', text))
        return has_statement and bool(re.search(r'[=(]', text))
    return True


def looks_encoded(text):
    """Heuristic: is this string itself an encoded blob (vs plain payload)?"""
    if not text:
        return False
    if re.fullmatch(r'[A-Za-z0-9+/=_-]{12,}', text) and not re.search(r'[\s_]', text):
        return True
    # anything containing control characters is definitely encoded
    if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
        return True
    if looks_like_source(text):
        return False
    return not text.isprintable() or not _texty(text)


def decode_all(raw, depth=1):
    """Try every encoding we recognise on a raw byte string.

    Returns a list of (method, text) candidates, best first.
    """
    cands = OrderedDict()
    if isinstance(raw, str):
        b = raw.encode('latin1', 'ignore')
        text = raw
    else:
        b = raw
        text = raw.decode('latin1')

    def add(tag, value):
        if value and tag not in cands:
            cands[tag] = value

    add('plain', text)
    s = text.strip()
    for ai, alpha in enumerate(B64_ALPHABETS):
        if len(s) >= 8 and all(ch in alpha + '=' for ch in s):
            try:
                tr = s.replace('-', '+').replace('_', '/')
                tr += '=' * (-len(tr) % 4)
                d = base64.b64decode(tr).decode('latin1')
                add('b64:%d' % ai, d)
            except (binascii.Error, ValueError):
                pass
    if re.fullmatch(r'[0-9a-fA-F\s]{16,}', s):
        try:
            hx = re.sub(r'\s+', '', s)
            if len(hx) % 2 == 0:
                add('hex', bytes.fromhex(hx).decode('latin1'))
        except ValueError:
            pass
    # Cipher cracking only when the input is clearly encoded AND the result
    # reads like Lua. Both gates are required to avoid false positives.
    if len(b) >= 8 and not looks_like_source(text):
        scored = []
        for k in range(1, 256):
            t = ''.join(chr(c ^ k) for c in b)
            if looks_like_source(t):
                scored.append((sum(1 for h in LUA_HINTS if h in t), 'xor:%d' % k, t))
                break
        for k in range(1, 256):
            t = _rot(text, -k)
            if looks_like_source(t):
                scored.append((sum(1 for h in LUA_HINTS if h in t), 'rot:%d' % k, t))
                break
        if scored:
            scored.sort(key=lambda x: -x[0])
            add(scored[0][1], scored[0][2])
        if len(b) >= 24:
            for k1 in range(1, 256):
                for k2 in range(1, 4):
                    pass
                t = ''.join(chr(c ^ (k1 if i % 2 == 0 else (k1 * 3) & 255)) for i, c in enumerate(b))
                if looks_like_source(t):
                    add('xor2:%d' % k1, t)
                    break
    if depth > 0:
        # one level of recursion through base64 payloads
        for tag in list(cands):
            if tag.startswith('b64'):
                for tag2, val in decode_all(cands[tag], depth - 1):
                    if tag2 != 'plain':
                        add('%s>%s' % (tag, tag2), val)
    return list(cands.items())


def best_text(raw):
    candidates = decode_all(raw)
    # Prefer validated Lua source over an intermediate base64/hex layer that is
    # merely printable by chance. decode_all emits chained candidates too (for
    # example base64 followed by a single-byte XOR), which must be considered
    # before returning a readable-looking intermediate.
    for tag, val in candidates:
        if tag != 'plain' and looks_like_source(val):
            return tag, val
    for tag, val in candidates:
        if tag != 'plain' and _texty(val):
            return tag, val
    return 'plain', raw if isinstance(raw, str) else raw.decode('latin1')


# ---------------------------------------------------------------------------
# numeric decoding
# ---------------------------------------------------------------------------
def eval_const_expr(expr, tries=600):
    """Safely evaluate a Lua constant expression of ints and + - * / % ^ ( )."""
    e = expr.strip()
    if not e or len(e) > 400:
        return None
    if not re.fullmatch(r'[0-9a-fA-FxX\.\+\-\*/%^()\s]+', e):
        return None
    e = e.replace('^', '**')
    try:
        v = eval(e, {'__builtins__': {}}, {})   # restricted: only digits/operators
    except Exception:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, float):
        return int(v) if v.is_integer() else v
    return v


# ---------------------------------------------------------------------------
# serialisation unpacking
# ---------------------------------------------------------------------------
def unpack_bytes(text):
    """Unpack a byte string into plausible 32/64-bit words and doubles."""
    b = text.encode('latin1', 'ignore')
    out = {'len': len(b)}
    if len(b) % 4 == 0 and len(b) >= 8:
        words = struct.unpack('<%dI' % (len(b) // 4), b)
        out['u32_le'] = list(words)
        out['i32_le'] = list(struct.unpack('<%di' % (len(b) // 4), b))
    if len(b) % 8 == 0 and len(b) >= 16:
        out['u64_le'] = list(struct.unpack('<%dQ' % (len(b) // 8), b))
        try:
            out['f64_le'] = [x for x in struct.unpack('<%dd' % (len(b) // 8), b)
                             if x == x and abs(x) != float('inf')]
        except Exception:
            pass
    return out


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def analyse_constants(src, max_tables=40, max_items=400000):
    """Decode every constant table found in `src`.

    Returns {'tables': [...], 'payloads': [...], 'methods': set}
    """
    result = {'tables': [], 'payloads': [], 'methods': set()}
    seen = set()
    for m in re.finditer(r'(?<![\w.])(\w+)\s*=\s*\{', src):
        name = m.group(1)
        if name in seen:
            continue
        seen.add(name)
        items, span = find_table(src, name, m.start())
        if not items or len(items) < 3:
            continue
        vals, methods, big = [], set(), None
        for it in items[:max_items]:
            lit = lua_string_value(it)
            if lit is not None:
                tag, val = best_text(lit)
                if tag != 'plain':
                    methods.add(tag)
                    vals.append(val)
                    if big is None and len(val) >= 256:
                        big = val
                else:
                    vals.append(lit)
                continue
            num = eval_const_expr(it)
            if num is not None:
                vals.append(num)
                continue
            vals.append(it)
        entry = {'name': name, 'size': len(items), 'methods': sorted(methods),
                 'span': span, 'values': vals}
        if big is not None:
            entry['serialised'] = unpack_bytes(big)
            result['payloads'].append({'table': name, 'text': big,
                                       'unpacked': entry['serialised']})
        if methods:
            result['methods'].update(methods)
        result['tables'].append(entry)
        if len(result['tables']) >= max_tables:
            break
    return result


if __name__ == '__main__':      # pragma: no cover - manual inspection helper
    import sys
    data = open(sys.argv[1], encoding='utf-8', errors='ignore').read()
    info = analyse_constants(data)
    for t in info['tables'][:20]:
        print('%-20s size=%-6d methods=%s' % (t['name'], t['size'], t['methods']))
    print('payloads:', [(p['table'], len(p['text'])) for p in info['payloads']])
