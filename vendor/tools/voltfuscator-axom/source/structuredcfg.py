from luaast import n, lit, var, walk
from programdecode import programerror

def jumptargets(body):
    out = set()
    for s in body:
        if s.tag == 'jump':
            out.add(s['pc'])
        elif s.tag == 'if':
            for c, b in s['arms']:
                out.update(jumptargets(b))
            out.update(jumptargets(s['other']))
        elif s.tag == 'do':
            out.update(jumptargets(s['body']))
    return out

def finalizestructured(body):
    import copy
    from luaast import node2
    body = copy.deepcopy(body)

    def sequence(statements, depth):
        result = []
        for statement in statements:
            visit(statement, depth)
            result.append(statement)
            if statement.tag in ('return', 'break', 'continue'):
                break
        return result

    def visit(value, depth):
        if isinstance(value, node2):
            if value.tag == 'jump':
                raise programerror('analysis jump escaped source structuring')
            if value.tag in ('break', 'continue') and depth == 0:
                raise programerror('structured transfer escaped source loop')
            if value.tag == 'function':
                value.d['body'] = sequence(value['body'], 0)
                return
            if value.tag == 'if':
                for condition, value2 in value['arms']:
                    visit(condition, depth)
                value.d['arms'] = [(condition, sequence(arm, depth)) for condition, arm in value['arms']]
                value.d['other'] = sequence(value['other'], depth)
                return
            if value.tag in ('while', 'repeat', 'fornum', 'forin', 'do'):
                value.d['body'] = sequence(value['body'], depth + (value.tag != 'do'))
                for key, item in value.d.items():
                    if key != 'body':
                        visit(item, depth)
                return
            for item in value.d.values():
                visit(item, depth)
        elif isinstance(value, (tuple, list)):
            for item in value:
                visit(item, depth)
    return sequence(body, 0)

def compactchains(blocks, entry):
    from collections import deque
    blocks = {pc: list(body) for pc, body in blocks.items()}
    predecessors = {pc: set() for pc in blocks}
    for pc, body in blocks.items():
        for target in jumptargets(body):
            predecessors[target].add(pc)
    todo = deque(blocks)
    while todo:
        pc = todo.popleft()
        if pc not in blocks:
            continue
        body = blocks[pc]
        if not body or body[-1].tag != 'jump' or jumptargets(body[:-1]):
            continue
        target = body[-1]['pc']
        if target == entry or target == pc or predecessors[target] != {pc}:
            continue
        tail = blocks.pop(target)
        blocks[pc] = body[:-1] + tail
        for successor in jumptargets(tail):
            predecessors[successor].discard(target)
            predecessors[successor].add(pc)
        del predecessors[target]
        todo.append(pc)
    return blocks

