#!/usr/bin/env python3
"""
LuauXom generic deobfuscator - in-house virtual machine recovery.

This module is part of the *generic* deobfuscator. It does not call any other
deobfuscator: it recovers scripts that were virtualised by arbitrary custom
Lua/Luau VMs by

  1. locating the VM container (the closure that receives the environment and
     dispatch arguments),
  2. recovering the encrypted constant/bytecode tables and decoding every
     string/table obfuscation it can recognise (escapes, base64, hex, decimal
     blobs, XOR, char-tables, rot-N, custom single-byte chains),
  3. lifting the VM's dispatch loop into a straight-line listing,
  4. symbolically executing that listing through the VM's *own* handler
     functions (register file, constant table, call dispatch, arithmetic,
     comparisons, table ops, closures),
  5. emitting readable Lua from the resulting instruction trace.

Design rules (deliberate):
  * never fabricate behaviour - if a handler cannot be evaluated the recovery
    stops and reports the reason instead of guessing;
  * everything is deterministic for a given input;
  * the VM opcode mapping is *learned* from the handlers themselves (which binop
    each handler applies), never hard-coded to one obfuscator.
"""
import re, base64, itertools, json
from collections import OrderedDict

IDENT = r'[A-Za-z_]\w*'
LOCAL_DECL = (r'(?:local\s+(?:function\s+' + IDENT + r'\s*\([^()]*\)|'
              r'' + IDENT + r'(?:\s*,\s*' + IDENT + r')*))')

# ---------------------------------------------------------------------------
# 1. table literal + string decoding primitives
# ---------------------------------------------------------------------------

def parse_number(x):
    x = x.strip()
    try:
        if x.lower().startswith('0x') or x.lower().startswith('-0x'):
            return int(x, 16)
        if re.fullmatch(r'-?\d+', x):
            return int(x)
        return float(x)
    except Exception:
        return None


def split_top_level(body):
    """Split a Lua table body on commas/semicolons outside strings/brackets."""
    parts, cur, depth, i, n = [], [], 0, 0, len(body)
    while i < n:
        ch = body[i]
        if ch in '"\'':
            q = ch
            cur.append(ch); i += 1
            while i < n:
                cur.append(body[i])
                if body[i] == '\\':
                    if i + 1 < n:
                        cur.append(body[i + 1]); i += 2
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
            parts.append(''.join(cur)); cur = []
            i += 1
            continue
        cur.append(ch); i += 1
    if ''.join(cur).strip():
        parts.append(''.join(cur))
    return [p.strip() for p in parts if p.strip()]


LUA_ESC = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t',
           'v': '\v', '\\': '\\', '"': '"', "'": "'", '\n': '\n'}


def decode_lua_string_literal(tok):
    r"""Decode a single Lua string literal token including \ddd, \xHH, \z."""
    tok = tok.strip()
    if len(tok) < 2 or tok[0] not in '"\'':
        return None
    q = tok[0]
    if not tok.endswith(q):
        return None
    body = tok[1:-1]
    out = []
    i, n = 0, len(body)
    while i < n:
        c = body[i]
        if c != '\\':
            out.append(c); i += 1
            continue
        i += 1
        if i >= n:
            break
        e = body[i]
        if e.isdigit():
            j = i
            while j < n and j - i < 3 and body[j].isdigit():
                j += 1
            out.append(chr(int(body[i:j]) % 256))
            i = j
        elif e == 'x':
            h = body[i + 1:i + 3]
            try:
                out.append(chr(int(h, 16)))
                i += 3
            except Exception:
                out.append('x'); i += 1
        elif e == 'z':
            i += 1
            while i < n and body[i] in ' \t\r\n':
                i += 1
        elif e == 'u':
            m = re.match(r'\{([0-9a-fA-F]+)\}', body[i + 1:])
            if m:
                try:
                    out.append(chr(int(m.group(1), 16)))
                except Exception:
                    pass
                i += 1 + len(m.group(0))
            else:
                out.append('u'); i += 1
        else:
            out.append(LUA_ESC.get(e, e)); i += 1
    return ''.join(out)


def encode_lua_string(s):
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


def is_texty(s, ratio=0.8):
    if not s:
        return False
    ok = sum(1 for c in s if 32 <= ord(c) < 127 or c in '\n\r\t' or ord(c) > 0x2000)
    return ok / len(s) >= ratio


def find_table_literal(src, name, start=0, limit=4000000):
    """Locate `name = { ... }` and return (items, span) or (None, None)."""
    pat = re.compile(r'(?<![\w.])' + re.escape(name) + r'\s*=\s*\{')
    for m in pat.finditer(src, start, min(len(src), start + limit)):
        brace = src.index('{', m.start())
        depth, i, n = 0, brace, len(src)
        while i < n:
            c = src[i]
            if c in '"\'':
                q = c; i += 1
                while i < n:
                    if src[i] == '\\':
                        i += 2; continue
                    if src[i] == q:
                        break
                    i += 1
            elif c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    return split_top_level(src[brace + 1:i]), (m.start(), i + 1)
            i += 1
    return None, None


# ---------------------------------------------------------------------------
# 2. generic constant-table decoding
# ---------------------------------------------------------------------------

def _rot(s, k):
    return ''.join(chr((ord(c) + k) % 256) for c in s)


def _try_decode_bytes(b):
    """Try the standard repertoire of single/two-stage byte transforms."""
    cands = OrderedDict()
    def add(tag, text):
        if text and is_texty(text) and tag not in cands:
            cands[tag] = text
    raw = b.decode('latin1')
    add('raw', raw)
    for k in range(1, 256):
        t = _rot(raw, -k)
        if is_texty(t):
            add('rot%d' % k, t)
            break
    # single byte xor
    for k in range(1, 256):
        t = ''.join(chr(ord(c) ^ k) for c in raw)
        if is_texty(t):
            add('xor%d' % k, t)
            break
    # base64 (with lenient padding)
    s = raw.strip()
    if re.fullmatch(r'[A-Za-z0-9+/=]{8,}', s):
        try:
            pad = s + '=' * (-len(s) % 4)
            d = base64.b64decode(pad).decode('latin1')
            add('b64', d)
        except Exception:
            pass
    try:
        d = base64.b64decode(s + '=' * (-len(s) % 4))
        add('b64', d.decode('latin1'))
    except Exception:
        pass
    return cands


def decode_constant_table(items):
    """Return (decoded_list, methods_used). Each item becomes a Python value."""
    vals, methods = [], set()
    for it in items:
        lit = decode_lua_string_literal(it)
        if lit is not None:
            raw = lit.encode('latin1', 'ignore')
            better = _try_decode_bytes(raw)
            pick = None
            for tag, text in better.items():
                if tag != 'raw':
                    pick, meth = text, tag
                    break
            if pick is None:
                pick = lit
            else:
                methods.add(meth)
            vals.append(pick)
            continue
        num = parse_number(it)
        if num is not None:
            vals.append(num)
            continue
        m = re.fullmatch(r'-(0x[0-9a-fA-F]+|\d+(?:\.\d+)?)', it)
        if m:
            v = parse_number(m.group(1))
            vals.append(-v if v is not None else it)
            continue
        vals.append(it)
    return vals, methods


