#!/usr/bin/env python3
"""
LuauXom generic deobfuscator - in-house Lua/Luau interpreter.

This is the execution core the generic deobfuscator uses to *understand* a
virtualised script instead of delegating to another tool. It parses a practical
Lua 5.1 subset (which is what every obfuscator prologue is written in) and
interprets it with:

  * full lexical scoping, closures, upvalues and varargs,
  * tables with metatables (__index/__newindex/__call/__len/__eq/__lt),
  * instrumentation hooks: every table read/write and every function call can be
    reported, which is how the VM devirtualiser recovers a register VM's
    instruction stream and data flow.

No external dependency is used, and nothing is executed outside this sandbox.
"""
import math, re, sys
from collections import OrderedDict

# ===========================================================================
# Lexer
# ===========================================================================
KEYWORDS = {'and', 'break', 'do', 'else', 'elseif', 'end', 'false', 'for',
            'function', 'if', 'in', 'local', 'nil', 'not', 'or', 'repeat',
            'return', 'then', 'true', 'until', 'while', 'continue', 'goto'}

_TOKEN_RE = re.compile(r'''
    (?P<ws>[ \t\r\n]+)
  | (?P<longcomment>--\[(?P<ceq>=*)\[[\s\S]*?\]\3\])
  | (?P<comment>--[^\n]*)
  | (?P<longstr>\[(=*)\[[\s\S]*?\]\2\])
  | (?P<number>0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<name>[A-Za-z_]\w*)
  | (?P<string>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')
  | (?P<op>\.\.=|\.\.\.|\.\.|==|~=|<=|>=|//=|[-+*/%^]=|//|::|[-+*/%^\#=<>(){}\[\];:,.])
''', re.VERBOSE)

_LUA_ESC = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t',
            'v': '\v', '\\': '\\', '"': '"', "'": "'"}


def _unescape(body):
    out, i, n = [], 0, len(body)
    while i < n:
        c = body[i]
        if c != '\\':
            out.append(c); i += 1; continue
        i += 1
        if i >= n:
            break
        e = body[i]
        if e in '0123456789':
            j = i
            while j < n and j - i < 3 and body[j] in '0123456789':
                j += 1
            out.append(chr(int(body[i:j]) & 255)); i = j
        elif e == 'x':
            h = body[i + 1:i + 3]
            try:
                out.append(chr(int(h, 16))); i += 3
            except ValueError:
                out.append('x'); i += 1
        elif e == 'z':
            i += 1
            while i < n and body[i] in ' \t\r\n':
                i += 1
        elif e == '\n':
            out.append('\n'); i += 1
        else:
            out.append(_LUA_ESC.get(e, e)); i += 1
    return ''.join(out)


class Tok:
    __slots__ = ('kind', 'value', 'line')

    def __init__(self, kind, value, line):
        self.kind, self.value, self.line = kind, value, line

    def __repr__(self):
        return '%s(%r)' % (self.kind, self.value)


def tokenize(src):
    toks, pos, line = [], 0, 1
    n = len(src)
    while pos < n:
        m = _TOKEN_RE.match(src, pos)
        if not m:
            # tolerate stray bytes (box-drawing banners, NUL padding, BOM, ...)
            pos += 1
            continue
        text = m.group(0)
        kind = m.lastgroup
        if kind == 'ws':
            line += text.count('\n')
        elif kind in ('comment', 'longcomment'):
            line += text.count('\n')
        elif kind == 'longstr':
            eq = m.group(3)
            body = text[len('[%s[' % eq):-len(']%s]' % eq)]
            if body.startswith('\n'):
                body = body[1:]
            toks.append(Tok('string', body, line))
            line += text.count('\n')
        elif kind == 'string':
            toks.append(Tok('string', _unescape(text[1:-1]), line))
        elif kind == 'number':
            if text.lower().startswith('0x'):
                toks.append(Tok('number', int(text, 16), line))
            else:
                v = float(text)
                toks.append(Tok('number', int(v) if v.is_integer() else v, line))
        elif kind == 'name':
            if text in KEYWORDS:
                toks.append(Tok(text, text, line))
            else:
                toks.append(Tok('name', text, line))
        elif kind == 'op':
            toks.append(Tok(text, text, line))
        pos = m.end()
    toks.append(Tok('eof', None, line))
    return toks


# ===========================================================================
# AST (lightweight tuples)
# ===========================================================================
# statements
#   ('local', names, exprs)
#   ('localrec', name, func)     -- local function
#   ('assign', targets, exprs)
#   ('call', callexpr)
#   ('if', [(cond, block)], elseblock)
#   ('while', cond, block)
#   ('repeat', block, cond)
#   ('fornum', var, start, stop, step, block)
#   ('forin', names, exprs, block)
#   ('return', exprs)
#   ('break',)
#   ('do', block)
#   ('function', target_expr, func)  -- function a.b.c() / a:b()
# expressions
#   ('nil',) ('true',) ('false',) ('number', v) ('string', s)
#   ('vararg',)
#   ('name', n)
#   ('index', obj, key)
#   ('call', fn, args)
#   ('method', obj, name, args)
#   ('func', params, vararg, block)
#   ('binop', op, a, b) ('unop', op, a)
#   ('table', [(keyexpr|None, valexpr)])


