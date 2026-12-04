import hashlib
import json
from luaast import node2, walk
from staticpasses import unparen
from programdecode import programerror
ultracontracts = {'57cfaab91b26cda94bfa2c95faa75c63051821a85e98e57a0d4ac216c7736563': 'direct-frame', '24668c3c8fd70c612c64b181afa3932b8975a5bf5d5a00d7ad7e520425909550': 'boxed-frame'}

def loaderdigest(tree):
    ignored = set()
    bindings = {}
    for call in walk(tree):
        if call.tag != 'call' or len(call['args']) < 5:
            continue
        a, b = map(unparen, call['args'][3:5])
        if a.tag == b.tag == 'lit' and isinstance(a['value'], bytes) and isinstance(b['value'], bytes) and (len(a['value']) > 100) and (10 < len(b['value']) < 256):
            ignored.update((id(a), id(b)))

    def canonical(x):
        if isinstance(x, node2):
            if id(x) in ignored:
                return ['lit', 'program-container']
            if x.tag == 'paren':
                return canonical(x['expr'])
            if x.tag == 'var':
                b = x.get('binding')
                if not b:
                    raise programerror('unbound loader contract')
                if b.startswith('g:'):
                    return ['global', b]
                if b not in bindings:
                    bindings[b] = len(bindings)
                return ['local', bindings[b]]
            return [x.tag, [(k, canonical(v)) for k, v in sorted(x.d.items())]]
        if isinstance(x, bytes):
            return ['bytes', x.hex()]
        if isinstance(x, (list, tuple)):
            return [canonical(v) for v in x]
        return x
    data = json.dumps(canonical(tree), separators=(',', ':'), ensure_ascii=True).encode()
    return hashlib.sha256(data).hexdigest()

def requireultracontract(tree, expected):
    if ultracontracts.get(loaderdigest(tree)) != expected:
        raise programerror('ultra loader implementation differs from the audited ' + expected + ' ABI')