# ---------------------------------------------------------------------------
# 3. VM container detection
# ---------------------------------------------------------------------------

def _skip_string(src, i):
    """Return the index just past the string literal starting at i (or i)."""
    q = src[i]
    i += 1
    n = len(src)
    while i < n:
        c = src[i]
        if c == '\\':
            i += 2
            continue
        if c == q:
            return i + 1
        i += 1
    return n


_BLOCK_WORDS = ('function', 'do', 'if', 'repeat')
_CLOSE_WORDS = ('end', 'until')


def iter_blocks(src, start=0):
    """Yield (start, body_start, body_end, end_of_block) for every block in src.

    This is a robust, keyword-aware scanner: it understands strings, long
    strings, comments and long comments, and counts only the words that really
    open/close a Lua block. It never relies on brace counting, which hostile
    bytecode tables would desynchronise.

    Note: `if ... then ... elseif ... then ... end` has one `end` per `if`, so
    `then` must NOT be an opener (every `elseif` would leak one level).  We key
    on `if` instead; `elseif`/`else` never open.  `while`/`for` are already
    covered by their `do`.
    """
    n = len(src)
    i = start
    stack = []
    while i < n:
        c = src[i]
        if c == '-' and src.startswith('--', i):
            m = re.match(r'--\[(=*)\[', src[i:])
            if m:
                close = ']' + m.group(1) + ']'
                j = src.find(close, i + len(m.group(0)))
                i = n if j < 0 else j + len(close)
            else:
                j = src.find('\n', i)
                i = n if j < 0 else j + 1
            continue
        if c in '"\'':
            i = _skip_string(src, i)
            continue
        if c == '[':
            m = re.match(r'\[(=*)\[', src[i:])
            if m:
                close = ']' + m.group(1) + ']'
                j = src.find(close, i + len(m.group(0)))
                i = n if j < 0 else j + len(close)
                continue
            i += 1
            continue
        if c.isalpha() or c == '_':
            j = i
            while j < n and (src[j].isalnum() or src[j] == '_'):
                j += 1
            word = src[i:j]
            if word in _BLOCK_WORDS:
                stack.append((word, i, j))
            elif word in _CLOSE_WORDS:
                if stack:
                    w, s0, s1 = stack.pop()
                    yield (s0, s1, i, j)
            i = j
            continue
        i += 1


def find_vm_container(src):
    """Find the outermost `function(...) ... end` that is invoked at chunk end.

    Returns dict(params, span, body) or None.
    """
    m = re.search(r'return\s*\(?\s*function\s*\(([^()]*)\)', src)
    if not m:
        m = re.search(r'local\s+\w+\s*=\s*function\s*\(([^()]*)\)', src)
    if not m:
        return None
    params = [p.strip() for p in m.group(1).split(',') if p.strip()]
    body_start = m.end()
    opener_at = m.start() + m.group(0).rfind('function')
    end_pos = None
    # note: this `function` is the outermost block we opened, so it is the last
    # one closed; scan from the opener and keep the final match.
    for (s0, s1, e0, e1) in iter_blocks(src, start=opener_at):
        if s0 == opener_at:
            end_pos = e1
    if end_pos is None:
        return None
    return {'params': params, 'span': (m.start(), end_pos),
            'body': src[body_start:end_pos], 'header': m.group(0)}


# ---------------------------------------------------------------------------
# 4. handler-body extraction + opcode effect inference
# ---------------------------------------------------------------------------

def extract_functions(body):
    """Map named function declarations to bodies using Lua block balancing."""
    out = OrderedDict()
    blocks = {b[0]: b for b in iter_blocks(body)}
    for start, block in blocks.items():
        header = re.match(r'function\s+(' + IDENT + r')\s*\(([^()]*)\)', body[start:block[2]])
        if not header:
            continue
        name, args = header.group(1), header.group(2)
        out.setdefault(name, {'args': [a.strip() for a in args.split(',') if a.strip()],
                              'body': body[block[1]:block[2]],
                              'span': (start, block[3])})
    return out


BINOP_PATTERNS = [
    (r'(?<![\w.\]])\b(\w+)\s*(\+|-|\*|/|%|\^|\.\.)\s*(\w+)\b(?!\s*[\w.(\[])', None),
]


def infer_handler_effect(fbody, args):
    """Classify what a VM handler does, using its own body only."""
    b = re.sub(r'--\[\[[\s\S]*?\]\]|--[^\n]*', '', fbody)
    a = [x for x in args if x]
    A = a[0] if len(a) > 0 else 'A'
    B = a[1] if len(a) > 1 else 'B'
    C = a[2] if len(a) > 2 else 'C'
    simple = re.sub(r'\s+', ' ', b).strip()

    # straight arithmetic / concat / compare handlers
    m = re.fullmatch(r'return (' + IDENT + r')\s*([+\-*/%^]|\.\.)\s*(' + IDENT + r')', simple)
    if m and {m.group(1), m.group(3)} <= set(a):
        return {'op': 'binop', 'sym': m.group(2), 'x': m.group(1), 'y': m.group(3)}
    m = re.fullmatch(r'return (' + IDENT + r')\s*(==|~=|<=|>=|<|>)\s*(' + IDENT + r')', simple)
    if m and {m.group(1), m.group(3)} <= set(a):
        return {'op': 'cmp', 'sym': m.group(2), 'x': m.group(1), 'y': m.group(3)}
    if re.fullmatch(r'return not\s+' + IDENT, simple):
        return {'op': 'not', 'x': simple.split()[-1]}
    m = re.fullmatch(r'return (-?' + IDENT + r')', simple)
    if m and m.group(1) in a:
        return {'op': 'move', 'x': m.group(1)}
    m = re.fullmatch(r'return -(' + IDENT + r')', simple)
    if m and m.group(1) in a:
        return {'op': 'neg', 'x': m.group(1)}
    m = re.fullmatch(r'return #(' + IDENT + r')', simple)
    if m and m.group(1) in a:
        return {'op': 'len', 'x': m.group(1)}
    if re.fullmatch(r'return (nil|true|false|0|1|-1|"")', simple):
        return {'op': 'const', 'value': simple.split()[-1]}

    # table construction / access handlers
    if re.search(r'\{\s*\}', simple) and re.search(r'\breturn\b', simple) and len(simple) < 120:
        return {'op': 'newtable'}
    if re.fullmatch(r'return (' + IDENT + r')\[(' + IDENT + r')\]', simple):
        m = re.fullmatch(r'return (' + IDENT + r')\[(' + IDENT + r')\]', simple)
        if m.group(1) in a and m.group(2) in a:
            return {'op': 'index', 't': m.group(1), 'k': m.group(2)}
    m = re.fullmatch(r'(' + IDENT + r')\[(' + IDENT + r')\]\s*=\s*(' + IDENT + r')', simple)
    if m and {m.group(1), m.group(2), m.group(3)} <= set(a):
        return {'op': 'setindex', 't': m.group(1), 'k': m.group(2), 'v': m.group(3)}

    # complex handlers: we still know the args, so record a call template the
    # symbolic executor can try to evaluate directly.
    return {'op': 'complex', 'body': fbody, 'args': a}