class Parser:
    def __init__(self, toks):
        self.t = toks
        self.i = 0

    # -- token helpers ---------------------------------------------------
    def peek(self, k=0):
        return self.t[min(self.i + k, len(self.t) - 1)]

    def at(self, kind, value=None):
        tk = self.peek()
        if tk.kind != kind:
            return False
        return value is None or tk.value == value

    def next(self):
        tk = self.t[self.i]
        self.i += 1
        return tk

    def expect(self, kind, value=None):
        tk = self.peek()
        if tk.kind != kind or (value is not None and tk.value != value):
            raise SyntaxError('line %d: expected %s %r, got %s %r' %
                              (tk.line, kind, value, tk.kind, tk.value))
        return self.next()

    def accept(self, kind, value=None):
        if self.at(kind, value):
            return self.next()
        return None

    # -- blocks ----------------------------------------------------------
    def parse_chunk(self):
        block = self.block(set())
        self.expect('eof')
        return block

    BLOCK_END = {'end', 'else', 'elseif', 'until', 'eof'}

    def block(self, extra_stop):
        stmts = []
        while True:
            tk = self.peek()
            if tk.kind in self.BLOCK_END or (tk.kind == 'name' and tk.value in extra_stop):
                break
            if tk.kind == 'return':
                self.next()
                exprs = []
                if not (self.peek().kind in self.BLOCK_END or self.peek().kind == ';'):
                    exprs = self.exprlist()
                self.accept(';')
                stmts.append(('return', exprs))
                break
            if tk.kind == 'break':
                self.next(); self.accept(';')
                stmts.append(('break',))
                break
            s = self.statement()
            if s is not None:
                stmts.append(s)
        return stmts

    def statement(self):
        tk = self.peek()
        k = tk.kind
        if k == ';':
            self.next(); return None
        if k == 'local':
            self.next()
            if self.accept('function'):
                name = self.expect('name').value
                fn = self.funcbody()
                return ('localrec', name, fn)
            names = [self.expect('name').value]
            while self.accept(','):
                names.append(self.expect('name').value)
            exprs = []
            if self.accept('='):
                exprs = self.exprlist()
            return ('local', names, exprs)
        if k == 'function':
            self.next()
            # funcname: Name {'.' Name} [':' Name]
            base = ('name', self.expect('name').value)
            while self.at('.'):
                self.next()
                key = self.expect('name').value
                base = ('index', base, ('string', key))
            method = None
            if self.at(':'):
                self.next()
                method = self.expect('name').value
            fn = self.funcbody()
            if method is not None:
                fn = ('func', ['self'] + fn[1], fn[2], fn[3])
                return ('assign', [('index', base, ('string', method))], [fn])
            return ('assign', [base], [fn])
        if k == 'if':
            self.next()
            branches = []
            cond = self.expr()
            self.expect('then')
            branches.append((cond, self.block(set())))
            elseblock = None
            while True:
                if self.accept('elseif'):
                    c2 = self.expr()
                    self.expect('then')
                    branches.append((c2, self.block(set())))
                    continue
                if self.accept('else'):
                    elseblock = self.block(set())
                break
            self.expect('end')
            return ('if', branches, elseblock)
        if k == 'while':
            self.next()
            cond = self.expr()
            self.expect('do')
            body = self.block(set())
            self.expect('end')
            return ('while', cond, body)
        if k == 'repeat':
            self.next()
            body = self.block(set())
            self.expect('until')
            cond = self.expr()
            return ('repeat', body, cond)
        if k == 'for':
            self.next()
            n1 = self.expect('name').value
            if self.accept('='):
                start = self.expr()
                self.expect(',')
                stop = self.expr()
                step = None
                if self.accept(','):
                    step = self.expr()
                self.expect('do')
                body = self.block(set())
                self.expect('end')
                return ('fornum', n1, start, stop, step, body)
            names = [n1]
            while self.accept(','):
                names.append(self.expect('name').value)
            self.expect('in')
            exprs = self.exprlist()
            self.expect('do')
            body = self.block(set())
            self.expect('end')
            return ('forin', names, exprs, body)
        if k == 'do':
            self.next()
            body = self.block(set())
            self.expect('end')
            return ('do', body)
        if k == 'goto':
            self.next(); self.expect('name'); return None
        if k == '::':
            self.next(); self.expect('name'); self.expect('::'); return None
        # expression statement: call or assignment (plain or compound)
        e = self.suffixedexp()
        # Luau compound assignment: x += e  /  t.k -= e  /  a ..= e ...
        aug = self.peek().kind if self.peek().kind in ('+=', '-=', '*=', '/=', '//=', '%=', '^=', '..=') else None
        if aug in ('+=', '-=', '*=', '/=', '//=', '%=', '^=', '..='):
            self.next()
            rhs = self.expr()
            target = e
            # a.b += c  ->  a.b = a.b + c   (evaluate base/key once is done below)
            return ('compound', target, aug[:-1], rhs)
        if self.at('=') or self.at(','):
            targets = [e]
            while self.accept(','):
                targets.append(self.suffixedexp())
            self.expect('=')
            exprs = self.exprlist()
            return ('assign', targets, exprs)
        if e[0] not in ('call', 'method'):
            raise SyntaxError('line %d: expression is not a statement' % tk.line)
        return ('call', e)

    def funcbody(self):
        self.expect('(')
        params = []
        vararg = False
        if not self.at(')'):
            while True:
                if self.at('...'):
                    self.next(); vararg = True
                    break
                params.append(self.expect('name').value)
                if not self.accept(','):
                    break
        self.expect(')')
        body = self.block(set())
        self.expect('end')
        return ('func', params, vararg, body)

    # -- expressions -----------------------------------------------------
    def exprlist(self):
        out = [self.expr()]
        while self.accept(','):
            out.append(self.expr())
        return out

    def expr(self):
        return self.subexpr(0)

    BINPRI = {'or': (1, 1), 'and': (2, 2),
              '<': (3, 3), '>': (3, 3), '<=': (3, 3), '>=': (3, 3),
              '~=': (3, 3), '==': (3, 3),
              '..': (5, 4),
              '+': (6, 6), '-': (6, 6),
              '*': (7, 7), '/': (7, 7), '%': (7, 7), '//': (7, 7),
              '^': (10, 9)}

    UNARY_PRI = 8

    def subexpr(self, limit):
        tk = self.peek()
        if tk.kind in ('not', '#'):
            self.next()
            operand = self.subexpr(self.UNARY_PRI)
            left = ('unop', tk.kind, operand)
        elif tk.kind == '-':
            self.next()
            operand = self.subexpr(self.UNARY_PRI)
            if operand[0] == 'number':
                left = ('number', -operand[1])
            else:
                left = ('unop', '-', operand)
        else:
            left = self.simpleexp()
        while True:
            opk = self.peek().kind
            if opk not in self.BINPRI:
                break
            lp, rp = self.BINPRI[opk]
            if lp <= limit:
                break
            self.next()
            right = self.subexpr(rp)
            left = ('binop', opk, left, right)
        return left

    def simpleexp(self):
        tk = self.peek()
        if tk.kind == 'number':
            self.next(); return ('number', tk.value)
        if tk.kind == 'string':
            self.next(); return ('string', tk.value)
        if tk.kind == 'nil':
            self.next(); return ('nil',)
        if tk.kind == 'true':
            self.next(); return ('true',)
        if tk.kind == 'false':
            self.next(); return ('false',)
        if tk.kind == '...':
            self.next(); return ('vararg',)
        if tk.kind == '{':
            return self.tablecons()
        if tk.kind == 'function':
            self.next(); return self.funcbody()
        return self.suffixedexp()

    def primaryexp(self):
        tk = self.peek()
        if tk.kind == 'name':
            self.next(); return ('name', tk.value)
        if tk.kind == '(':
            self.next()
            e = self.expr()
            self.expect(')')
            return e
        raise SyntaxError('line %d: unexpected %s %r' % (tk.line, tk.kind, tk.value))

    def suffixedexp(self):
        e = self.primaryexp()
        while True:
            tk = self.peek()
            if tk.kind == '.':
                self.next()
                key = self.expect('name').value
                e = ('index', e, ('string', key))
            elif tk.kind == '[':
                self.next()
                k = self.expr()
                self.expect(']')
                e = ('index', e, k)
            elif tk.kind == ':':
                self.next()
                name = self.expect('name').value
                args = self.callargs()
                e = ('method', e, name, args)
            elif tk.kind in ('(', 'string', '{'):
                args = self.callargs()
                e = ('call', e, args)
            else:
                break
        return e

    def callargs(self):
        tk = self.peek()
        if tk.kind == 'string':
            self.next(); return [('string', tk.value)]
        if tk.kind == '{':
            return [self.tablecons()]
        self.expect('(')
        if self.at(')'):
            self.next(); return []
        args = self.exprlist()
        self.expect(')')
        return args

    def tablecons(self):
        self.expect('{')
        items = []
        while not self.at('}'):
            if self.at('['):
                self.next()
                k = self.expr()
                self.expect(']')
                self.expect('=')
                v = self.expr()
                items.append((k, v))
            elif self.peek().kind == 'name' and self.peek(1).kind == '=':
                key = self.next().value
                self.next()
                items.append((('string', key), self.expr()))
            else:
                items.append((None, self.expr()))
            if not (self.accept(',') or self.accept(';')):
                break
        self.expect('}')
        return ('table', items)


