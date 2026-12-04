from dataclasses import dataclass, field
import math
from voltfuscatordeobfuscate import lex, lualiteral, decodeerror

@dataclass
class node2:
    tag: str
    d: dict = field(default_factory=dict)

    def __getitem__(self, k):
        return self.d[k]

    def get(self, k, default=None):
        return self.d.get(k, default)

def n(tag, **kwargs):
    return node2(tag, kwargs)

def lit(value):
    return n('lit', value=value)

def var(name):
    return n('var', name=name)

class parseerror(decodeerror):
    pass

class parser2:
    bp2 = {'or': 1, 'and': 2, '<': 3, '>': 3, '<=': 3, '>=': 3, '~=': 3, '==': 3, '..': 4, '+': 5, '-': 5, '*': 6, '/': 6, '//': 6, '%': 6, '^': 8}

    def __init__(self, source):
        self.ts = lex(source)
        self.i = 0

    def peek(self, offset=0):
        return self.ts[self.i + offset].text if self.i + offset < len(self.ts) else '<eof>'

    def take(self, text=None):
        if self.i >= len(self.ts):
            raise parseerror('Unexpected EOF')
        t = self.ts[self.i]
        if text is not None and t.text != text:
            raise parseerror(f'Expected {text!r}, got {t.text!r} at byte {t.start}')
        self.i += 1
        return t

    def accept(self, text):
        if self.peek() == text:
            self.i += 1
            return True
        return False

    def name(self):
        t = self.take()
        if t.kind != 'id':
            raise parseerror(f'Expected identifier at byte {t.start}')
        return t.text

    def block(self, stops=('<eof>',)):
        out = []
        while self.peek() not in stops:
            if self.accept(';'):
                continue
            out.append(self.statement())
        return out

    def exprs(self):
        out = [self.expr()]
        while self.accept(','):
            out.append(self.expr())
        return out

    def statement(self):
        t = self.peek()
        if t == 'local':
            self.take()
            if self.accept('function'):
                name = self.name()
                f = self.function()
                return n('localfunc', name=var(name), func=f)
            names = [var(self.name())]
            while self.accept(','):
                names.append(var(self.name()))
            vals = self.exprs() if self.accept('=') else []
            return n('local', names=names, values=vals)
        if t == 'function':
            self.take()
            target = var(self.name())
            method = False
            while self.peek() in ('.', ':'):
                method = self.take().text == ':'
                target = n('index', base=target, key=lit(self.name().encode()))
                if method:
                    break
            f = self.function()
            if method:
                f['params'].insert(0, var('self'))
            return n('assign', targets=[target], values=[f])
        if t == 'if':
            self.take()
            arms = []
            cond = self.expr()
            self.take('then')
            body = self.block(('elseif', 'else', 'end'))
            arms.append((cond, body))
            while self.accept('elseif'):
                cond = self.expr()
                self.take('then')
                arms.append((cond, self.block(('elseif', 'else', 'end'))))
            other = self.block(('end',)) if self.accept('else') else []
            self.take('end')
            return n('if', arms=arms, other=other)
        if t == 'while':
            self.take()
            cond = self.expr()
            self.take('do')
            body = self.block(('end',))
            self.take('end')
            return n('while', cond=cond, body=body)
        if t == 'repeat':
            self.take()
            body = self.block(('until',))
            self.take('until')
            return n('repeat', body=body, cond=self.expr())
        if t == 'for':
            self.take()
            names = [var(self.name())]
            if self.accept('='):
                start = self.expr()
                self.take(',')
                end = self.expr()
                step = self.expr() if self.accept(',') else lit(1)
                self.take('do')
                body = self.block(('end',))
                self.take('end')
                return n('fornum', name=names[0], start=start, end=end, step=step, body=body)
            while self.accept(','):
                names.append(var(self.name()))
            self.take('in')
            values = self.exprs()
            self.take('do')
            body = self.block(('end',))
            self.take('end')
            return n('forin', names=names, values=values, body=body)
        if t == 'do':
            self.take()
            body = self.block(('end',))
            self.take('end')
            return n('do', body=body)
        if t == 'return':
            self.take()
            values = [] if self.peek() in (';', 'end', 'else', 'elseif', 'until', '<eof>') else self.exprs()
            return n('return', values=values)
        if t in ('break', 'continue'):
            self.take()
            return n(t)
        first = self.expr()
        if self.peek() in ('=', ',', '+=', '-=', '*=', '/=', '//=', '%=', '^=', '..='):
            targets = [first]
            while self.accept(','):
                targets.append(self.expr())
            op = self.take().text
            if op == '=':
                return n('assign', targets=targets, values=self.exprs())
            if len(targets) != 1:
                raise parseerror('Compound assignment has multiple targets')
            return n('compound', target=targets[0], op=op[:-1], value=self.expr())
        if first.tag not in ('call', 'method'):
            raise parseerror(f'Unexpected expression statement before {self.peek()!r}')
        return n('callstat', expr=first)

    def function(self):
        self.take('(')
        params = []
        variadic = False
        if self.peek() != ')':
            while True:
                if self.accept('...'):
                    variadic = True
                    break
                params.append(var(self.name()))
                if not self.accept(','):
                    break
        self.take(')')
        body = self.block(('end',))
        self.take('end')
        return n('function', params=params, variadic=variadic, body=body)

    def expr(self, minbp=0):
        t = self.take()
        text = t.text
        if text in ('not', '-', '#', '~'):
            left = n('unary', op=text, arg=self.expr(7))
        elif text == '(':
            left = n('paren', expr=self.expr())
            self.take(')')
        elif text == 'function':
            left = self.function()
        elif text == '{':
            fields = []
            while self.peek() != '}':
                if self.accept('['):
                    key = self.expr()
                    self.take(']')
                    self.take('=')
                    value = self.expr()
                elif self.i + 1 < len(self.ts) and self.ts[self.i].kind == 'id' and (self.peek(1) == '='):
                    key = lit(self.name().encode())
                    self.take('=')
                    value = self.expr()
                else:
                    key = None
                    value = self.expr()
                fields.append((key, value))
                if not self.accept(',') and (not self.accept(';')):
                    break
            self.take('}')
            left = n('table', fields=fields)
        elif t.kind == 'number':
            value = t.value
            if value is None:
                try:
                    value = float.fromhex(text) if text.lower().startswith('0x') else float(text)
                except ValueError:
                    raise parseerror('Unsupported number ' + text)
            left = lit(value)
        elif t.kind == 'string':
            left = lit(t.value)
        elif text in ('true', 'false', 'nil'):
            left = lit({'true': True, 'false': False, 'nil': None}[text])
        elif text == '...':
            left = n('vararg')
        elif t.kind == 'id':
            left = var(text)
        else:
            raise parseerror(f'Unexpected token {text!r} at byte {t.start}')
        while True:
            op = self.peek()
            if op == '[':
                self.take()
                key = self.expr()
                self.take(']')
                left = n('index', base=left, key=key)
            elif op == '.':
                self.take()
                left = n('index', base=left, key=lit(self.name().encode()))
            elif op == ':':
                self.take()
                name = self.name()
                args = self.arguments()
                left = n('method', base=left, name=name, args=args)
            elif op in ('(', '{') or (self.i < len(self.ts) and self.ts[self.i].kind == 'string'):
                left = n('call', func=left, args=self.arguments())
            else:
                break
        while self.peek() in self.bp2 and self.bp2[self.peek()] >= minbp:
            op = self.take().text
            bp = self.bp2[op]
            right = self.expr(bp if op in ('^', '..') else bp + 1)
            left = n('binary', op=op, left=left, right=right)
        return left

    def arguments(self):
        if self.accept('('):
            args = [] if self.peek() == ')' else self.exprs()
            self.take(')')
            return args
        if self.peek() == '{':
            return [self.expr(9)]
        if self.i < len(self.ts) and self.ts[self.i].kind == 'string':
            return [lit(self.take().value)]
        raise parseerror('Expected call arguments')

    def parse(self):
        out = self.block()
        if self.i != len(self.ts):
            raise parseerror('Trailing tokens')
        return out