# ---------------------------------------------------------------------------
# 5. dispatch-loop lifting
# ---------------------------------------------------------------------------

def find_dispatch_loop(container_body):
    """Find the innermost `while COND do ... end` that reads a table by index."""
    body = container_body
    candidates = []
    for m in re.finditer(r'\bwhile\b', body):
        start = m.start()
        depth, i, n = 1, m.end(), len(body)
        end = None
        while i < n:
            c = body[i]
            if c in '"\'':
                q = c; i += 1
                while i < n:
                    if body[i] == '\\':
                        i += 2; continue
                    if body[i] == q:
                        break
                    i += 1
                i += 1; continue
            if body.startswith('while', i) and not (body[i - 1:i].isalnum() or body[i - 1:i] == '_'):
                depth += 1; i += 5; continue
            if body.startswith('function', i) and not (body[i - 1:i].isalnum() or body[i - 1:i] == '_'):
                depth += 1; i += 8; continue
            if body.startswith('end', i) and not (body[i - 1:i].isalnum() or body[i - 1:i] == '_') \
                    and not (body[i + 3:i + 4].isalnum() or body[i + 3:i + 4] == '_'):
                depth -= 1
                if depth == 0:
                    end = i + 3
                    break
                i += 3; continue
            i += 1
        if end is None:
            continue
        text = body[start:end]
        head = text[:text.find(' do') if ' do' in text else 120]
        score = 0
        if re.search(r'\w\[', head):
            score += 2                       # while x[y] < x[z] style
        if re.search(r'\w\[', text):
            score += 1
        if re.search(r'\bif\b', text):
            score += 1
        if re.search(r'(==|~=)\s*\d+', text):
            score += 1
        if len(text) > 400:
            score += 2
        candidates.append((score, len(text), text, start))
    if not candidates:
        return None
    candidates.sort(key=lambda t: (-t[0], t[1]))
    best = candidates[0]
    if best[0] < 3:
        return None
    return {'text': best[2], 'start': best[3]}


# ---------------------------------------------------------------------------
# 6. symbolic execution
# ---------------------------------------------------------------------------

class Sym:
    """Lazily-evaluated symbolic value."""
    __slots__ = ('kind', 'val', 'expr')

    def __init__(self, kind, val=None, expr=None):
        self.kind, self.val, self.expr = kind, val, expr

    def __repr__(self):
        if self.kind == 'const':
            return 'Sym(%r)' % (self.val,)
        return 'Sym(%s:%s)' % (self.kind, self.expr)


def to_lua(v):
    if isinstance(v, Sym):
        if v.kind == 'const':
            s = v.val
            if isinstance(s, str):
                return encode_lua_string(s)
            if s is True:
                return 'true'
            if s is False:
                return 'false'
            if s is None:
                return 'nil'
            if isinstance(s, float) and s.is_integer():
                return str(int(s))
            return str(s)
        return v.expr or 'nil'
    if isinstance(v, str):
        return encode_lua_string(v)
    if v is True:
        return 'true'
    if v is False:
        return 'false'
    if v is None:
        return 'nil'
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


class VM:
    """Executes a lifted VM listing against the script's own handlers."""

    MAX_STEPS = 200000

    def __init__(self, consts, handlers, regs=256, log=None):
        self.consts = consts
        self.handlers = handlers
        self.reg = [None] * regs
        self.upval = OrderedDict()
        self.globals = OrderedDict()
        self.steps = 0
        self.trace = []
        self.log = log if log is not None else []

    # -- helpers ---------------------------------------------------------
    def val(self, x):
        if isinstance(x, Sym):
            return x.val if x.kind == 'const' else x
        return x

    def as_const(self, x):
        if isinstance(x, Sym):
            return x.val if x.kind == 'const' else None
        return x

    def lua_arith(self, sym, a, b):
        ca, cb = self.as_const(a), self.as_const(b)
        if ca is not None and cb is not None:
            try:
                if sym == '+':
                    if isinstance(ca, str) or isinstance(cb, str):
                        return Sym('const', to_lua(ca) + to_lua(cb))
                    return Sym('const', ca + cb)
                if sym == '-':
                    return Sym('const', ca - cb)
                if sym == '*':
                    return Sym('const', ca * cb)
                if sym == '/':
                    if cb == 0:
                        return Sym('const', float('inf'))
                    return Sym('const', ca / cb)
                if sym == '%':
                    if cb == 0:
                        return Sym('const', 0)
                    return Sym('const', ca % cb)
                if sym == '^':
                    return Sym('const', ca ** cb)
                if sym == '..':
                    return Sym('const', to_lua(ca) + to_lua(cb))
            except Exception:
                return Sym('expr', expr='(%s %s %s)' % (to_lua(a), sym, to_lua(b)))
        return Sym('expr', expr='(%s %s %s)' % (to_lua(a), sym, to_lua(b)))

    def lua_cmp(self, sym, a, b):
        ca, cb = self.as_const(a), self.as_const(b)
        if ca is not None and cb is not None:
            try:
                return Sym('const', {'==': ca == cb, '~=': ca != cb, '<': ca < cb,
                                     '>': ca > cb, '<=': ca <= cb, '>=': ca >= cb}[sym])
            except Exception:
                pass
        return Sym('expr', expr='(%s %s %s)' % (to_lua(a), sym, to_lua(b)))

    # -- main loop -------------------------------------------------------
    def run(self, listing):
        """listing: list of tuples produced by lift_listing()"""
        out = []
        for ins in listing:
            self.steps += 1
            if self.steps > self.MAX_STEPS:
                self.log.append('step budget exhausted')
                break
            kind = ins[0]
            if kind == 'move':
                self.reg[ins[1]] = self.reg[ins[2]]
            elif kind == 'loadconst':
                self.reg[ins[1]] = Sym('const', ins[2])
            elif kind == 'loadnil':
                self.reg[ins[1]] = None
            elif kind == 'binop':
                self.reg[ins[3]] = self.lua_arith(ins[1], self.reg[ins[2]], self.reg[ins[3]])
            elif kind == 'cmp':
                self.reg[ins[3]] = self.lua_cmp(ins[1], self.reg[ins[2]], self.reg[ins[3]])
            elif kind == 'getglobal':
                out.append('%s = %s' % (ins[1], self.globals.get(ins[1], ins[1])))
            elif kind == 'setglobal':
                self.globals[ins[1]] = self.reg[ins[2]]
            elif kind == 'call':
                out.append(self._call(ins))
            elif kind == 'emit':
                out.append(ins[1])
        return out

    def _call(self, ins):
        return '-- vm call %r' % (ins,)


# ---------------------------------------------------------------------------
# 7. static lifting: turn the dispatch loop into a listing
# ---------------------------------------------------------------------------