def parse(src):
    return Parser(tokenize(src)).parse_chunk()


# ===========================================================================
# Runtime values
# ===========================================================================
class LuaTable:
    __slots__ = ('hash', 'meta', 'id')

    _next_id = 1

    def __init__(self, items=None, meta=None):
        self.hash = OrderedDict()
        self.meta = meta
        self.id = LuaTable._next_id
        LuaTable._next_id += 1
        if items:
            for k, v in items:
                self.hash[normalize_key(k)] = v

    # array part is implicit: integer keys are stored in the same dict
    def get(self, k):
        return self.hash.get(normalize_key(k))

    def set(self, k, v):
        nk = normalize_key(k)
        if v is None:
            self.hash.pop(nk, None)
        else:
            self.hash[nk] = v

    def length(self):
        n = 0
        while (n + 1) in self.hash:
            n += 1
        return n

    def __repr__(self):
        return 'table#%d' % self.id


def normalize_key(k):
    if isinstance(k, float) and k.is_integer():
        return int(k)
    return k


class LuaUserdata:
    __slots__ = ('meta', 'payload', 'id')
    _next_id = 1

    def __init__(self, payload=None, meta=None):
        self.meta = meta
        self.payload = payload
        self.id = LuaUserdata._next_id
        LuaUserdata._next_id += 1

    def __repr__(self):
        return 'userdata#%d' % self.id



# ===========================================================================
# Lua patterns (port of the reference matcher semantics)
# ===========================================================================
_CLASSES = {
    'a': lambda c: c.isalpha(),
    'c': lambda c: ord(c) < 32 or ord(c) == 127,
    'd': lambda c: c.isdigit(),
    'g': lambda c: 33 <= ord(c) <= 126,
    'l': lambda c: c.islower(),
    'p': lambda c: 33 <= ord(c) <= 47 or 58 <= ord(c) <= 64 or 91 <= ord(c) <= 96 or 123 <= ord(c) <= 126,
    's': lambda c: c in ' \t\r\n\f\v',
    'u': lambda c: c.isupper(),
    'w': lambda c: c.isalnum(),
    'x': lambda c: c.lower() in '0123456789abcdef',
}


def _class_match(c, cls):
    fn = _CLASSES.get(cls.lower())
    if fn is None:
        return c == cls
    r = fn(c)
    return (not r) if cls.isupper() else r


class _Pat:
    """Minimal recursive-descent Lua pattern engine (find/match/gmatch)."""

    def __init__(self, pat):
        self.p = pat
        self.i = 0

    def peek(self):
        return self.p[self.i] if self.i < len(self.p) else None

    def next(self):
        c = self.peek()
        self.i += 1
        return c

    def single(self, c):
        """Match one pattern item against one char; returns True/False."""
        item = self.next()
        if item == '.':
            return True
        if item == '%':
            return _class_match(c, self.next())
        if item == '[':
            neg = False
            if self.peek() == '^':
                self.next(); neg = True
            found = False
            while True:
                ch = self.next()
                if ch is None:
                    break
                if ch == ']':
                    break
                if ch == '%':
                    nc = self.next()
                    if nc and _class_match(c, nc):
                        found = True
                elif self.peek() == '-' and self.i + 1 < len(self.p) and self.p[self.i + 1] != ']':
                    pass
                elif ch <= c and self.i < len(self.p) and self.p[self.i] == '-' and self.i + 1 < len(self.p) \
                        and self.p[self.i + 1] != ']':
                    self.next()
                    hi = self.next()
                    while True:
                        lo_ch = chr(ord(ch) + 1)
                        if ch <= c <= hi:
                            found = True
                        ch = lo_ch
                        if ch > hi:
                            break
                else:
                    if ch == c:
                        found = True
            return found != neg
        return item == c

    def match_here(self, s, si, caps):
        while True:
            c = self.peek()
            if c is None:
                return si
            if c == '(':
                if self.p[self.i:self.i + 3] == '()':
                    self.i += 2
                    caps.append(si)
                    continue
                # find the matching close paren of this group
                depth = 0
                k = self.i
                while k < len(self.p):
                    ch = self.p[k]
                    if ch == '%':
                        k += 2
                        continue
                    if ch == '(':
                        depth += 1
                    elif ch == ')':
                        depth -= 1
                        if depth == 0:
                            break
                    k += 1
                if k >= len(self.p):
                    return None
                inner = self.p[self.i + 1:k]
                after_paren = k + 1
                start = len(caps)
                # the group may end anywhere; try longest first (greedy) then shorter
                for cap_end in range(len(s), si - 1, -1):
                    sub = []
                    if not _full_match(inner, s[si:cap_end], sub):
                        continue
                    caps.append(s[si:cap_end])
                    base = len(caps)
                    caps.extend(sub)
                    probe = _Pat(self.p)
                    probe.i = after_paren
                    r = probe.match_here(s, cap_end, caps)
                    if r is not None:
                        self.i = probe.i
                        return r
                    del caps[start:]
                return None
            if c == ')':
                self.next()
                return si
            if c == '$' and self.i == len(self.p) - 1:
                self.next()
                return si if si == len(s) else None
            if c == '%':
                nc = self.p[self.i + 1] if self.i + 1 < len(self.p) else ''
                if nc == 'b':
                    self.i += 2
                    o = self.next(); cl = self.next()
                    if si >= len(s) or s[si] != o:
                        return None
                    depth = 1; j = si + 1
                    while j < len(s):
                        if s[j] == o:
                            depth += 1
                        elif s[j] == cl:
                            depth -= 1
                            if depth == 0:
                                self.i = self.i
                                return self._after_balanced(s, j + 1, caps)
                        j += 1
                    return None
                if nc in ('f',):
                    self.i += 3
                    if si == 0 or not self.single_at(s[si - 1]):
                        pass
                    return self.match_here(s, si, caps)
            # greedy/lazy quantifiers: measure the whole item first
            if c == '[':
                k = self.i + 1
                if k < len(self.p) and self.p[k] == '^':
                    k += 1
                while k < len(self.p) and self.p[k] != ']':
                    k += 2 if self.p[k] == '%' else 1
                _item_end = k + 1
            elif c == '%':
                _item_end = self.i + 2
            else:
                _item_end = self.i + 1
            if _item_end < len(self.p) and self.p[_item_end] in '*+-?':
                start_i = self.i
                q = self.p[_item_end]
                self.i = _item_end + 1
                if q in '*?' and q != '?':
                    pass
                def item_at(ch):
                    # scan the item from a pristine position each time
                    probe = _Pat(self.p)
                    probe.i = start_i
                    ok = probe.single(ch)
                    return ok, probe.i
                maxn = 0
                j = si
                item_end = None
                while j < len(s):
                    ok, after = item_at(s[j])
                    if not ok:
                        break
                    item_end = after
                    maxn += 1; j += 1
                _lazy = (q == '-')
                if q == '?':
                    counts = [1, 0]
                elif _lazy:
                    counts = list(range(0, maxn + 1))
                else:
                    counts = list(range(maxn, -1, -1))
                if q == '?':
                    counts = [1, 0]
                # after a quantified item the parser always resumes right after
                # the quantifier, no matter how many copies were consumed
                resume = _item_end + 1
                for n in counts:
                    self.i = resume
                    ok_caps = list(caps)
                    r = self.match_here(s, si + n, ok_caps)
                    if r is not None:
                        caps[:] = ok_caps
                        return r
                self.i = resume
                return None
            if si >= len(s):
                return None
            save = self.i
            ok = self.single(s[si])
            if not ok:
                self.i = save
                return None
            si += 1

    def _after_balanced(self, s, si, caps):
        return self.match_here(s, si, caps)

    def single_at(self, c):
        save = self.i
        ok = self.single(c)
        self.i = save
        return ok