def structurecfg(blocks, entry=1, *, allowloopexitflags=False, diagnostics=None):
    if entry not in blocks:
        raise programerror('structured graph lacks entry')
    succ = {pc: jumptargets(body) for pc, body in blocks.items()}
    if any((t not in blocks for ss in succ.values() for t in ss)):
        raise programerror('structured edge reaches missing block')
    reachable = set()
    todo = [entry]
    while todo:
        pc = todo.pop()
        if pc not in reachable:
            reachable.add(pc)
            todo.extend(succ[pc])
    if reachable != set(blocks):
        raise programerror('structured graph contains unexplained unreachable nodes')
    blocks = compactchains(blocks, entry)
    succ = {pc: jumptargets(body) for pc, body in blocks.items()}
    reachable = set(blocks)
    pred = {p: set() for p in blocks}
    for p, ss in succ.items():
        for q in ss:
            pred[q].add(p)
    nodelist = list(blocks)
    bits = {p: 1 << i for i, p in enumerate(nodelist)}
    allbits = (1 << len(nodelist)) - 1
    dom = {p: bits[p] if p == entry else allbits for p in blocks}
    changed = True
    while changed:
        changed = False
        for p in blocks:
            if p == entry:
                continue
            common = allbits
            for q in pred[p]:
                common &= dom[q]
            ds = bits[p] | common
            if ds != dom[p]:
                dom[p] = ds
                changed = True
    loops = {}
    for p, ss in succ.items():
        for h in ss:
            if not bits[h] & dom[p]:
                continue
            members = {h, p}
            todo = [] if h == p else [p]
            while todo:
                q = todo.pop()
                for prev in pred[q]:
                    if prev not in members:
                        members.add(prev)
                        todo.append(prev)
            loops.setdefault(h, set()).update(members)
    for h, a in loops.items():
        for k, b in loops.items():
            if h != k and a & b and (not (a < b or b < a)):
                raise programerror('overlapping natural loops require additional structuring')
    exits = {}
    for h, members in loops.items():
        outside = {q for p in members for q in succ[p] if q not in members}
        exits[h] = outside
    end = object()
    allnodes = set(blocks) | {end}
    psucc = {p: ss or {end} for p, ss in succ.items()}
    psucc[end] = set()
    reachesexit = {end}
    changed = True
    while changed:
        changed = False
        for p, ss in psucc.items():
            if p not in reachesexit and ss & reachesexit:
                reachesexit.add(p)
                changed = True
    bits[end] = 1 << len(nodelist)
    exitbits = sum((bits[p] for p in reachesexit))
    post = {p: bits[p] if p == end or p not in reachesexit else exitbits for p in allnodes}
    changed = True
    while changed:
        changed = False
        for p in blocks:
            if p not in reachesexit:
                continue
            common = exitbits | allbits
            for q in psucc[p]:
                common &= post[q]
            value = bits[p] | common
            if value != post[p]:
                post[p] = value
                changed = True

    def keys(mask):
        while mask:
            bit = mask & -mask
            yield nodelist[bit.bit_length() - 1]
            mask -= bit
    joins = {}
    for p in blocks:
        if len(succ[p]) < 2:
            continue
        candidates = post[p] & ~(bits[p] | bits[end])
        farther = 0
        for r in keys(candidates):
            farther |= post[r] & candidates & ~bits[r]
        nearest = candidates & ~farther
        if nearest and (not nearest & nearest - 1):
            joins[p] = nodelist[nearest.bit_length() - 1]
    flags = {}
    if allowloopexitflags:
        names = {e['name'] for body in blocks.values() for e in walk(body) if e.tag == 'var'}
        prefix = 'loop_exit_'
        while any((name.startswith(prefix) for name in names)):
            prefix = '_' + prefix
        for index, h in enumerate(sorted(loops, key=repr), 1):
            if len(exits[h]) > 1:
                flags[h] = {target: var(prefix + str(index) + '_' + str(i)) for i, target in enumerate(sorted(exits[h], key=repr), 1)}
    loopjoins = {}
    for h in flags:
        common = allbits | bits[end]
        for target in exits[h]:
            common &= post[target]
        common &= ~(bits[end] | sum((bits[q] for q in loops[h])))
        farther = 0
        for q in keys(common):
            farther |= post[q] & common & ~bits[q]
        nearest = common & ~farther
        if nearest and (not nearest & nearest - 1):
            loopjoins[h] = nodelist[nearest.bit_length() - 1]
    budget = [0]
    expanded = set()
    if diagnostics is not None:
        from collections import Counter as counter2
        diagnostics.update(compact_nodes=len(blocks), loop_count=len(loops), join_count=len(joins), visits=counter2(), loops=loops, exits=exits, joins=joins, loopjoins=loopjoins)

    def region(pc, stop=None, active=(), path=frozenset()):
        budget[0] += 1
        if diagnostics is not None:
            diagnostics['visits'][pc, stop, active] += 1
        if budget[0] > 100000:
            raise programerror('structured graph expansion budget exceeded')
        if active:
            h = active[-1]
            if pc == h and h in path:
                return [n('continue')]
            if pc not in loops[h]:
                if pc not in exits[h]:
                    raise programerror('loop jump does not use an authenticated exit')
                if len(exits[h]) == 1:
                    return [n('break')]
                if h in flags:
                    return [n('assign', targets=[flags[h][pc]], values=[lit(True)]), n('break')]
                if len(active) != 1:
                    raise programerror('nested multi-exit source loop requires further structuring')
                return region(pc, stop, (), path)
        if pc == stop:
            return []
        if pc in path:
            raise programerror('irreducible source cycle')
        if pc in loops and (not active or pc != active[-1]):
            members = loops[pc]
            if active and (not members <= loops[active[-1]]):
                raise programerror('non-nested loop encountered')
            body = region(pc, None, active + (pc,), path)
            result = [n('while', cond=lit(True), body=body)]
            if pc in flags:
                selected = list(flags[pc].values())
                result = [n('local', names=selected, values=[lit(False) for value2 in selected])] + result
                join = loopjoins.get(pc)
                if join is not None and stop is not None and post[stop] & bits[join]:
                    join = stop
                result.append(n('if', arms=[(flag, region(target, join if join is not None else stop, active, path)) for target, flag in flags[pc].items()], other=[]))
                if join is not None:
                    result += region(join, stop, active, path)
            elif len(exits[pc]) == 1:
                result += region(next(iter(exits[pc])), stop, active, path)
            elif len(exits[pc]) > 1 and active:
                raise programerror('nested multi-exit source loop requires further structuring')
            return result
        expanded.add(pc)
        join = next(iter(succ[pc])) if len(succ[pc]) == 1 else joins.get(pc)
        if join is not None and stop is not None and post[stop] & bits[join]:
            join = stop
        if join == pc or (join is not None and active and (join not in loops[active[-1]])):
            join = None

        def replace(body):
            out = []
            for s in body:
                if s.tag == 'jump':
                    out += region(s['pc'], join if join is not None else stop, active, path | {pc})
                elif s.tag == 'if':
                    out.append(n('if', arms=[(c, replace(b)) for c, b in s['arms']], other=replace(s['other'])))
                elif s.tag == 'do':
                    out.append(n('do', body=replace(s['body'])))
                else:
                    out.append(s)
            return out
        result = replace(blocks[pc])
        if join is not None:
            result += region(join, stop, active, path | {pc})
        return result
    result = region(entry)
    if expanded != reachable:
        raise programerror('structured output did not cover all reachable source nodes')
    return finalizestructured(result)