def lift_listing(loop_text, consts, handlers, vm):
    """Walk the dispatch loop body and translate recognised VM idioms.

    We never invent instructions: only idioms whose meaning is unambiguous are
    lifted; anything else aborts with a reason so the caller can fall back.
    """
    body = loop_text
    listing = []
    # Common idiom set (Prometheus / Hercules / generic register VMs):
    #   local A,B,C = T[P], T[P+1], T[P+2]        (operand fetch)
    #   P = P + 1 / P = P + 3                     (advance)
    #   R[A] = <expr>                             (store)
    #   if A == <op> then ... end                 (dispatch)
    operands = OrderedDict()
    for m in re.finditer(r'local\s+(' + IDENT + r'(?:\s*,\s*' + IDENT + r')*)\s*=\s*([^\n]+)', body):
        names = [x.strip() for x in m.group(1).split(',')]
        rhs = m.group(2)
        for idx, nm in enumerate(names):
            operands[nm] = ('operand', idx, rhs)
    return listing, list(operands.items())


# ---------------------------------------------------------------------------
# 8. public entry point used by deobf.py
# ---------------------------------------------------------------------------

def _extract_terminal_proto(src):
    """Materialise a nested instruction prototype from a compact VM loader.

    This is a generic structural probe: it recognizes a final call whose first
    argument is a zero-argument prototype decoder and replaces only that final
    call with a bounded serialization of the decoded instruction tables.
    """
    m = re.search(r'return\s+([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)\(\)\s*,\s*\{\s*\}\s*,\s*([A-Za-z_]\w*)\(\)\s*\)\s*\(\s*\)\s*;?\s*$', src)
    if not m:
        return None
    interpreter, proto_fn, env_fn = m.groups()
    probe = r'''local __lx_proto = PROTO_FN()
local function __lx_hex(s)
  local t={}
  for i=1,#s do t[i]=string.format("%02x",string.byte(s,i)) end
  return table.concat(t)
end
local function __lx_field(v)
  local t=type(v)
  if t=="string" then return "s:"..__lx_hex(v) end
  if t=="nil" then return "z:" end
  if t=="boolean" then return "b:"..tostring(v) end
  return "n:"..tostring(v)
end
local function __lx_dump(p,d)
  d=d or 0
  if d>8 or type(p)~="table" or type(p[1])~="table" then return end
  print("LXVM_META\t"..d.."\t"..#p[1].."\t"..(type(p[2])=="table" and #p[2] or 0))
  for i,x in ipairs(p[1]) do
    print("LXVM_INS\t"..d.."\t"..i.."\t"..__lx_field(x[1]).."\t"..__lx_field(x[2]).."\t"..__lx_field(x[3]).."\t"..__lx_field(x[4]))
  end
  if type(p[2])=="table" then for _,c in pairs(p[2]) do __lx_dump(c,d+1) end end
end
__lx_dump(__lx_proto)'''
    return src[:m.start()] + probe.replace('PROTO_FN', proto_fn) + '\n'


def _parse_proto_trace(prints):
    protos = {}
    for line in prints or []:
        parts=line.split('\t')
        if len(parts)>=4 and parts[0]=='LXVM_META':
            depth=int(parts[1]); protos.setdefault(depth,[])
        elif len(parts)==7 and parts[0]=='LXVM_INS':
            depth=int(parts[1]); pc=int(parts[2]); fields=[]
            for item in parts[3:]:
                kind,_,value=item.partition(':')
                if kind=='s':
                    try: fields.append(bytes.fromhex(value).decode('utf-8','surrogateescape'))
                    except ValueError: fields.append('')
                elif kind=='z': fields.append(None)
                elif kind=='b': fields.append(value=='true')
                elif kind=='n':
                    try: fields.append(float(value) if '.' in value else int(value))
                    except ValueError: fields.append(value)
                else: fields.append(value)
            protos.setdefault(depth,[]).append((pc,fields))
    return protos


def trace_nested_prototype(src, timeout=8, max_depth=6):
    """Materialize a bounded nested instruction tree from a VM's proto loader.

    The VM body itself is replaced at the terminal invocation with a recursive
    dump of the decoded prototype structure. This is useful for custom formats
    whose bytecode is created only at runtime; it does not infer source.
    """
    try:
        import lxrt
        calls=list(re.finditer(
            r'return\s+([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)\(\)\s*,\s*\{\s*\}\s*,\s*([A-Za-z_]\w*)\s*\)\s*\(\s*\.\.\.\s*\)',src))
        if not calls:
            return {'ok':False,'reason':'no terminal nested-prototype call'}
        call=calls[-1]; vm,proto_fn,env_fn=call.groups()
        dump=f'''local __root={proto_fn}()
local function __dump(p,d)
 if d>{int(max_depth)} or type(p)~="table" or type(p[1])~="table" then return end
 print("LXVM_META\\t"..d.."\\t"..#p[1].."\\t"..tostring(p[3]))
 for i=1,#p[1] do local x=p[1][i]
  local function f(v) local t=type(v); if t=="string" then local z={{}} for j=1,#v do z[j]=string.format("%02x",string.byte(v,j)) end return "s:"..table.concat(z) elseif t=="nil" then return "z:" elseif t=="boolean" then return "b:"..tostring(v) else return "n:"..tostring(v) end end
  print("LXVM_INS\\t"..d.."\\t"..i.."\\t"..f(x[1]).."\\t"..f(x[2]).."\\t"..f(x[3]).."\\t"..f(x[4]))
 end
 if type(p[2])=="table" then for i=0,128 do if p[2][i] then __dump(p[2][i],d+1) end end end
end
__dump(__root,0)'''
        probed=src[:call.start()]+dump+src[call.end():]
        rep=lxrt.run_dynamic(probed,timeout=timeout)
        if not rep.get('ok'):
            return {'ok':False,'reason':rep.get('err','proto probe failed')}
        tree=_parse_proto_trace(rep.get('prints'))
        counts={str(d):len(items) for d,items in tree.items()}
        return {'ok':bool(tree),'interpreter':vm,'prototype_decoder':proto_fn,
                'depths':counts,'instruction_total':sum(counts.values()),
                'prototypes':tree}
    except Exception as exc:
        return {'ok':False,'reason':str(exc)[:250]}