def _full_match(pat, text, caps):
    """True when `pat` matches the whole of `text`."""
    p = _Pat(pat)
    r = p.match_here(text, 0, caps)
    return r == len(text)


def lua_find(s, pat, init=1):
    start = max(0, int(init) - 1)
    if not pat:
        return [min(start + 1, len(s) + 1), start]
    for si in range(start, len(s) + 1):
        p = _Pat(pat)
        caps = []
        r = p.match_here(s, si, caps)
        if r is not None:
            out = [si + 1, r] + list(caps)
            return out
    return [None]


def lua_match(s, pat, init=1):
    start = max(0, int(init) - 1)
    for si in range(start, len(s) + 1):
        p = _Pat(pat)
        caps = []
        r = p.match_here(s, si, caps)
        if r is not None:
            if caps:
                return list(caps)
            return [s[si:r]]
    return [None]


def _fast_item(pat):
    """Parse a single-class Lua pattern item + quantifier, or return None.

    Handles:  %a+   %d*   .?   [^_]+   [abc]*   x+   (each optionally captured)
    """
    if not pat:
        return None
    body = pat
    if body.startswith('(') and body.endswith(')'):
        body = body[1:-1]
    if len(body) < 2 or body[-1] not in '*+-?':
        return None
    quant = body[-1]
    item = body[:-1]
    if not item:
        return None
    if item.startswith('['):
        if not item.endswith(']'):
            return None
        inner = item[1:-1]
        neg = inner.startswith('^')
        if neg:
            inner = inner[1:]
        chars, classes, i = set(), [], 0
        while i < len(inner):
            ch = inner[i]
            if ch == '%' and i + 1 < len(inner):
                classes.append(inner[i + 1]); i += 2; continue
            if i + 2 < len(inner) and inner[i + 1] == '-':
                lo, hi = ch, inner[i + 2]
                chars.update(chr(c) for c in range(ord(lo), ord(hi) + 1))
                i += 3; continue
            chars.add(ch); i += 1

        def pred(c):
            hit = c in chars or any(_class_match(c, cl) for cl in classes)
            return (not hit) if neg else hit
        return pred, quant
    if item.startswith('%') and len(item) == 2:
        cl = item[1]
        return (lambda c: _class_match(c, cl)), quant
    if item == '.':
        return (lambda c: True), quant
    if len(item) == 1:
        return (lambda c: c == item), quant
    return None


def lua_fast_gmatch_all(s, pat):
    """All matches of a single-class quantified pattern, in one linear scan."""
    f = _fast_item(pat)
    if not f:
        return None
    pred, quant = f
    out, i, n = [], 0, len(s)
    while i < n:
        j = i
        while j < n and pred(s[j]):
            j += 1
        run = j - i
        if quant == '+':
            if run:
                out.append(s[i:j])
        elif quant == '*':
            out.append(s[i:j])
        elif quant == '?':
            out.append(s[i] if run else '')
        else:  # '-'
            out.append(s[i] if run else '')
        i = j if run else i + 1
    return out


class LuaGmatchIter:
    __slots__ = ('s', 'pat', 'pos', 'cache', 'cache_pos')

    def __init__(self, s, pat):
        self.s, self.pat, self.pos = s, pat, 0
        self.cache = None
        self.cache_pos = 0


def lua_gmatch_next(it, *_):
    s, pat, pos = it.s, it.pat, it.pos
    if it.cache is None:
        it.cache = lua_fast_gmatch_all(s, pat if not pat.startswith('^') else pat)
        it.cache_pos = 0
    if it.cache is not None:
        if it.cache_pos >= len(it.cache):
            return []
        v = it.cache[it.cache_pos]
        it.cache_pos += 1
        return [v]
    if pos > len(s):
        return []
    for si in range(pos, len(s) + 1):
        p = _Pat(pat)
        caps = []
        r = p.match_here(s, si, caps)
        if r is not None:
            it.pos = max(r, si + 1)
            if caps:
                return list(caps)
            return [s[si:r]]
    it.pos = len(s) + 1
    return []


class LuaFunction:
    __slots__ = ('params', 'vararg', 'block', 'scope', 'name')

    def __init__(self, params, vararg, block, scope, name='?'):
        self.params, self.vararg, self.block, self.scope, self.name = \
            params, vararg, block, scope, name


class Builtin:
    __slots__ = ('fn', 'name')

    def __init__(self, fn, name='?'):
        self.fn, self.name = fn, name


class LuaError(Exception):
    def __init__(self, value):
        self.value = value


class BreakSignal(Exception):
    pass


class ReturnSignal(Exception):
    def __init__(self, values):
        self.values = values


# ===========================================================================
# Scope
# ===========================================================================
class Scope:
    __slots__ = ('vars', 'parent')

    def __init__(self, parent=None):
        self.vars = {}
        self.parent = parent

    def find(self, name):
        s = self
        while s is not None:
            if name in s.vars:
                return s
            s = s.parent
        return None

    def get(self, name):
        s = self.find(name)
        return None if s is None else s.vars[name]

    def set_existing(self, name, value):
        s = self.find(name)
        if s is None:
            return False
        s.vars[name] = value
        return True