def walk(obj):
    if isinstance(obj, node2):
        yield obj
        for value in obj.d.values():
            yield from walk(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            yield from walk(value)

def expr(e):
    t = e.tag
    if t == 'lit':
        v = e['value']
        if isinstance(v, bytes):
            return lualiteral(v)
        if v is None:
            return 'nil'
        if v is True:
            return 'true'
        if v is False:
            return 'false'
        if not math.isfinite(v):
            return '(0 / 0)' if math.isnan(v) else '(-1 / 0)' if v < 0 else '(1 / 0)'
        return str(v)
    if t == 'var':
        return e['name']
    if t == 'vararg':
        return '...'
    if t == 'paren':
        return '(' + expr(e['expr']) + ')'
    if t == 'unary':
        return '(' + e['op'] + ' ' + expr(e['arg']) + ')'
    if t == 'binary':
        return '(' + expr(e['left']) + ' ' + e['op'] + ' ' + expr(e['right']) + ')'
    if t == 'index':
        return '(' + expr(e['base']) + ')[' + expr(e['key']) + ']'
    if t == 'call':
        return '(' + expr(e['func']) + ')(' + ', '.join(map(expr, e['args'])) + ')'
    if t == 'method':
        return '(' + expr(e['base']) + '):' + e['name'] + '(' + ', '.join(map(expr, e['args'])) + ')'
    if t == 'table':
        return '{' + ', '.join((('[' + expr(k) + '] = ' if k is not None else '') + expr(v) for k, v in e['fields'])) + '}'
    if t == 'function':
        params = [x['name'] for x in e['params']] + (['...'] if e['variadic'] else [])
        return 'function(' + ', '.join(params) + ')\n' + emit(e['body'], 1) + 'end'
    raise parseerror('Cannot emit expression ' + t)

def emit(block, indent=0):
    lines = []
    pad = '    ' * indent
    for s in block:
        t = s.tag
        if t == 'local':
            text = 'local ' + ', '.join((x['name'] for x in s['names'])) + (' = ' + ', '.join(map(expr, s['values'])) if s['values'] else '')
        elif t == 'localfunc':
            f = s['func']
            params = [x['name'] for x in f['params']] + (['...'] if f['variadic'] else [])
            text = 'local function ' + s['name']['name'] + '(' + ', '.join(params) + ')\n' + emit(f['body'], indent + 1) + pad + 'end'
        elif t == 'assign':
            text = ', '.join(map(expr, s['targets'])) + ' = ' + ', '.join(map(expr, s['values']))
        elif t == 'compound':
            text = expr(s['target']) + ' ' + s['op'] + '= ' + expr(s['value'])
        elif t == 'callstat':
            text = expr(s['expr'])
        elif t == 'return':
            text = 'return' + (' ' + ', '.join(map(expr, s['values'])) if s['values'] else '')
        elif t in ('break', 'continue'):
            text = t
        elif t == 'do':
            text = 'do\n' + emit(s['body'], indent + 1) + pad + 'end'
        elif t == 'while':
            text = 'while ' + expr(s['cond']) + ' do\n' + emit(s['body'], indent + 1) + pad + 'end'
        elif t == 'repeat':
            text = 'repeat\n' + emit(s['body'], indent + 1) + pad + 'until ' + expr(s['cond'])
        elif t == 'fornum':
            text = 'for ' + s['name']['name'] + ' = ' + ', '.join((expr(s[k]) for k in ('start', 'end', 'step'))) + ' do\n' + emit(s['body'], indent + 1) + pad + 'end'
        elif t == 'forin':
            text = 'for ' + ', '.join((x['name'] for x in s['names'])) + ' in ' + ', '.join(map(expr, s['values'])) + ' do\n' + emit(s['body'], indent + 1) + pad + 'end'
        elif t == 'if':
            chunks = []
            for i, (cond, body) in enumerate(s['arms']):
                chunks.append(('if ' if i == 0 else pad + 'elseif ') + expr(cond) + ' then\n' + emit(body, indent + 1))
            if s['other']:
                chunks.append(pad + 'else\n' + emit(s['other'], indent + 1))
            text = ''.join(chunks) + pad + 'end'
        else:
            raise parseerror('Cannot emit statement ' + t)
        lines.append(pad + text + ';\n')
    return ''.join(lines)

class binder2:

    def __init__(self):
        self.serial = 0
        self.writes = {}

    def declare(self, x, scope):
        self.serial += 1
        key = 'b' + str(self.serial)
        scope[x['name']] = key
        x.d['binding'] = key
        return key

    def reference(self, x, scope):
        x.d['binding'] = scope.get(x['name'], 'g:' + x['name'])

    def write(self, x):
        if x.tag == 'var':
            self.writes[x['binding']] = self.writes.get(x['binding'], 0) + 1

    def expression(self, e, scope):
        if not isinstance(e, node2):
            return
        if e.tag == 'var':
            self.reference(e, scope)
        elif e.tag == 'function':
            sub = scope.copy()
            for p in e['params']:
                self.declare(p, sub)
                self.write(p)
            self.block(e['body'], sub)
        else:
            for value in e.d.values():
                if isinstance(value, node2):
                    self.expression(value, scope)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, node2):
                            self.expression(item, scope)
                        elif isinstance(item, tuple):
                            for child in item:
                                if isinstance(child, node2):
                                    self.expression(child, scope)

    def block(self, body, scope=None):
        if scope is None:
            scope = {}
        for s in body:
            t = s.tag
            if t == 'local':
                for e in s['values']:
                    self.expression(e, scope)
                for x in s['names']:
                    self.declare(x, scope)
                    self.write(x)
            elif t == 'localfunc':
                self.declare(s['name'], scope)
                self.write(s['name'])
                self.expression(s['func'], scope)
            elif t == 'assign':
                for e in s['values'] + s['targets']:
                    self.expression(e, scope)
                for x in s['targets']:
                    self.write(x)
            elif t == 'compound':
                self.expression(s['target'], scope)
                self.expression(s['value'], scope)
                self.write(s['target'])
            elif t == 'if':
                for cond, block in s['arms']:
                    self.expression(cond, scope)
                    self.block(block, scope.copy())
                self.block(s['other'], scope.copy())
            elif t in ('while', 'repeat', 'do'):
                sub = scope.copy()
                if t == 'while':
                    self.expression(s['cond'], scope)
                self.block(s['body'], sub)
                if t == 'repeat':
                    self.expression(s['cond'], sub)
            elif t in ('fornum', 'forin'):
                sub = scope.copy()
                for e in [s['start'], s['end'], s['step']] if t == 'fornum' else s['values']:
                    self.expression(e, scope)
                for x in [s['name']] if t == 'fornum' else s['names']:
                    self.declare(x, sub)
                    self.write(x)
                self.block(s['body'], sub)
            else:
                for value in s.d.values():
                    if isinstance(value, node2):
                        self.expression(value, scope)
                    elif isinstance(value, list):
                        for e in value:
                            if isinstance(e, node2):
                                self.expression(e, scope)
        return self