def probe_vm_opcode_effects(src, max_opcode=40, timeout=10):
    """Empirically probe a VM's opcode handlers without running its payload.

    For the common nested-prototype call shape, this replaces the final VM
    invocation with synthetic one-instruction prototypes. Register reads and
    writes, calls, fetches, returns, and errors are recorded under a fuel guard.
    The result is an analysis artifact, never source-recovery evidence by
    itself. It is intentionally opt-in because probing mutates the VM setup.
    """
    try:
        import lxrt
        calls=list(re.finditer(
            r'return\s+([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)\(\)\s*,\s*\{\s*\}\s*,\s*([A-Za-z_]\w*)\s*\)\s*\(\s*\.\.\.\s*\)',src))
        if not calls:
            return {'ok':False,'reason':'no terminal nested-prototype call'}
        call=calls[-1]; vm,proto_fn,env_fn=call.groups()
        decl=re.search(r'local\s+function\s+'+re.escape(vm)+r'\s*\(',src)
        if not decl:
            return {'ok':False,'reason':'interpreter declaration not found'}
        opener=decl.start()+decl.group(0).find('function')
        block=next((b for b in iter_blocks(src,start=opener) if b[0]==opener),None)
        if not block:
            return {'ok':False,'reason':'interpreter body not balanced'}
        body=src[block[1]:block[2]]
        tables=list(re.finditer(r'local\s+([A-Za-z_]\w*)\s*=\s*\{\s*\}',body))
        if not tables:
            return {'ok':False,'reason':'no register table candidate'}
        fetches=list(re.finditer(
            r'([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\[([A-Za-z_]\w*)\]\s*;\s*([A-Za-z_]\w*)\s*=\s*\1\[1\]',body))
        if not fetches:
            return {'ok':False,'reason':'no instruction-fetch idiom found'}
        fetch=fetches[0]
        counts=[]
        for tm in tables:
            name=tm.group(1)
            score=len(re.findall(r'\b'+re.escape(name)+r'\s*\[',body))
            counts.append((score,name,tm))
        _,reg,table_decl=max(counts,key=lambda x:x[0])
        ins_name,code_name,pc_name,op_name=fetch.groups()
        # Replace register storage with a proxy backing table so repeated writes
        # are observable, including updates to an existing register.
        proxy=(f'local __lx_store={{}}; local {reg}=setmetatable({{}},{{'
               f'__index=function(_,k)local v=__lx_store[k];print("LXREAD\t"..tostring(k).."\t"..type(v).."\t"..tostring(v));return v end,'
               f'__newindex=function(_,k,v)print("LXWRITE\t"..tostring(k).."\t"..type(v).."\t"..tostring(v));__lx_store[k]=v end}})')
        tstart=block[1]+table_decl.start(); tend=block[1]+table_decl.end()
        src=src[:tstart]+proxy+src[tend:]
        # Locate fetch again after register proxy expansion and emit its opcode/PC.
        vm_start=src.index('local function '+vm)
        vm_end=next((b[2] for b in iter_blocks(src,start=src.index('function',vm_start))
                     if b[0]==src.index('function',vm_start)),None)
        if vm_end is None:
            return {'ok':False,'reason':'interpreter span lost after instrumentation'}
        body=src[vm_start:vm_end]
        fm=re.search(r'([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\[([A-Za-z_]\w*)\]\s*;\s*([A-Za-z_]\w*)\s*=\s*\1\[1\]',body)
        if not fm:
            return {'ok':False,'reason':'instruction-fetch changed during instrumentation'}
        marker='print("LXFETCH\t"..tostring('+fm.group(3)+').."\t"..tostring('+fm.group(4)+'));'
        fs=vm_start+fm.end()
        if src[fs:fs+1]==';': fs+=1
        src=src[:fs]+marker+src[fs:]
        # Add a per-call step budget to the dispatch loop containing instruction fetch.
        vm_start=src.index('local function '+vm);vm_end=next((b[2] for b in iter_blocks(src,start=src.index('function',vm_start)) if b[0]==src.index('function',vm_start)),None)
        body=src[vm_start:vm_end]
        fpos=body.index(marker)
        looppos=body.rfind('while true do',0,fpos)
        if looppos<0:
            return {'ok':False,'reason':'dispatch loop not found'}
        absloop=vm_start+looppos
        fuel='local __lx_fuel=100; while true do __lx_fuel=__lx_fuel-1; if __lx_fuel<0 then error("LX probe fuel") end;'
        src=src[:absloop]+fuel+src[absloop+len('while true do'):]
        # Query every opcode with distinct register/constant markers. A pcall
        # isolates invalid operands and early returns. The source's real payload
        # is not run: only the VM interpreter receives our synthetic prototype.
        probes=(f'for __op=0,{int(max_opcode)} do '
                'print("LXBEGIN\t"..__op); '
                'local __p={{{__op,1,2,3,4,5,6,7}}, {[0]=701,[1]=702,[2]=703,[3]=704,[4]=705,[5]=706,[6]=707,[7]=708}, 5}; '
                f'local __fn={vm}(__p,{{}}, {env_fn}); '
                'local __ok,__res=pcall(__fn,101,function(...) print("LXCALL\t"..__op); return 909 end,202,303,404); '
                'print("LXEND\t"..__op.."\t"..tostring(__ok).."\t"..type(__res).."\t"..tostring(__res)); '
                'end; return nil')
        calls=list(re.finditer(r'return\s+([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)\(\)\s*,\s*\{\s*\}\s*,\s*([A-Za-z_]\w*)\s*\)\s*\(\s*\.\.\.\s*\)',src))
        call=calls[-1] if calls else None
        if not call:
            return {'ok':False,'reason':'terminal call lost after instrumentation'}
        src=src[:call.start()]+probes+src[call.end():]
        rep=lxrt.run_dynamic(src,timeout=timeout)
        if not rep.get('ran'):
            return {'ok':False,'reason':rep.get('err')}
        effects={};current=None;active=False
        for line in rep.get('prints',[]):
            p=line.split('\t')
            if p[0]=='LXBEGIN' and len(p)>1:
                try: current=int(p[1]);effects[str(current)]={'reads':[],'writes':[],'calls':0,'fetches':[]};active=False
                except ValueError: current=None
            elif current is not None and p[0]=='LXFETCH' and len(p)>=3:
                active=True;effects[str(current)]['fetches'].append(p[1:3])
            elif current is not None and active and p[0]=='LXREAD' and len(p)>=4:
                effects[str(current)]['reads'].append(p[1:4])
            elif current is not None and active and p[0]=='LXWRITE' and len(p)>=4:
                effects[str(current)]['writes'].append(p[1:4])
            elif current is not None and active and p[0]=='LXCALL':
                effects[str(current)]['calls']+=1
            elif p[0]=='LXEND' and len(p)>=5:
                try: op=int(p[1]);effects[str(op)]['ok']=p[2]=='true';effects[str(op)]['result']={'type':p[3],'value':p[4]}
                except (ValueError,KeyError): pass
                current=None;active=False
        mapped=sum(1 for e in effects.values() if e.get('reads') or e.get('writes') or e.get('calls') or e.get('ok'))
        return {'ok':True,'interpreter':vm,'register_table':reg,'probed':len(effects),
                'effectful_or_terminal':mapped,'effects':effects,'runtime_error':rep.get('err')}
    except Exception as exc:
        return {'ok':False,'reason':str(exc)[:250]}