# ===========================================================================
# Interpreter
# ===========================================================================
class Interp:
    """Instrumented Lua interpreter.

    hooks (all optional callables):
      on_table_get(table, key)          before a read
      on_table_set(table, key, value)   before a write
      on_call(fn, args)                 before a call
      on_return(fn, values)             after a call
    """

    MAX_STEPS = 4_000_000

    def __init__(self, hooks=None, out=None):
        self.hooks = hooks or {}
        self.out = out if out is not None else []
        self.steps = 0
        self.globals = LuaTable()
        self._install_stdlib()

    # -- helpers ---------------------------------------------------------
    def tick(self):
        self.steps += 1
        if self.steps > self.MAX_STEPS:
            raise LuaError('step budget exhausted')

    def hook(self, name, *args):
        fn = self.hooks.get(name)
        if fn is not None:
            fn(*args)

    # -- stdlib ----------------------------------------------------------
    def _install_stdlib(self):
        g = self.globals

        def lua_print(*args):
            self.out.append(' '.join(lua_tostring(a) for a in args))
            return None

        def tostring(v):
            return lua_tostring(v)

        def tonumber(v, base=None):
            if base is not None:
                try:
                    return int(str(v), int(base))
                except Exception:
                    return None
            if isinstance(v, bool):
                return None
            if isinstance(v, (int, float)):
                return v
            try:
                s = str(v).strip()
                if s.lower().startswith('0x'):
                    return int(s, 16)
                f = float(s)
                return int(f) if f.is_integer() else f
            except Exception:
                return None

        def lua_type(v):
            return lua_typename(v)

        def rawget(t, k):
            return t.get(k) if isinstance(t, LuaTable) else None

        def rawset(t, k, v):
            if isinstance(t, LuaTable):
                t.set(k, v)
            return t

        def setmetatable(t, mt):
            if isinstance(t, LuaTable):
                t.meta = mt if isinstance(mt, LuaTable) else None
            return t

        def getmetatable(t):
            return t.meta if isinstance(t, LuaTable) else None

        def rawequal(a, b):
            return lua_equal_raw(a, b)

        def next_(t, k=None, *_extra):
            if not isinstance(t, LuaTable):
                return None
            keys = list(t.hash.keys())
            if k is None:
                if not keys:
                    return []
                return [keys[0], t.hash[keys[0]]]
            try:
                idx = keys.index(normalize_key(k))
            except ValueError:
                return []
            if idx + 1 >= len(keys):
                return []
            nk = keys[idx + 1]
            return [nk, t.hash[nk]]

        def pairs(t):
            it = Builtin(lambda *a: _pairs_iter(t, *a), 'pairs_iter')
            return [it, t, None]

        def ipairs(t):
            def step(_t, i):
                i = (i or 0) + 1
                v = self.index(_t, i) if isinstance(_t, LuaTable) else None
                if v is None:
                    return []
                return [i, v]
            return [Builtin(step, 'ipairs_iter'), t, 0]

        def _pairs_iter(t, k=None, *_extra):
            return next_(t, k)

        def select(n, *args):
            if n == '#':
                return len(args)
            n = int(n)
            if n < 0:
                n = len(args) + n + 1
            return list(args[n - 1:])

        def error(msg, level=1):
            raise LuaError(msg)

        def pcall(fn, *args):
            try:
                r = self.call(fn, list(args))
                return [True] + list(r)
            except LuaError as e:
                return [False, e.value]
            except Exception as e:
                return [False, str(e)]

        def xpcall(fn, handler, *args):
            try:
                r = self.call(fn, list(args))
                return [True] + list(r)
            except LuaError as e:
                return [False, self.call(handler, [e.value])[0]]

        def unpack_(t, i=1, j=None):
            if not isinstance(t, LuaTable):
                return []
            j = t.length() if j is None else int(j)
            return [t.get(k) for k in range(int(i), j + 1)]

        # string / table / math libraries
        strlib = LuaTable()
        for nm in ('byte', 'char', 'sub', 'rep', 'reverse', 'lower', 'upper',
                   'len', 'format', 'gsub', 'find', 'match', 'gmatch', 'concat'):
            strlib.set(nm, Builtin(self._make_str_fn(nm), 'string.' + nm))
        tablib = LuaTable()
        tablib.set('concat', Builtin(lambda t, sep='': sep.join(
            lua_tostring(t.get(k)) for k in range(1, t.length() + 1)), 'table.concat'))
        tablib.set('insert', Builtin(lambda t, *a: _table_insert(t, *a), 'table.insert'))
        tablib.set('remove', Builtin(lambda t, i=None: _table_remove(t, i), 'table.remove'))
        tablib.set('unpack', Builtin(unpack_, 'table.unpack'))
        tablib.set('sort', Builtin(lambda t, cmp=None: _table_sort(t, cmp), 'table.sort'))
        tablib.set('getn', Builtin(lambda t: t.length(), 'table.getn'))
        mathlib = LuaTable()
        for nm, fn in (('floor', math.floor), ('ceil', math.ceil), ('abs', abs),
                       ('sqrt', math.sqrt), ('max', max), ('min', min),
                       ('fmod', math.fmod), ('pow', math.pow),
                       ('ldexp', lambda a, b: a * (2 ** b)),
                       ('frexp', lambda x: (math.frexp(x)[0], math.frexp(x)[1])),
                       ('log', math.log), ('huge', math.inf)):
            mathlib.set(nm, Builtin(fn, 'math.' + nm))

        g.set('print', Builtin(lua_print, 'print'))
        g.set('tostring', Builtin(tostring, 'tostring'))
        g.set('tonumber', Builtin(tonumber, 'tonumber'))
        g.set('type', Builtin(lua_type, 'type'))
        g.set('typeof', Builtin(lua_type, 'typeof'))
        g.set('rawget', Builtin(rawget, 'rawget'))
        g.set('rawset', Builtin(rawset, 'rawset'))
        g.set('rawequal', Builtin(rawequal, 'rawequal'))
        g.set('setmetatable', Builtin(setmetatable, 'setmetatable'))
        g.set('getmetatable', Builtin(getmetatable, 'getmetatable'))
        g.set('next', Builtin(next_, 'next'))
        g.set('pairs', Builtin(pairs, 'pairs'))
        g.set('ipairs', Builtin(ipairs, 'ipairs'))
        g.set('select', Builtin(select, 'select'))
        g.set('error', Builtin(error, 'error'))
        g.set('assert', Builtin(lambda v, m='assertion failed!': v if v else (_ for _ in ()).throw(LuaError(m)), 'assert'))
        g.set('pcall', Builtin(pcall, 'pcall'))
        g.set('xpcall', Builtin(xpcall, 'xpcall'))
        g.set('unpack', Builtin(unpack_, 'unpack'))
        g.set('string', strlib)
        g.set('table', tablib)
        g.set('math', mathlib)
        def _newproxy(arg=None):
            return LuaUserdata(meta=LuaTable() if arg else None)
        g.set('newproxy', Builtin(_newproxy, 'newproxy'))
        g.set('getfenv', Builtin(lambda f=None: g, 'getfenv'))
        g.set('setfenv', Builtin(lambda f, t: f, 'setfenv'))
        g.set('loadstring', Builtin(lambda s, n=None: LuaFunction.__new__(LuaFunction), 'loadstring'))
        g.set('_G', g)
        g.set('_VERSION', 'Lua 5.1')

    def _make_str_fn(self, nm):
        def byte(s, i=1, j=None):
            s = lua_checkstr(s)
            i = int(i)
            if i < 0:
                i = len(s) + i + 1
            j = i if j is None else int(j)
            if j < 0:
                j = len(s) + j + 1
            if j > len(s):
                j = len(s)
            if i < 1:
                i = 1
            if j < i:
                return []
            return [ord(c) for c in s[i - 1:j]]

        def char(*cs):
            return ''.join(chr(int(c) & 255) for c in cs)

        def sub(s, i, j=None):
            s = lua_checkstr(s)
            i = int(i)
            n = len(s)
            if i < 0:
                i = max(0, n + i + 1)
            elif i == 0:
                i = 1
            j = n if j is None else int(j)
            if j < 0:
                j = n + j + 1
            if j > n:
                j = n
            return s[i - 1:j] if j >= i else ''

        def rep(s, n, sep=''):
            return sep.join([lua_checkstr(s)] * int(n))

        def format(fmt, *args):
            return _lua_format(lua_checkstr(fmt), args)

        def gsub(s, pat, repl, n=None):
            s = lua_checkstr(s)
            out = []
            count = 0
            pos = 0
            limit = int(n) if n is not None else -1
            while pos <= len(s):
                if 0 <= limit <= count:
                    break
                best = None
                for si in range(pos, len(s) + 1):
                    p = _Pat(pat)
                    caps = []
                    r = p.match_here(s, si, caps)
                    if r is not None:
                        best = (si, r, caps)
                        break
                if best is None:
                    break
                si, r, caps = best
                if si > pos:
                    out.append(s[pos:si])
                whole = s[si:r]
                if isinstance(repl, str):
                    piece = []
                    k = 0
                    while k < len(repl):
                        ch = repl[k]
                        if ch == '%' and k + 1 < len(repl):
                            nc = repl[k + 1]
                            if nc == '0':
                                piece.append(whole)
                            elif nc.isdigit():
                                idx = int(nc) - 1
                                if 0 <= idx < len(caps) and isinstance(caps[idx], str):
                                    piece.append(caps[idx])
                            else:
                                piece.append(nc)
                            k += 2
                        else:
                            piece.append(ch)
                            k += 1
                    rep = ''.join(piece)
                elif isinstance(repl, LuaTable):
                    rep = lua_tostring(repl.get(caps[0] if caps else whole))
                else:
                    rargs = caps if caps else [whole]
                    rr = self.call(repl, [x if x is not None else whole for x in rargs])
                    rep = lua_tostring(rr[0]) if rr and rr[0] is not None else whole
                out.append(rep)
                count += 1
                if r == si:
                    if si < len(s):
                        out.append(s[si])
                    pos = si + 1
                else:
                    pos = r
            if pos <= len(s):
                out.append(s[pos:])
            return [''.join(out), count]

        def find(s, pat, init=1, plain=False):
            s, pat = lua_checkstr(s), lua_checkstr(pat)
            if plain:
                idx = s.find(pat, max(0, int(init) - 1))
                return [None] if idx < 0 else [idx + 1, idx + len(pat)]
            return lua_find(s, pat, init)

        def match(s, pat, init=1):
            return lua_match(lua_checkstr(s), lua_checkstr(pat), init)

        def gmatch(s, pat):
            src_s = lua_checkstr(s)
            pat = lua_checkstr(pat)
            it = LuaGmatchIter(src_s, pat)
            # Lua's gmatch returns three values: iterator, state, control
            return [Builtin(lambda *_a: lua_gmatch_next(it), 'gmatch_iter'), src_s, 0]

        def concat(t, sep=''):
            sep = lua_checkstr(sep)
            return sep.join(lua_tostring(t.get(k)) for k in range(1, t.length() + 1))

        simple = {'byte': byte, 'char': char, 'sub': sub, 'rep': rep,
                  'reverse': lambda s: lua_checkstr(s)[::-1],
                  'lower': lambda s: lua_checkstr(s).lower(),
                  'upper': lambda s: lua_checkstr(s).upper(),
                  'len': lambda s: len(lua_checkstr(s)),
                  'format': format, 'gsub': gsub, 'find': find,
                  'match': match, 'gmatch': gmatch, 'concat': concat}
        return simple[nm]

    # -- indexing with metatables ----------------------------------------
    def index(self, obj, key):
        self.hook('on_table_get', obj, key)
        if isinstance(obj, LuaTable):
            v = obj.get(key)
            if v is not None:
                return v
            mt = obj.meta
            if mt is not None:
                h = mt.get('__index')
                if isinstance(h, LuaTable):
                    return self.index(h, key)
                if isinstance(h, (LuaFunction, Builtin)):
                    r = self.call(h, [obj, key])
                    return r[0] if r else None
            return None
        if isinstance(obj, LuaUserdata):
            mt = obj.meta
            if mt is not None:
                h = mt.get('__index')
                if isinstance(h, LuaTable):
                    return self.index(h, key)
                if isinstance(h, (LuaFunction, Builtin)):
                    r = self.call(h, [obj, key])
                    return r[0] if r else None
                if isinstance(h, LuaUserdata) and h.payload is not None:
                    return self.index(h.payload, key)
            if obj.payload is not None and isinstance(obj.payload, LuaTable):
                return self.index(obj.payload, key)
            return None
        if isinstance(obj, str):
            return self.index(self.globals.get('string'), key)
        return None

    def setindex(self, obj, key, value):
        self.hook('on_table_set', obj, key, value)
        if isinstance(obj, LuaUserdata):
            mt = obj.meta
            if mt is not None:
                h = mt.get('__newindex')
                if isinstance(h, LuaTable):
                    self.setindex(h, key, value); return
                if isinstance(h, (LuaFunction, Builtin)):
                    self.call(h, [obj, key, value]); return
            if isinstance(obj.payload, LuaTable):
                self.setindex(obj.payload, key, value); return
            return
        if isinstance(obj, LuaTable):
            if obj.get(key) is None and obj.meta is not None:
                h = obj.meta.get('__newindex')
                if isinstance(h, LuaTable):
                    self.setindex(h, key, value); return
                if isinstance(h, (LuaFunction, Builtin)):
                    self.call(h, [obj, key, value]); return
            obj.set(key, value)

    # -- calls ------------------------------------------------------------
    def call(self, fn, args):
        self.tick()
        if isinstance(fn, Builtin):
            r = fn.fn(*args)
            if r is None:
                return []
            return r if isinstance(r, list) else [r]
        if isinstance(fn, LuaFunction):
            self.hook('on_call', fn, args)
            scope = Scope(fn.scope)
            for i, p in enumerate(fn.params):
                scope.vars[p] = args[i] if i < len(args) else None
            if fn.vararg:
                scope.vars['...'] = args[len(fn.params):]
            try:
                self.exec_block(fn.block, scope)
                res = []
            except ReturnSignal as r:
                res = r.values
            self.hook('on_return', fn, res)
            return res
        # __call metamethod
        if isinstance(fn, LuaTable) and fn.meta is not None:
            h = fn.meta.get('__call')
            if h is not None:
                return self.call(h, [fn] + list(args))
        raise LuaError('attempt to call a %s value' % lua_typename(fn))

    # -- statements -------------------------------------------------------
    def exec_block(self, block, scope):
        for st in block:
            self.tick()
            k = st[0]
            if k == 'local':
                vals = self.eval_list(st[2], scope)
                for i, nm in enumerate(st[1]):
                    scope.vars[nm] = vals[i] if i < len(vals) else None
            elif k == 'localrec':
                fn = self.eval(st[2], scope)
                scope.vars[st[1]] = fn
            elif k == 'assign':
                vals = self.eval_list(st[2], scope)
                for i, tgt in enumerate(st[1]):
                    v = vals[i] if i < len(vals) else None
                    self.assign_to(tgt, v, scope)
            elif k == 'compound':
                # x op= e  (Luau).  Read the target now, combine, write back.
                tgt, op, rhs_node = st[1], st[2], st[3]
                cur = self.eval(tgt, scope)
                rhs = self.eval(rhs_node, scope)
                self.assign_to(tgt, lua_binop(op, cur, rhs, self), scope)
            elif k == 'call':
                self.eval(st[1], scope)
            elif k == 'if':
                for cond, body in st[1]:
                    if truthy(self.eval(cond, scope)):
                        self.exec_block(body, Scope(scope))
                        break
                else:
                    if st[2] is not None:
                        self.exec_block(st[2], Scope(scope))
            elif k == 'while':
                while truthy(self.eval(st[1], scope)):
                    self.tick()
                    try:
                        self.exec_block(st[2], Scope(scope))
                    except BreakSignal:
                        break
            elif k == 'repeat':
                while True:
                    self.tick()
                    inner = Scope(scope)
                    try:
                        self.exec_block(st[1], inner)
                    except BreakSignal:
                        break
                    if truthy(self.eval(st[2], inner)):
                        break
            elif k == 'fornum':
                start = to_num(self.eval(st[2], scope))
                stop = to_num(self.eval(st[3], scope))
                step = 1 if st[4] is None else to_num(self.eval(st[4], scope))
                if step == 0:
                    step = 1
                v = start
                cond = (lambda x: x <= stop) if step > 0 else (lambda x: x >= stop)
                while cond(v):
                    self.tick()
                    inner = Scope(scope)
                    inner.vars[st[1]] = v
                    try:
                        self.exec_block(st[5], inner)
                    except BreakSignal:
                        break
                    v += step
            elif k == 'forin':
                vals = self.eval_list(st[2], scope)
                it = vals[0] if vals else None
                state = vals[1] if len(vals) > 1 else None
                ctrl = vals[2] if len(vals) > 2 else None
                while True:
                    self.tick()
                    r = self.call(it, [state, ctrl])
                    if not r or r[0] is None:
                        break
                    ctrl = r[0]
                    inner = Scope(scope)
                    for i, nm in enumerate(st[1]):
                        inner.vars[nm] = r[i] if i < len(r) else None
                    try:
                        self.exec_block(st[3], inner)
                    except BreakSignal:
                        break
            elif k == 'return':
                raise ReturnSignal(self.eval_list(st[1], scope))
            elif k == 'break':
                raise BreakSignal()
            elif k == 'do':
                self.exec_block(st[1], Scope(scope))
            else:
                raise LuaError('unknown statement %r' % (k,))

    def assign_to(self, tgt, value, scope):
        if tgt[0] == 'name':
            if not scope.set_existing(tgt[1], value):
                self.setindex(self.globals, tgt[1], value)
        elif tgt[0] == 'index':
            obj = self.eval(tgt[1], scope)
            key = self.eval(tgt[2], scope)
            self.setindex(obj, key, value)
        else:
            raise LuaError('cannot assign to %r' % (tgt[0],))

    # -- expressions ------------------------------------------------------
    def eval_list(self, exprs, scope):
        out = []
        for i, e in enumerate(exprs):
            if i == len(exprs) - 1 and e[0] in ('call', 'method', 'vararg'):
                v = self.eval(e, scope, multi=True)
                if isinstance(v, Multi):
                    out.extend(v.values)
                else:
                    out.append(v)
                continue
            v = self.eval(e, scope)
            if isinstance(v, Multi):
                out.append(v.values[0] if v.values else None)
            else:
                out.append(v)
        return out

    def eval(self, e, scope, multi=False):
        self.tick()
        k = e[0]
        if k == 'nil':
            return None
        if k == 'true':
            return True
        if k == 'false':
            return False
        if k == 'number':
            return e[1]
        if k == 'string':
            return e[1]
        if k == 'vararg':
            return Multi(list(scope.get('...') or []))
        if k == 'name':
            n = e[1]
            s = scope.find(n)
            if s is not None:
                return s.vars[n]
            return self.index(self.globals, n)
        if k == 'index':
            obj = self.eval(e[1], scope)
            key = self.eval(e[2], scope)
            return self.index(obj, key)
        if k == 'call':
            fn = self.eval(e[1], scope)
            args = self.eval_list(e[2], scope)
            r = self.call(fn, args)
            if not isinstance(r, list):
                r = [] if r is None else [r]
            return Multi(r) if multi else (r[0] if r else None)
        if k == 'method':
            obj = self.eval(e[1], scope)
            fn = self.index(obj, e[2])
            args = [obj] + self.eval_list(e[3], scope)
            r = self.call(fn, args)
            if not isinstance(r, list):
                r = [] if r is None else [r]
            return Multi(r) if multi else (r[0] if r else None)
        if k == 'func':
            return LuaFunction(e[1], e[2], e[3], scope)
        if k == 'table':
            t = LuaTable()
            for key, val in e[1]:
                if key is None:
                    t.set(t.length() + 1, self.eval(val, scope))
                else:
                    t.set(self.eval(key, scope), self.eval(val, scope))
            return t
        if k == 'binop':
            op = e[1]
            if op == 'and':
                a = self.eval(e[2], scope)
                return self.eval(e[3], scope) if truthy(a) else a
            if op == 'or':
                a = self.eval(e[2], scope)
                return a if truthy(a) else self.eval(e[3], scope)
            a = self.eval(e[2], scope)
            b = self.eval(e[3], scope)
            return lua_binop(op, a, b, self)
        if k == 'unop':
            a = self.eval(e[2], scope)
            op = e[1]
            if op == 'not':
                return not truthy(a)
            if op == '-':
                return -to_num(a)
            if op == '#':
                if isinstance(a, LuaTable):
                    if a.meta is not None and a.meta.get('__len') is not None:
                        r = self.call(a.meta.get('__len'), [a])
                        return r[0] if r else 0
                    return a.length()
                if isinstance(a, str):
                    return len(a)
                raise LuaError('attempt to get length of a %s value' % lua_typename(a))
        raise LuaError('unknown expression %r' % (k,))

    # -- convenience ------------------------------------------------------
    def run_source(self, src):
        return self.exec_block(parse(src), Scope())


