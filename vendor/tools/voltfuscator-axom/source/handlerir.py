import base64
from collections import Counter as counter2, defaultdict
from luaast import node2, walk, emit, expr
from staticpasses import unparen, number, model2, unknown2, truth, rootbinding

def jsonexpr(e):
    if e is None:
        return None
    if isinstance(e, (list, tuple)):
        return [jsonexpr(x) for x in e]
    if isinstance(e, dict):
        return {k: jsonexpr(v) for k, v in e.items()}
    if not isinstance(e, node2):
        return e
    if e.tag == 'lit':
        value = e['value']
        if isinstance(value, bytes):
            return {'op': 'bytes', 'base64': base64.b64encode(value).decode()}
        return {'op': 'constant', 'value': value}
    return {'op': e.tag, **{key: jsonexpr(value) for key, value in e.d.items()}}

def references(e):
    return {x.get('binding', 'g:' + x['name']) for x in walk(e) if x.tag == 'var'}

def instruction(s):
    out = {'op': s.tag}
    reads = set()
    writes = set()
    if s.tag in ('assign', 'local'):
        targets = s.get('targets', s.get('names', []))
        out['targets'] = [jsonexpr(x) for x in targets]
        out['values'] = [jsonexpr(x) for x in s['values']]
        reads |= references(s['values'])
        for target in targets:
            if target.tag == 'var':
                writes.add(target.get('binding', 'g:' + target['name']))
            else:
                reads |= references(target)
        out['assignment_semantics'] = 'Lua parallel assignment; final call/vararg may supply multiple values'
    elif s.tag == 'localfunc':
        out['target'] = jsonexpr(s['name'])
        out['function'] = jsonexpr(s['func'])
        writes |= references(s['name'])
        reads |= references(s['func']) - writes
    else:
        for k, v in s.d.items():
            if isinstance(v, node2):
                out[k] = jsonexpr(v)
            elif isinstance(v, list):
                out[k] = [jsonexpr(x) for x in v]
            else:
                out[k] = v
        reads |= references(s)
        if s.tag == 'compound' and s['target'].tag == 'var':
            writes |= references(s['target'])
    out['reads'] = sorted(reads)
    out['writes'] = sorted(writes)
    return out

class cfg2:

    def __init__(self):
        self.blocks = []
        self.entry = self.new('entry')

    def new(self, label):
        i = len(self.blocks)
        self.blocks.append({'id': i, 'label': label, 'instructions': [], 'terminator': None})
        return i

    def terminate(self, b, op, **kw):
        self.blocks[b]['terminator'] = {'op': op, **kw}

    def seq(self, body, current, breakto=None, continueto=None):
        for s in body:
            if current is None:
                current = self.new('unreachable')
            t = s.tag
            if t == 'do':
                current = self.seq(s['body'], current, breakto, continueto)
            elif t == 'if':
                join = self.new('if_join')
                test = current
                for i, (cond, branch) in enumerate(s['arms']):
                    yes = self.new('if_true')
                    no = self.new('if_next' if i + 1 < len(s['arms']) else 'if_else')
                    self.terminate(test, 'branch', condition=jsonexpr(cond), reads=sorted(references(cond)), true=yes, false=no)
                    end = self.seq(branch, yes, breakto, continueto)
                    if end is not None:
                        self.terminate(end, 'jump', target=join)
                    test = no
                end = self.seq(s['other'], test, breakto, continueto)
                if end is not None:
                    self.terminate(end, 'jump', target=join)
                current = join
            elif t in ('while', 'repeat'):
                head = self.new(t + '_head')
                loop = self.new(t + '_body')
                after = self.new(t + '_exit')
                self.terminate(current, 'jump', target=loop if t == 'repeat' else head)
                end = self.seq(s['body'], loop, after, head)
                if end is not None:
                    self.terminate(end, 'jump', target=head)
                self.terminate(head, 'branch', condition=jsonexpr(s['cond']), reads=sorted(references(s['cond'])), true=after if t == 'repeat' else loop, false=loop if t == 'repeat' else after)
                current = after
            elif t in ('fornum', 'forin'):
                head = self.new(t + '_head')
                loop = self.new(t + '_body')
                step = self.new(t + '_step')
                after = self.new(t + '_exit')
                if t == 'fornum':
                    record = {'op': t + '_prepare', 'variable': jsonexpr(s['name']), 'start': jsonexpr(s['start']), 'end': jsonexpr(s['end']), 'step': jsonexpr(s['step']), 'reads': sorted(references([s['start'], s['end'], s['step']])), 'writes': sorted(references(s['name']))}
                else:
                    record = {'op': t + '_prepare', 'variables': [jsonexpr(x) for x in s['names']], 'values': [jsonexpr(x) for x in s['values']], 'reads': sorted(references(s['values'])), 'writes': sorted(references(s['names']))}
                self.blocks[current]['instructions'].append(record)
                self.terminate(current, 'jump', target=head)
                self.terminate(head, t + '_next', true=loop, false=after, loop_binding=jsonexpr(s.get('name')) if t == 'fornum' else [jsonexpr(x) for x in s['names']], writes=sorted(references(s['name'] if t == 'fornum' else s['names'])))
                end = self.seq(s['body'], loop, after, step)
                if end is not None:
                    self.terminate(end, 'jump', target=step)
                self.terminate(step, 'jump', target=head)
                current = after
            elif t == 'return':
                self.terminate(current, 'return', values=[jsonexpr(x) for x in s['values']], reads=sorted(references(s['values'])))
                current = None
            elif t in ('break', 'continue'):
                target = breakto if t == 'break' else continueto
                self.terminate(current, 'jump', target=target) if target is not None else self.terminate(current, 'external_' + t)
                current = None
            else:
                self.blocks[current]['instructions'].append(instruction(s))
        return current

    def build(self, body):
        end = self.seq(body, self.entry)
        if end is not None:
            self.terminate(end, 'handler_fallthrough')
        for block in self.blocks:
            if block['terminator'] is None:
                block['terminator'] = {'op': 'unreachable'}
        graph = {b['id']: successors(b['terminator']) for b in self.blocks}
        return {'schema': 'voltfuscator.handler-cfg.v1', 'scope': 'interpreter_handler_not_decoded_program', 'entry': self.entry, 'blocks': self.blocks, 'analysis': analyzegraph(graph, self.entry), 'dataflow': liveness(self.blocks)}