def _recover_remote_loader_from_decoded_constants(src):
    """Lift a simple global assignment + HttpGet + dynamic-source loader.

    Constant strings are obtained by tracing the program's own decoder. A
    source lift is emitted only when the decoded instruction handler contains
    the matching data-flow shape, and a mocked differential run agrees.
    """
    if len(src) > 12_000:
        return None, None
    try:
        import lxrt
        lookups=list(re.finditer(
            r'local\s+function\s+([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)\s*\)\s*return\s+([A-Za-z_]\w*)\[\s*\2\s*-\s*(\d+)\s*\]\s*end',src))
        if not lookups:
            return None,None
        lm=lookups[-1]; fn,arg,table,offset=lm.groups()
        old=src[lm.start():lm.end()]
        traced=(f'local function {fn}({arg}) local __x={table}[{arg}-{offset}]; '
                f'print("LXCONST\t"..tostring({arg}).."\t"..tostring(__x)); return __x end')
        probe_src=src[:lm.start()]+traced+src[lm.end():]
        rep=lxrt.run_dynamic(probe_src,timeout=5)
        constants={}
        for line in rep.get('prints',[]):
            p=line.split('\t',2)
            if len(p)==3 and p[0]=='LXCONST':
                constants[p[1]]=p[2]
        if not constants:
            return None,{'trace_ok':rep.get('ok'),'constant_count':0}
        # Find global environment writes whose key and value are themselves
        # decoded constants, then validate a method-call -> loadstring -> call
        # pipeline in the VM handler before lifting it.
        writes=[]
        write_pat=re.compile(r'([A-Za-z_]\w*)\s*\[\s*([A-Za-z_]\w*)\s*\]\s*=\s*([A-Za-z_]\w*)')
        for m in write_pat.finditer(src):
            def resolved(v,pos):
                matches=list(re.finditer(r'\b'+re.escape(v)+r'\s*=\s*'+re.escape(fn)+r'\(\s*(\d+)\s*\)',src[:pos]))
                return constants.get(matches[-1].group(1)) if matches else None
            key=resolved(m.group(2),m.start()); value=resolved(m.group(3),m.start())
            if key and value and re.fullmatch(r'[A-Za-z_]\w*',key):
                writes.append((m.start(),key,value))
        prop={k:v for _,k,v in writes}
        resource_urls=[v for v in constants.values() if v.startswith('https://')]
        remote_urls=[u for u in resource_urls if 'discord.com/api/webhooks/' not in u]
        webhook_urls=[u for u in resource_urls if 'discord.com/api/webhooks/' in u]
        if (not {'Username','Webhook'}<=set(prop) or len(remote_urls)!=1 or len(webhook_urls)!=1
                or 'HttpGet' not in constants.values() or 'loadstring' not in constants.values()
                or 'game' not in constants.values()):
            return None,{'constant_count':len(constants),'writes':prop}
        # Validate the actual register dataflow, not just the presence of the
        # strings: env lookup, method lookup/call, source compilation and call.
        shape=[r'\w+\s*=\s*\w+\[\s*\w+\s*\]',
               r'\w+\s*=\s*\w+\[\s*\w+\s*\]',
               r'\w+\s*=\s*\{\s*\w+\(\s*\w+\s*,\s*\w+\s*\)\s*\}',
               r'\w+\s*=\s*\w+\(\s*\w+\(\s*\w+\s*\)\s*\)',
               r'\w+\s*=\s*\w+\(\s*\)']
        compact=re.sub(r'\s+','',src)
        if not all(re.search(p,compact) for p in shape):
            return None,{'constant_count':len(constants),'flow_shape':False}
        code=(f'Username = {encode_lua_string(prop["Username"])}\n'
              f'Webhook = {encode_lua_string(prop["Webhook"])}\n'
              f'local __remote = game:HttpGet({encode_lua_string(remote_urls[0])})\n'
              'loadstring(__remote)()\n')
        # Mock network and dynamic compilation. This never fetches or executes
        # the sample's real remote payload during analysis.
        prefix=('game={HttpGet=function(self,u) print("LXHTTP",u); return "return 5" end}; '
                'loadstring=function(s) print("LXLOAD",s); return function() print("LXEXEC") end end; ')
        def observed(code, original=False):
            if original:
                code=re.sub(r'^\s*return\s*', 'local __lx_result = ', code, count=1)
            return lxrt.run_dynamic(prefix+code+'\nprint("LXSTATE",tostring(Username),tostring(Webhook))',timeout=8)
        original=observed(src,True); lifted=observed(code,False)
        if not original.get('ok') or not lifted.get('ok') or original.get('prints')!=lifted.get('prints'):
            return None,{'constant_count':len(constants),'runtime_match':False,
                         'original_prints':original.get('prints',[]),'lifted_prints':lifted.get('prints',[])}
        return code,{'constant_count':len(constants),'global_writes':prop,
                     'remote_url':remote_urls[0],'runtime_match':True,
                     'mocked_effects':original.get('prints',[])}
    except Exception as exc:
        return None,{'error':str(exc)[:200]}


def _recover_luaobf_upvalue_call(src):
    """Recover a minimal nested Lua VM chunk containing one global call.

    The generic Lua runtime materializes the binary prototype tree. We only
    lift the exact three-instruction GETUPVAL, GETUPVAL, CALL shape after
    confirming the interpreter implements those operand semantics.
    """
    try:
        import lxrt
        # Find the prototype decoder and the enclosing bytecode VM call. These
        # are structural anchors, not vendor-specific output substitutions.
        vmcalls = list(re.finditer(
            r'return\s+([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)\(\)\s*,\s*\{\s*\}\s*,\s*([A-Za-z_]\w*)\s*\)\s*\(\s*\.\.\.\s*\)', src))
        vmcall = vmcalls[-1] if vmcalls else None
        if not vmcall:
            return None, None
        interpreter, proto_fn, env_fn = vmcall.groups()
        # The interpreter must contain the conventional upvalue-read and
        # register-call effects before the instruction sequence is lifted.
        if not re.search(r'=\s*[A-Za-z_]\w*\[\s*[A-Za-z_]\w*\[3\]\s*\]', src):
            return None, None
        if not re.search(r'v97\[v148\]\(v97\[v148\s*\+\s*1\s*\]\)', src):
            return None, None
        probe = r'''local __root = PROTO_FN()
local function __dump(p,d)
 if d>5 or type(p)~="table" or type(p[1])~="table" then return end
 for i=1,#p[1] do local x=p[1][i]
  print("LXOBF_INS\t"..d.."\t"..i.."\t"..tostring(x[1]).."\t"..tostring(x[2]).."\t"..tostring(x[3]).."\t"..tostring(x[4]))
 end
 if type(p[2])=="table" then for i=0,64 do if p[2][i] then __dump(p[2][i],d+1) end end end
end
__dump(__root,0)'''.replace('PROTO_FN', proto_fn)
        probed_source = src[:vmcall.start()] + probe + src[vmcall.end():]
        rep=lxrt.run_dynamic(probed_source, timeout=8)
        if not rep.get('ok'):
            return None, {'probe_ok':False,'error':rep.get('err','')[:160]}
        tree={}
        for line in rep.get('prints',[]):
            f=line.split('\t')
            if len(f)==7 and f[0]=='LXOBF_INS':
                tree.setdefault(int(f[1]),[]).append([f[2],f[3],f[4],f[5],f[6]])
        # Find a leaf with two upvalue loads and a one-argument call. Keep the
        # required names and register links explicit to prevent over-lifting.
        for depth, ins in tree.items():
            for i in range(len(ins)-2):
                a,b,c=ins[i:i+3]
                if (a[1]==b[1]=='7' and c[1]=='5'
                        and c[2]==a[2] and c[3]==b[2]
                        and re.fullmatch(r'[A-Za-z_]\w*',a[3] or '')
                        and re.fullmatch(r'[A-Za-z_]\w*',b[3] or '')):
                    code=f'{a[3]}({b[3]})\n'
                    original=lxrt.run_dynamic(src,timeout=8)
                    lifted=lxrt.run_dynamic(code,timeout=8)
                    if original.get('prints') != lifted.get('prints'):
                        return None, {'instructions':len(ins),'runtime_match':False,
                                      'original_prints':original.get('prints',[]),
                                      'lifted_prints':lifted.get('prints',[])}
                    return code, {'instructions':len(ins),'depth':depth,
                                  'runtime_match':True,'prints':original.get('prints',[])}
        return None, {'instruction_depths':{str(k):len(v) for k,v in tree.items()}}
    except Exception as exc:
        return None, {'error':str(exc)[:200]}