class Multi:
    __slots__ = ('values',)

    def __init__(self, values):
        self.values = values


def truthy(v):
    return not (v is None or v is False)


def lua_typename(v):
    if v is None:
        return 'nil'
    if isinstance(v, bool):
        return 'boolean'
    if isinstance(v, (int, float)):
        return 'number'
    if isinstance(v, str):
        return 'string'
    if isinstance(v, LuaTable):
        return 'table'
    if isinstance(v, (LuaFunction, Builtin)) or callable(v):
        return 'function'
    if isinstance(v, LuaUserdata):
        return 'userdata'
    return 'userdata'


def lua_tostring(v):
    if v is None:
        return 'nil'
    if v is True:
        return 'true'
    if v is False:
        return 'false'
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return v
    if isinstance(v, LuaTable):
        return 'table: 0x%08x' % v.id
    if isinstance(v, LuaUserdata):
        return 'userdata: 0x%08x' % v.id
    return 'function: builtin'


def lua_checkstr(v):
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return lua_tostring(v)
    raise LuaError('bad argument (string expected, got %s)' % lua_typename(v))


def to_num(v):
    if isinstance(v, bool):
        raise LuaError('attempt to perform arithmetic on a boolean value')
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        try:
            f = float(v)
            return int(f) if f.is_integer() else f
        except ValueError:
            raise LuaError('attempt to perform arithmetic on a string value')
    raise LuaError('attempt to perform arithmetic on a %s value' % lua_typename(v))


