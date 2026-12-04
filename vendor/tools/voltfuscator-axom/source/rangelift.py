from luaast import walk
from staticpasses import unparen, namespace2
from capturelift import alphashape, expectedshape, nativealias
from largelift import rangereader, logicalrangereader, registers
from sourcerecovery import logicalslots, marker
from programdecode import programerror
rangesource = 'return function(frame,slots,first,last)\n local values={}\n for index=first,last,1 do values[index-first+1]=frame[slots[index]] end\n return unpack(values,1,last-first+1)\nend'
recursiverangesource = 'return function(values,first,last)\n local count=last-first+1\n if count<=0 then return\n elseif count==1 then return values[first]\n elseif count==2 then return values[first],values[first+1]\n elseif count==3 then return values[first],values[first+1],values[first+2]\n elseif count==4 then return values[first],values[first+1],values[first+2],values[first+3]\n else return values[first],values[first+1],values[first+2],values[first+3],recur(values,first+4,last)\n end\nend'
frameviewsource = 'return function()\n if not cache then\n  cache=setmetatable({}, {__index=function(_,key) return frame[slots[key]] end,\n   __newindex=function(_,key,value) frame[slots[key]]=value end})\n end\n return cache\nend'

def discoverfixedranges(model):
    aliases = set()

    def nativeindex(value, namespace, key):
        value = unparen(value)
        if value.tag != 'index':
            return False
        try:
            return model.evaluate(value['base'], {}) == namespace2(namespace) and model.evaluate(value['key'], {}) == key
        except programerror:
            return False
    for binding, values in model.defs.items():
        if not values or not nativeindex(values[0], 'table', b'unpack'):
            continue
        if len(values) > 2:
            continue
        if len(values) == 2:
            fallback = unparen(values[1])
            if fallback.tag != 'binary' or fallback['op'] != 'or' or unparen(fallback['left']).get('binding') != binding or (not nativeindex(fallback['right'], 'env', b'unpack')):
                continue
        aliases.add(binding)
    signature = expectedshape(rangesource, ('unpack',))
    result = {}
    recursive = expectedshape(recursiverangesource, ('recur',))
    for binding, values in model.defs.items():
        if len(values) != 1:
            continue
        f = unparen(values[0])
        if f.tag != 'function' or f['variadic']:
            continue
        try:
            if len(f['params']) == 4 and len(f['body']) == 3 and (alphashape(f, {b: 'unpack' for b in aliases}) == signature):
                result[binding] = rangereader()
            elif len(f['params']) == 3 and len(f['body']) == 2 and (alphashape(f, {binding: 'recur'}) == recursive):
                result[binding] = logicalrangereader()
        except programerror:
            continue
    return result

def discoverframeviews(decoder, roles, model):
    frames = [b for b, v in roles.items() if isinstance(v, registers)]
    slots = [b for b, v in roles.items() if isinstance(v, logicalslots)]
    if len(frames) != 1 or len(slots) != 1:
        return {}
    aliases = {b: 'setmetatable' for b in model.defs if nativealias(model, b, 'setmetatable')}
    signature = expectedshape(frameviewsource, ('cache', 'frame', 'slots', 'setmetatable'))
    result = {}
    for stmt in decoder.function['body']:
        if stmt.tag != 'localfunc':
            continue
        f = stmt['func']
        body = f['body']
        if f['params'] or f['variadic'] or len(body) != 2 or (body[1].tag != 'return') or (len(body[1]['values']) != 1):
            continue
        cache = unparen(body[1]['values'][0])
        if cache.tag != 'var':
            continue
        binding = cache.get('binding')
        if not binding or binding.startswith('g:') or len(model.defs.get(binding, [])) != 1:
            continue
        declarations = [s for s in decoder.function['body'] if s.tag == 'local' and (not s['values']) and any((p.get('binding') == binding for p in s['names']))]
        if len(declarations) != 1:
            continue
        try:
            if alphashape(f, {**aliases, frames[0]: 'frame', slots[0]: 'slots', cache.get('binding'): 'cache'}) == signature:
                result[stmt['name'].get('binding')] = marker('logical_frame_view')
        except programerror:
            continue
    return result