def successors(term):
    if term['op'] == 'jump':
        return [term['target']]
    if term['op'] in ('branch', 'fornum_next', 'forin_next'):
        return [term['true'], term['false']]
    return []

def analyzegraph(graph, entry):
    graph = {k: list(v) for k, v in graph.items()}
    pred = {k: set() for k in graph}
    for k, vs in graph.items():
        for v in vs:
            pred.setdefault(v, set()).add(k)
    reachable = set()
    todo = [entry]
    while todo:
        k = todo.pop()
        if k in reachable:
            continue
        reachable.add(k)
        todo.extend(graph.get(k, []))
    dom = {k: {entry} if k == entry else set(reachable) for k in reachable}
    changed = True
    while changed:
        changed = False
        for k in sorted(reachable):
            if k == entry:
                continue
            ps = pred[k] & reachable
            value = {k} | (set.intersection(*(dom[p] for p in ps)) if ps else set())
            if value != dom[k]:
                dom[k] = value
                changed = True
    backedges = []
    loops = []
    for tail, vs in graph.items():
        if tail not in reachable:
            continue
        for head in vs:
            if head in dom[tail]:
                backedges.append([tail, head])
                members = {head, tail}
                todo = [] if tail == head else [tail]
                while todo:
                    at = todo.pop()
                    for p in pred[at] & reachable:
                        if p not in members:
                            members.add(p)
                            todo.append(p)
                loops.append({'header': head, 'latch': tail, 'blocks': sorted(members)})
    exits = {k for k in reachable if not graph.get(k)}
    canexit = set(exits)
    todo = list(exits)
    while todo:
        for p in pred[todo.pop()] & reachable:
            if p not in canexit:
                canexit.add(p)
                todo.append(p)
    post = {k: {k} if k in exits else set(canexit) for k in canexit}
    changed = True
    while changed:
        changed = False
        for k in sorted(canexit - exits):
            vs = [v for v in graph[k] if v in canexit]
            value = {k} | (set.intersection(*(post[v] for v in vs)) if vs else set())
            if value != post[k]:
                post[k] = value
                changed = True
    return {'reachable': sorted(reachable), 'unreachable': sorted(set(graph) - reachable), 'dominators': {str(k): sorted(v) for k, v in dom.items()}, 'postdominators_to_reachable_exits': {str(k): sorted(v) for k, v in post.items()}, 'no_reachable_exit': sorted(reachable - canexit), 'backedges': backedges, 'natural_loops': loops}

def liveness(blocks):
    uses = {}
    defs = {}
    livein = {b['id']: set() for b in blocks}
    liveout = {b['id']: set() for b in blocks}
    for b in blocks:
        u = set()
        d = set()
        for ins in b['instructions'] + [b['terminator']]:
            u.update(set(ins.get('reads', [])) - d)
            d.update(ins.get('writes', []))
        uses[b['id']] = u
        defs[b['id']] = d
    changed = True
    while changed:
        changed = False
        for b in reversed(blocks):
            k = b['id']
            o = set().union(*(livein[x] for x in successors(b['terminator']))) if successors(b['terminator']) else set()
            i = uses[k] | o - defs[k]
            if o != liveout[k] or i != livein[k]:
                liveout[k] = o
                livein[k] = i
                changed = True
    return {str(k): {'use': sorted(uses[k]), 'def': sorted(defs[k]), 'live_in': sorted(livein[k]), 'live_out': sorted(liveout[k])} for k in livein}