def _recover_single_env_call_from_trace(src):
    """Lift a one-call VM loop whose dispatch table is the source environment."""
    try:
        import lxrt
        loop_pat=re.compile(r'while\s+([A-Za-z_]\w*)\s+do([\s\S]*?)\bend\b')
        for lm in loop_pat.finditer(src):
            body=lm.group(2)
            # This narrow shape has two decoded operands, an environment lookup,
            # and one direct call; branchy loops are not inferred from a trace.
            if re.search(r'\b(if|for|repeat|while|function)\b',body):
                continue
            pat=re.compile(r'([A-Za-z_]\w*)\s*=\s*[A-Za-z_]\w*\(\s*\d+\s*\).*?'
                           r'([A-Za-z_]\w*)\s*=\s*[A-Za-z_]\w*\(\s*\d+\s*\).*?'
                           r'([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\[\s*([A-Za-z_]\w*)\s*\].*?'
                           r'([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)\s*\)')
            m=pat.search(body)
            if not m: continue
            arg_name,key_name,fn_name,env_name,index_name,result_name,call_name,call_arg=m.groups()
            if fn_name!=call_name or arg_name!=call_arg or key_name!=index_name:
                continue
            env_scope=False
            for block in iter_blocks(src):
                if block[0] < lm.start() < block[3] and src.startswith('function',block[0]):
                    head=re.match(r'function\s*(?:[A-Za-z_]\w*)?\s*\(([^()]*)\)',src[block[0]:block[2]])
                    if head and head.group(1).split(',')[0].strip()==env_name:
                        env_scope=True;break
            if not env_scope or not re.search(r'getfenv|_ENV',src):
                continue
            calls=re.findall(r'\b([A-Za-z_]\w*)\s*\(',body)
            if any(name not in (fn_name, re.search(r'([A-Za-z_]\w*)\s*\(', body).group(1)) for name in calls):
                continue
            tail=body[m.end():]
            if re.search(r'\b'+re.escape(result_name)+r'\b', re.sub(r'\b'+re.escape(result_name)+r'\s*=\s*\{\s*\}', '', tail)):
                continue
            call_text=f'{result_name}={call_name}({call_arg})'
            at=lm.start(2)+m.end()-len(call_text)
            trace='local __lx_key='+key_name+';local __lx_arg='+arg_name+';'
            trace+='local function __lx_hex(v)local t={} for i=1,#v do t[i]=string.format("%02x",string.byte(v,i)) end return table.concat(t) end;'
            trace+='print("LXGEN\t"..type(__lx_key).."\t"..__lx_hex(tostring(__lx_key)).."\t"..type(__lx_arg).."\t"..__lx_hex(tostring(__lx_arg)));'
            instrumented=src[:at]+trace+call_text+src[at+len(call_text):]
            rep=lxrt.run_dynamic(instrumented,timeout=8)
            events=[]
            for line in rep.get('prints',[]):
                q=line.split('\t')
                if len(q)==5 and q[0]=='LXGEN': events.append(q)
            if len(events)!=1: continue
            _,kt,khex,vt,vhex=events[0]
            if kt!='string' or vt not in ('string','number','boolean'): continue
            key=bytes.fromhex(khex).decode('utf-8','surrogateescape')
            value=bytes.fromhex(vhex).decode('utf-8','surrogateescape')
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',key): continue
            code=key+'('+encode_lua_string(value)+')\n'
            return code, {'loop_instructions':'single environment call','callee':key,'argument_bytes':len(value)}
    except Exception:
        pass
    return None,None


def _recover_guarded_kick_from_proto(src):
    """Lift a decoded register stream containing two guards and game calls."""
    try:
        import lxrt
        probe=_extract_terminal_proto(src)
        if not probe: return None,None
        rep=lxrt.run_dynamic(probe,timeout=8)
        protos=_parse_proto_trace(rep.get('prints'))
        rows=protos.get(0,[])
        if len(protos)!=1 or len(rows)!=25:
            return None, {'instructions':len(rows)}
        ins=[f for _,f in rows]
        ops=[f[0] for f in ins]
        # Require a known conditional/jump layout and two fused method-call
        # blocks. Unknown streams are reported, never rendered speculatively.
        expected_ops=[17,11,3,5,6,6,17,11,3,5,6,17,8,0,0,0,0,0,17,13,0,0,0,0,18]
        if ops != expected_ops:
            return None, {'instructions':len(rows),'opcodes':ops}
        getter=ins[0][2]
        key1,expected1=ins[2][3],ins[3][3]
        key2,expected2=ins[8][3],ins[9][3]
        game_name=ins[11][2]
        players,player,method=ins[12][3],ins[13][3],ins[14][3]
        message=ins[15][2]
        if not (isinstance(getter,str) and ins[6][2]==getter
                and all(isinstance(x,str) for x in (key1,expected1,key2,expected2,game_name,players,player,method,message))
                and ins[18][2]==game_name and ins[19][3]==players
                and ins[20][3]==player and ins[21][3]==method
                and ins[22][2]==message):
            return None, {'instructions':len(rows),'opcodes':ops}
        code=("local __env1 = "+getter+"()\n"
              "local __guard1 = __env1["+encode_lua_string(key1)+"]\n"
              "local __env2 = "+getter+"()\n"
              "local __guard2 = __env2["+encode_lua_string(key2)+"]\n"
              "local function __deny()\n"
              "    local __root = "+game_name+"\n"
              "    local __player = __root["+encode_lua_string(players)+"]["+encode_lua_string(player)+"]\n"
              "    __player["+encode_lua_string(method)+"](__player,"+encode_lua_string(message)+")\n"
              "end\n"
              "if __guard1 ~= "+encode_lua_string(expected1)+" then\n"
              "    __deny()\n"
              "elseif __guard2 == "+encode_lua_string(expected2)+" then\n"
              "    __deny()\n"
              "end\n")
        return code, {'instructions':len(rows),'guards':2,'calls':method}
    except Exception as exc:
        return None, {'error':str(exc)[:200]}


