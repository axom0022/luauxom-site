import copy
from luaast import node2, binder2, n, walk
from programdecode import programerror

def references(value):
    if isinstance(value, node2):
        if value.tag == 'var':
            yield value
            return
        skip = {'local': {'names'}, 'localfunc': {'name'}, 'function': {'params'}, 'fornum': {'name'}, 'forin': {'names'}}.get(value.tag, set())
        for key, item in value.d.items():
            if key not in skip:
                yield from references(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from references(item)

def declarationnodes(body):
    for node in walk(body):
        if node.tag == 'local':
            yield from node['names']
        elif node.tag == 'localfunc':
            yield node['name']
        elif node.tag == 'function':
            yield from node['params']
        elif node.tag == 'fornum':
            yield node['name']
        elif node.tag == 'forin':
            yield from node['names']

def referencetargets(body):
    declarations = {v.get('binding'): id(v) for v in declarationnodes(body)}
    result = {}
    for value in references(body):
        binding = value.get('binding')
        target = binding if binding and binding.startswith('g:') else declarations.get(binding)
        if target is None:
            raise programerror('unbound variable during source lifetime proof')
        if id(value) in result and result[id(value)] != target:
            raise programerror('shared AST variable has conflicting lexical targets')
        result[id(value)] = target
    return result

def scopesourcelocals(body):
    body = copy.deepcopy(body)
    binder2().block(body)
    before = referencetargets(body)
    stats = {'moved_uninitialized': 0, 'scopes_added': 0, 'bindings_preserved': False}

    def children(value):
        if isinstance(value, node2):
            if value.tag == 'function':
                value.d['body'] = sequence(value['body'])
                return
            if value.tag == 'if':
                for condition, value2 in value['arms']:
                    children(condition)
                value.d['arms'] = [(condition, sequence(arm)) for condition, arm in value['arms']]
                value.d['other'] = sequence(value['other'])
                return
            if value.tag in ('while', 'fornum', 'forin', 'repeat', 'do'):
                escaping = {v.get('binding') for v in references(value['cond'])} if value.tag == 'repeat' else set()
                value.d['body'] = sequence(value['body'], escaping)
                for key, item in value.d.items():
                    if key != 'body':
                        children(item)
                return
            for item in value.d.values():
                children(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                children(item)

    def names(statement):
        return statement['names'] if statement.tag == 'local' else [statement['name']] if statement.tag == 'localfunc' else []

    def sequence(statements, escaping=frozenset()):
        for statement in statements:
            children(statement)
        first = {}
        for i, statement in enumerate(statements):
            for value in references(statement):
                first.setdefault(value.get('binding'), i)
        insert = {}
        rewritten = []
        for i, statement in enumerate(statements):
            if statement.tag == 'local' and (not statement['values']):
                remaining = []
                for name in statement['names']:
                    binding = name.get('binding')
                    if binding in escaping:
                        remaining.append(name)
                        continue
                    if binding in first:
                        insert.setdefault(first[binding], []).append(n('local', names=[name], values=[]))
                        stats['moved_uninitialized'] += 1
                rewritten.append(n('local', names=remaining, values=[]) if remaining else None)
            else:
                rewritten.append(statement)
        body = []
        for i, statement in enumerate(rewritten):
            body.extend(insert.get(i, []))
            if statement is not None:
                body.append(statement)
        last = {}
        for i, statement in enumerate(body):
            for value in references(statement):
                last[value.get('binding')] = i
        ends = {i: max([i] + [last.get(v.get('binding'), i) for v in names(statement)]) for i, statement in enumerate(body) if names(statement)}
        protected = {i for i, statement in enumerate(body) if any((v.get('binding') in escaping for v in names(statement)))}

        def interval(start, limit):
            end = ends[start]
            cursor = start
            while cursor <= end:
                if cursor in protected:
                    return None
                end = max(end, ends.get(cursor, cursor))
                cursor += 1
            if end > limit:
                raise programerror('local lifetime crossed an enclosing source boundary')
            return end

        def part(start, limit):
            output = []
            i = start
            while i <= limit:
                if i in ends and i not in protected:
                    end = interval(i, limit)
                    if end is not None:
                        output.append(n('do', body=[body[i]] + part(i + 1, end)))
                        stats['scopes_added'] += 1
                        i = end + 1
                        continue
                output.append(body[i])
                i += 1
            return output
        return part(0, len(body) - 1)
    result = sequence(body)
    binder2().block(result)
    after = referencetargets(result)
    if before != after:
        raise programerror('source lifetime scoping changed lexical variable binding')
    stats['bindings_preserved'] = True
    return (result, stats)