def comparison(e):
    e = unparen(e)
    if e.tag != 'binary' or e['op'] not in ('==', '~=', '<', '>', '<=', '>='):
        return None
    a, b = (unparen(e['left']), unparen(e['right']))
    if a.tag == 'lit' and b.tag == 'var':
        a, b = (b, a)
    if a.tag == 'var' and b.tag == 'lit' and number(b['value']):
        return (a, b['value'], e['op'])
    return None

def opcodecatalog(tree):
    candidates = []

    def scan(value):
        if isinstance(value, node2):
            hist = defaultdict(set)
            if value.tag == 'function':
                for s in value['body']:
                    scan(s)
                return hist
            for child in value.d.values():
                sub = scan(child)
                for binding, values in sub.items():
                    hist[binding] |= values
            if value.tag == 'if':
                for c, b in value['arms']:
                    cmp = comparison(c)
                    if cmp and cmp[2] == '==' and (0 <= cmp[1] <= 255):
                        hist[cmp[0].get('binding')].add(cmp[1])
                cmp = comparison(value['arms'][0][0])
                if cmp and len(hist[cmp[0].get('binding')]) >= 12:
                    candidates.append((value, cmp[0], set(hist[cmp[0].get('binding')])))
            return hist
        if isinstance(value, (list, tuple)):
            hist = defaultdict(set)
            for child in value:
                for binding, values in scan(child).items():
                    hist[binding] |= values
            return hist
        return {}
    scan(tree)
    for loop in walk(tree):
        if loop.tag != 'while':
            continue
        for root in loop['body']:
            if root.tag != 'if' or len(list(walk(root))) < 20:
                continue
            cmp = comparison(root['arms'][0][0])
            if not cmp:
                continue
            selector = cmp[0]
            binding = selector.get('binding')
            fetch = False
            for sibling in loop['body']:
                if sibling is root:
                    continue
                for stmt in walk(sibling):
                    if stmt.tag == 'assign' and any((t.tag == 'var' and t.get('binding') == binding for t in stmt['targets'])) and any((unparen(v).tag in ('call', 'method') for v in stmt['values'])):
                        fetch = True
            if not fetch:
                continue
            values = set()
            for stmt in walk(root):
                if stmt.tag == 'if':
                    for cond, body in stmt['arms']:
                        cp = comparison(cond)
                        if cp and cp[0].get('binding') == binding and (cp[2] == '==') and (0 <= cp[1] <= 255):
                            values.add(cp[1])
            if values:
                candidates.append((root, selector, values))
    candidates.sort(key=lambda x: -len(x[2]))
    covered = set()
    out = []
    model = model2([], {})

    def select(root, binding, opcode):
        current = root
        for value2 in range(64):
            if current.tag != 'if':
                return None
            chosen = None
            hit = False
            for cond, body in current['arms']:
                cmp = comparison(cond)
                if not cmp or cmp[0].get('binding') != binding:
                    return None
                value = model.evaluate(cond, {binding: opcode})
                if value is unknown2:
                    return None
                if truth(value):
                    chosen = body
                    hit = cmp[2] == '=='
                    break
            if chosen is None:
                chosen = current['other']
            if hit:
                return chosen
            if len(chosen) == 1 and chosen[0].tag == 'if':
                current = chosen[0]
            else:
                return None
        return None
    for root, selector, values in candidates:
        if id(root) in covered:
            continue
        handlers = []
        for opcode in sorted(values):
            body = select(root, selector.get('binding'), opcode)
            if body is None:
                continue
            cfg = cfg2().build(body)
            effects = counter2()
            for x in walk(body):
                if x.tag in ('binary', 'unary'):
                    effects[x['op']] += 1
                elif x.tag in ('call', 'method', 'index', 'return', 'function'):
                    effects[x.tag] += 1
            handlers.append({'opcode': int(opcode), 'body': body, 'cfg': cfg, 'expression_effect_counts': dict(effects)})
        if not handlers:
            continue
        covered.update((id(x) for x in walk(root)))
        out.append({'id': len(out), 'selector': selector['name'], 'selector_binding': selector.get('binding'), 'handlers': handlers, 'semantic_opcode_names_assigned': False})
    return out

def dotgraph(cfg, title='handler'):
    lines = ['digraph cfg {', '  label="' + title + '";']
    for b in cfg['blocks']:
        lines.append(f"""  b{b['id']} [label="B{b['id']}: {b['label']} / {b['terminator']['op']}"];""")
        for v in successors(b['terminator']):
            lines.append(f"  b{b['id']} -> b{v};")
    return '\n'.join(lines + ['}']) + '\n'