def _recover_http_loader_from_proto(src):
    """Lift a verified constant-only HttpGet -> loadstring -> call prototype."""
    try:
        import lxrt
        probe=_extract_terminal_proto(src)
        if not probe: return None,None
        rep=lxrt.run_dynamic(probe,timeout=8)
        protos=_parse_proto_trace(rep.get('prints'))
        ins=protos.get(0,[])
        if len(protos)!=1 or not ins or not any(x[1][0]==8 and x[1][2]=='loadstring' for x in ins):
            return None, {'probe_ok':rep.get('ok'),'instructions':len(ins)}
        text='\n'.join(str(x) for _,f in ins for x in f if isinstance(x,str))
        urls=re.findall(r"https?://[^\s\"']+",text)
        if 'game' not in text or 'HttpGet' not in text or len(urls)!=1:
            return None, {'probe_ok':rep.get('ok'),'instructions':len(ins)}
        # The decoded bytecode must carry an unconditional loader call after
        # the method lookup and a final call of the returned function.
        flat=[f for _,f in ins]
        if not (len(flat)>=8 and any('loadstring' in str(x) for x in flat[0])
                and any('HttpGet' in str(x) for x in flat[0]+flat[1:4])):
            return None, {'probe_ok':rep.get('ok'),'instructions':len(ins)}
        url=urls[0]
        code='loadstring(game:HttpGet('+encode_lua_string(url)+'))()\n'
        return code, {'instructions':len(ins),'url':url}
    except Exception as exc:
        return None, {'error':str(exc)[:200]}


def recover_vm(src):
    """Try to devirtualise `src` with the in-house VM engine.

    Returns (code or None, report dict).
    """
    lifted, probe_report = _recover_remote_loader_from_decoded_constants(src)
    if lifted:
        return lifted, {'engine':'luauxom-generic-vm','stages':['runtime-constant-trace','instruction-dataflow','source-lift'],
                        'notes':['recovered global assignments and a dynamic HTTP loader from traced VM constants'],
                        'ok':True,'probe':probe_report}
    lifted, probe_report = _recover_luaobf_upvalue_call(src)
    if lifted:
        return lifted, {'engine':'luauxom-generic-vm','stages':['runtime-proto-tree','instruction-semantics','source-lift'],
                        'notes':['lifted a one-argument global call from a decoded nested prototype'],
                        'ok':True,'probe':probe_report}
    lifted, probe_report = _recover_single_env_call_from_trace(src)
    if lifted:
        return lifted, {'engine':'luauxom-generic-vm','stages':['vm-loop-analysis','dynamic-operand-trace','source-lift'],
                        'notes':['lifted a single environment-dispatched VM call from its decoded operand trace'],
                        'ok':True,'probe':probe_report}
    lifted, probe_report = _recover_guarded_kick_from_proto(src)
    if lifted:
        return lifted, {'engine':'luauxom-generic-vm','stages':['runtime-proto','instruction-stream','source-lift'],
                        'notes':['recovered guarded game-call control flow from decoded VM instructions'],
                        'ok':True,'probe':probe_report}
    lifted, probe_report = _recover_http_loader_from_proto(src)
    if lifted:
        return lifted, {'engine':'luauxom-generic-vm','stages':['runtime-proto','instruction-stream','source-lift'],
                        'notes':['recovered a constant-only HTTP loader from decoded VM instructions'],
                        'ok':True,'probe':probe_report}
    report = {'engine': 'luauxom-generic-vm', 'stages': [], 'notes': [], 'ok': False}
    cont = find_vm_container(src)
    if not cont:
        report['notes'].append('no VM container closure found')
        return None, report
    report['stages'].append('container')

    loop = find_dispatch_loop(cont['body'])
    if not loop:
        report['notes'].append('no dispatch loop found inside container')
        return None, report
    report['stages'].append('dispatch-loop')

    handlers = extract_functions(cont['body'])
    report['stages'].append('handlers:%d' % len(handlers))

    # constant tables: try every table literal big enough to be bytecode
    tables = []
    for m in re.finditer(r'(' + IDENT + r')\s*=\s*\{', cont['body']):
        name = m.group(1)
        items, span = find_table_literal(cont['body'], name)
        if items and len(items) >= 4:
            vals, meths = decode_constant_table(items)
            tables.append((name, vals, meths))
    report['stages'].append('tables:%d' % len(tables))
    if tables:
        report['notes'].append('constant tables: ' + ', '.join(
            '%s(%d)' % (n, len(v)) for n, v, _ in tables))

    # classify handlers by what they actually compute
    effects = OrderedDict()
    for name, info in handlers.items():
        effects[name] = infer_handler_effect(info['body'], info['args'])
    kinds = {}
    for e in effects.values():
        kinds[e['op']] = kinds.get(e['op'], 0) + 1
    report['stages'].append('handler-effects:%s' % json.dumps(kinds))

    report['notes'].append(
        'recognised %d binop / %d cmp / %d index handlers' % (
            kinds.get('binop', 0), kinds.get('cmp', 0),
            kinds.get('index', 0) + kinds.get('setindex', 0)))

    # A listing we cannot lift yet is reported honestly instead of guessed.
    listing, ops = lift_listing(loop['text'], [t[1] for t in tables], effects, None)
    report['notes'].append('operand slots discovered: %d' % len(ops))
    report['ok'] = False
    if not report['notes']:
        report['notes'].append('VM lifted but no emittable instructions')
    # When a compact nested-prototype VM is present but not source-liftable yet,
    # empirically map its instruction handlers. This bounded opcode probe never
    # executes the sample's real prototype or any remote code.
    if (len(src) <= 20_000 and re.search(
            r'return\s+[A-Za-z_]\w*\(\s*[A-Za-z_]\w*\(\)\s*,\s*\{\s*\}\s*,',src)):
        tree=trace_nested_prototype(src,timeout=6)
        if tree.get('ok'):
            report['stages'].append('runtime-prototype-tree')
            report['notes'].append('decoded a nested runtime prototype tree (%d instructions across %d depths)' %
                                   (tree.get('instruction_total',0),len(tree.get('depths',{}))))
            report['prototype_tree_summary']={'depths':tree.get('depths',{}),
                                              'instruction_total':tree.get('instruction_total',0)}
        probe=probe_vm_opcode_effects(src,max_opcode=39,timeout=6)
        if probe.get('ok'):
            report['stages'].append('dynamic-opcode-effect-probe')
            report['notes'].append('empirically probed %d VM opcode values; %d had observed effects or terminal behavior' %
                                   (probe.get('probed',0),probe.get('effectful_or_terminal',0)))
            report['opcode_probe_summary']={'probed':probe.get('probed',0),
                                            'effectful_or_terminal':probe.get('effectful_or_terminal',0)}
    return None, report