def lua_equal_raw(a, b):
    if isinstance(a, (LuaTable, LuaFunction)) or isinstance(b, (LuaTable, LuaFunction)):
        return a is b
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def lua_binop(op, a, b, interp=None):
    if op == '..':
        return lua_tostring(a) + lua_tostring(b)
    if op in ('==', '~='):
        if isinstance(a, LuaTable) and a.meta is not None and a.meta.get('__eq'):
            r = interp.call(a.meta.get('__eq'), [a, b])
            eq = truthy(r[0] if r else None)
        else:
            eq = lua_equal_raw(a, b)
        return eq if op == '==' else not eq
    if op in ('<', '<=', '>', '>='):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) or \
           isinstance(a, str) and isinstance(b, str):
            return {'<': a < b, '<=': a <= b, '>': a > b, '>=': a >= b}[op]
        raise LuaError('attempt to compare %s with %s' % (lua_typename(a), lua_typename(b)))
    x, y = to_num(a), to_num(b)
    if op == '+':
        return x + y
    if op == '-':
        return x - y
    if op == '*':
        return x * y
    if op == '/':
        if y == 0:
            return math.inf if x > 0 else (-math.inf if x < 0 else float('nan'))
        return x / y
    if op == '%':
        if y == 0:
            return 0
        return x - math.floor(x / y) * y
    if op == '^':
        return x ** y
    if op == '//':
        return x // y
    raise LuaError('unknown operator %r' % op)


def _table_insert(t, *a):
    if len(a) == 1:
        t.set(t.length() + 1, a[0])
    else:
        pos, val = int(a[0]), a[1]
        n = t.length()
        for k in range(n, pos - 1, -1):
            t.set(k + 1, t.get(k))
        t.set(pos, val)
    return None


def _table_remove(t, pos=None):
    n = t.length()
    pos = n if pos is None else int(pos)
    v = t.get(pos)
    for k in range(pos, n):
        t.set(k, t.get(k + 1))
    t.set(n, None)
    return v


def _table_sort(t, cmp=None):
    vals = [t.get(k) for k in range(1, t.length() + 1)]
    if cmp is None:
        vals.sort(key=_sort_key)
    else:
        import functools
        vals.sort(key=functools.cmp_to_key(lambda a, b: -1 if truthy(cmp(a, b)) else 1))
    for i, v in enumerate(vals, 1):
        t.set(i, v)


def _sort_key(v):
    return (0, v) if isinstance(v, (int, float)) else (1, str(v))


def _lua_format(fmt, args):
    out, ai = [], 0
    i, n = 0, len(fmt)
    while i < n:
        c = fmt[i]
        if c != '%':
            out.append(c); i += 1; continue
        m = re.match(r'%[-+ 0#]*\d*(?:\.\d+)?[diouxXeEfgGqsc%]', fmt[i:])
        if not m:
            out.append(c); i += 1; continue
        spec = m.group(0)
        i += len(spec)
        if spec.endswith('%'):
            out.append('%'); continue
        conv = spec[-1]
        arg = args[ai] if ai < len(args) else None
        ai += 1
        if conv in 'diouxX':
            v = int(to_num(arg))
            py = '%' + spec[1:-1] + ('d' if conv in 'diu' else conv)
            try:
                out.append(py % v)
            except Exception:
                out.append(str(v))
        elif conv in 'eEfgG':
            try:
                out.append(('%' + spec[1:]) % float(to_num(arg)))
            except Exception:
                out.append(str(arg))
        elif conv == 'q':
            out.append('"' + str(arg).replace('\\', '\\\\').replace('"', '\\"') + '"')
        elif conv == 's':
            out.append(('%' + spec[1:-1] + 's') % lua_tostring(arg))
        elif conv == 'c':
            out.append(chr(int(to_num(arg))))
    return ''.join(out)


# ===========================================================================
# Layout normaliser
# ===========================================================================
def split_statements(src):
    """Insert newlines after statement separators without touching any byte.

    Obfuscators ship one enormous line so a runtime error only ever names line
    1.  Adding a newline after every top-level `;` (and after `end`) outside
    strings and comments keeps the program byte-identical while giving dynamic
    diagnosis real line numbers.
    """
    out = []
    i, n = 0, len(src)
    depth = 0
    while i < n:
        c = src[i]
        if c == '-' and src.startswith('--', i):
            m = re.match(r'--\[(=*)\[', src[i:])
            if m:
                close = ']' + m.group(1) + ']'
                j = src.find(close, i + len(m.group(0)))
                j = n if j < 0 else j + len(close)
            else:
                j = src.find('\n', i)
                j = n if j < 0 else j + 1
            out.append(src[i:j]); i = j; continue
        if c in '"\'':
            q = c; j = i + 1
            while j < n:
                if src[j] == '\\':
                    j += 2; continue
                if src[j] == q:
                    j += 1; break
                if src[j] == '\n':
                    j += 1; break
                j += 1
            out.append(src[i:j]); i = j; continue
        if c == '[':
            m = re.match(r'\[(=*)\[', src[i:])
            if m:
                close = ']' + m.group(1) + ']'
                j = src.find(close, i + len(m.group(0)))
                j = n if j < 0 else j + len(close)
                out.append(src[i:j]); i = j; continue
        if c in '([{':
            depth += 1
        elif c in ')]}':
            depth = max(0, depth - 1)
        if c == ';':
            out.append(';\n'); i += 1; continue
        if c.isalpha() or c == '_':
            j = i
            while j < n and (src[j].isalnum() or src[j] == '_'):
                j += 1
            w = src[i:j]
            out.append(w)
            if w in ('end', 'do') and j < n and src[j] not in '.,)]}:' and (j >= n or not (src[j].isalnum() or src[j] == '_')):
                # a real block terminator: safe to start a new line after it
                k = j
                while k < n and src[k] in ' \t':
                    k += 1
                if k < n and src[k] not in '.,)]}:/\\*+-%^<>~=':
                    out.append('\n')
            i = j; continue
        out.append(c); i += 1
    return ''.join(out)


def _escape_lua_string(s):
    if isinstance(s, bytes):
        s = s.decode('latin-1')
    out = []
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
    return ''.join(out)
