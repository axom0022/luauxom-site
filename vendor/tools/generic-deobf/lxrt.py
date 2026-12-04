#!/usr/bin/env python3
"""LuauXom generic dynamic runtime (in-house).

Runs a payload inside an isolated Luau sandbox with a Roblox-like surface and
captures every string that gets compiled by loadstring/load/dofile.  Whatever
the obfuscator's construction -- string tables, custom ciphers, nested VMs --
the point where it hands the real program to the runtime is observable, so the
generic deobfuscator can recover the payload without knowing the obfuscator.

Nothing here delegates to an external deobfuscator: `luau` is only used as a
language runtime (like a browser for JS), which is exactly what the target
script would run under anyway.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
try:
    import resource
except ImportError:  # Windows or restricted runtimes
    resource = None

HERE = os.path.dirname(os.path.abspath(__file__))
LXRT_DIR = os.path.join(HERE, 'lxrt')
LUAU_CANDIDATES = [
    os.path.join(HERE, '..', 'tools', 'luau'),
    '/home/user/tools/tools/luau',
    shutil.which('luau') or '',
]
REP_START = '<<<LXREP>>>'
REP_END = '<<<ENDLX>>>'


def find_luau():
    for c in LUAU_CANDIDATES:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return os.path.abspath(c)
    return None


def _sandbox_limits():
    """Best-effort child-process limits; never constrain the Python driver."""
    if resource is not None:
        try:
            # Cap virtual memory to make pathological expansion fail inside the
            # worker rather than exhausting the host. 768 MiB leaves ample room
            # for the compiler, runtime, and ordinary serialized payloads.
            cap = 768 * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except (OSError, ValueError):
            pass


def _lua_long_bracket(src):
    """Return a [==[ ... ]==] literal safe for arbitrary content."""
    level = 0
    while True:
        eq = '=' * level
        close = ']' + eq + ']'
        if close not in src:
            return '[' + eq + '[', close
        level += 1


def run_dynamic(src, timeout=90, extra_args=None, trace_unknown=False):
    """Execute `src` in the sandbox. Returns report dict."""
    luau = find_luau()
    rep = {'engine': 'luauxom-luau-rt', 'available': bool(luau), 'ran': False,
           'ok': None, 'err': None, 'loads': [], 'prints': [], 'errors': []}
    if not luau:
        rep['err'] = 'no luau runtime'
        return rep
    work = tempfile.mkdtemp(prefix='lxrt-')
    try:
        for f in ('harness.lua', 'main.lua'):
            shutil.copy(os.path.join(LXRT_DIR, f), os.path.join(work, f))
        if trace_unknown:
            main_path = os.path.join(work, 'main.lua')
            with open(main_path, encoding='utf-8') as fh:
                main_text = fh.read()
            trace_value = "'names'" if trace_unknown == 'names' else 'true'
            main_text = main_text.replace('local trace_unknown = false', 'local trace_unknown = ' + trace_value)
            with open(main_path, 'w', encoding='utf-8') as fh:
                fh.write(main_text)
        open_b, close_b = _lua_long_bracket(src)
        payload = 'return %s\n%s\n%s\n' % (open_b, src, close_b)
        with open(os.path.join(work, 'payload_src.lua'), 'w', encoding='utf-8') as fh:
            fh.write(payload)
        try:
            proc = subprocess.run([luau, 'main.lua'], cwd=work, capture_output=True,
                                  timeout=timeout, text=True, errors='replace',
                                  preexec_fn=_sandbox_limits if resource is not None else None)
        except subprocess.TimeoutExpired:
            rep['err'] = 'timeout after %ss' % timeout
            rep['failure_class'] = 'timeout'
            return rep
        out = (proc.stdout or '') + (proc.stderr or '')
        load_arguments = []
        for chunk in out.split('<<<LXLOADHEX>>>')[1:]:
            encoded = ''.join(chunk.split('<<<ENDLXLOADHEX>>>', 1)[0].split())
            if not encoded or len(encoded) % 2:
                continue
            try:
                raw = bytes.fromhex(encoded)
                load_arguments.append({'bytes': len(raw),
                                       'text': raw.decode('utf-8', 'surrogateescape')})
            except ValueError:
                pass
        if REP_START not in out:
            rep['err'] = 'harness produced no report: ' + out.strip()[:400]
            rep['failure_class'] = 'harness_error'
            return rep
        if '<<<LXTRACE>>>' in out and '<<<ENDLXTRACE>>>' in out:
            rep['traceback'] = out.split('<<<LXTRACE>>>', 1)[1].split('<<<ENDLXTRACE>>>', 1)[0].strip()[:4000]
        body = out.split(REP_START, 1)[1].split(REP_END, 1)[0].strip()
        rep['ran'] = True
        rep['load_arguments'] = load_arguments
        lines = body.split('\n')
        for ln in lines:
            if ln.startswith('ok='):
                rep['ok'] = ln[3:] == 'true'
            elif ln.startswith('err='):
                rep['err'] = ln[4:]
            elif ln.startswith('L\t'):
                _, idx, n, kind, tag = ln.split('\t', 4)
                rep['loads'].append({'n': int(n), 'kind': kind, 'tag': tag})
            elif ln.startswith('P\t'):
                rep['prints'].append(ln[2:])
            elif ln.startswith('DISPATCH\t'):
                parts = ln.split('\t')
                rep.setdefault('dispatch', []).append(
                    {'id': int(parts[1]), 'n': int(parts[2]),
                     'opcodes': parts[3].split(',') if len(parts) > 3 else []})
            elif ln.startswith('DISPATCHCALLS\t'):
                parts = ln.split('\t')
                rep['dispatch_calls'] = int(parts[1])
                rep['trace'] = []
            elif ln.startswith('T\t'):
                rep.setdefault('trace', []).append(ln[2:])
            elif ln.startswith('UNKNOWN\t'):
                try:
                    rep['unknown_calls'] = int(ln.split('\t')[1])
                except (IndexError, ValueError):
                    pass
            elif ln.startswith('U\t'):
                rep.setdefault('unknown_log', []).append(ln[2:])
            elif ln.startswith('M\t'):
                rep.setdefault('missing_globals', []).append(ln[2:])
            elif ln.startswith('A\t'):
                rep.setdefault('missing_attributes', []).append(ln[2:])
            elif ln.startswith('E\t'): 
                rep['errors'].append(ln[2:])
            elif ln.startswith('harness_error'):
                rep['err'] = ln.split('\t', 1)[-1]
        err_text = str(rep.get('err') or '').lower()
        if 'timeout' in err_text:
            rep['failure_class'] = 'timeout'
        elif ('resulting string too large' in err_text or 'output cap exceeded' in err_text
              or 'element cap exceeded' in err_text or 'field cap exceeded' in err_text
              or 'width cap exceeded' in err_text or 'precision cap exceeded' in err_text):
            rep['failure_class'] = 'resource_limit'
        elif 'tamper detected' in err_text or 'native function replaced' in err_text:
            rep['failure_class'] = 'anti_tamper'
        elif 'data string too short' in err_text:
            rep['failure_class'] = 'missing_payload_data'
        elif 'nil value' in err_text or 'index nil' in err_text or 'compare number < nil' in err_text:
            rep['failure_class'] = 'missing_api_or_data'
        elif rep.get('ran') and rep.get('ok'):
            rep['failure_class'] = None
        else:
            rep['failure_class'] = 'runtime_error' if rep.get('ran') else 'harness_error'
        return rep
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_dynamic_sources(src, timeout=90, max_rounds=4):
    """Run `src`; whenever it compiles a source-looking string, capture it and
    recurse into it.  Returns (payloads, report).

    payloads is a list of the captured source strings, largest first, each with
    the load metadata.  This is the generic payload-recovery path: no knowledge
    of any particular obfuscator is used.
    """
    luau = find_luau()
    report = {'engine': 'luauxom-luau-rt', 'available': bool(luau), 'rounds': [],
              'payloads': []}
    if not luau:
        report['error'] = 'no luau runtime'
        return [], report
    if len(src) > 900_000:
        report['error'] = 'payload too large for in-process run (%d bytes)' % len(src)
        src = None
    seen = set()
    container = src
    for rnd in range(max_rounds):
        if container is None:
            break
        rep = run_dynamic(container, timeout=timeout)
        entry = {'round': rnd, 'ok': rep.get('ok'), 'err': rep.get('err'),
                 'n_loads': len(rep.get('loads', [])),
                 'prints': rep.get('prints', [])[:20],
                 'errors': rep.get('errors', [])[:10]}
        report['rounds'].append(entry)
        nodes = [l for l in rep.get('loads', []) if l.get('kind') == 'src']
        if not nodes:
            break
        # The harness only records metadata, so re-run once per candidate is
        # wasteful; instead the harness returns text of each load via a second
        # channel.  Simpler: the biggest source-shaped load is the payload.
        nxt = _capture_biggest(container, timeout=timeout)
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        report['payloads'].append({'round': rnd, 'size': len(nxt)})
        container = nxt
    if report['payloads']:
        report['payload_text'] = container
    return ([container] if report['payloads'] else []), report


def _capture_biggest(src, timeout=90):
    """Return the largest source-shaped string the payload compiles."""
    rep = run_dynamic(src, timeout=timeout)
    if not rep.get('ran'):
        return None
    texts = capture_payloads(src, timeout=timeout)
    if not texts:
        return None
    texts.sort(key=len, reverse=True)
    return texts[0]


def _load_texts(src, timeout=90):
    """Compatibility alias for the current hex-framed payload capture."""
    return capture_payloads(src, timeout=timeout)


SRC_START = '<<<LXSRC>>>'
SRC_END = '<<<ENDLXSRC>>>'


def capture_payloads(src, timeout=90):
    """Return the source texts the payload handed to loadstring/load."""
    luau = find_luau()
    if not luau:
        return []
    work = tempfile.mkdtemp(prefix='lxrt-')
    try:
        for f in ('harness.lua', 'main.lua'):
            shutil.copy(os.path.join(LXRT_DIR, f), os.path.join(work, f))
        open_b, close_b = _lua_long_bracket(src)
        with open(os.path.join(work, 'payload_src.lua'), 'w', encoding='utf-8') as fh:
            fh.write('return %s\n%s\n%s\n' % (open_b, src, close_b))
        try:
            proc = subprocess.run([luau, 'main.lua'], cwd=work, capture_output=True,
                                  timeout=timeout, text=True, errors='replace',
                                  preexec_fn=_sandbox_limits if resource is not None else None)
        except subprocess.TimeoutExpired:
            return []
        out = proc.stdout or ''
        res = []
        for chunk in out.split('<<<LXSRCHEX>>>')[1:]:
            hexes = chunk.split('<<<ENDLXSRCHEX>>>', 1)[0].strip()
            hexes = ''.join(hexes.split())
            if not hexes:
                continue
            try:
                res.append(bytes.fromhex(hexes).decode('utf-8', 'surrogateescape'))
            except ValueError:
                continue
        return res
    finally:
        shutil.rmtree(work, ignore_errors=True)


def capture_payload_tree(src, timeout=30, max_rounds=4, max_nodes=16,
                         max_total_bytes=4_000_000):
    """Recursively execute captured source chunks and collect nested loaders.

    Depth is bounded and exact duplicates are suppressed. The result preserves
    depth so callers can prefer a leaf payload over an outer decoder wrapper.
    """
    queue = [(src, 0)]
    seen = {src}
    found = []
    total = 0
    while queue and len(found) < max_nodes:
        current, depth = queue.pop(0)
        if depth >= max_rounds or len(current.encode('utf-8', errors='replace')) > max_total_bytes:
            continue
        rep = run_dynamic(current, timeout=timeout)
        if not rep.get('ran'):
            continue
        if not any(load.get('kind') == 'src' for load in rep.get('loads', [])):
            continue
        for text in capture_payloads(current, timeout=timeout):
            text = text.strip()
            if not text or text in seen:
                continue
            size = len(text.encode('utf-8', errors='replace'))
            if total + size > max_total_bytes:
                continue
            seen.add(text)
            total += size
            found.append({'text': text, 'depth': depth + 1, 'bytes': size})
            queue.append((text, depth + 1))
            if len(found) >= max_nodes:
                break
    return found


_LUA_ESC = {'a': '\a', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t',
            'v': '\v', '\\': '\\', '"': '"', "'": "'", '\n': '\n'}


def _unescape_lua_literal(body):
    out = []
    i, n = 0, len(body)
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
        else:
            out.append(_LUA_ESC.get(e, e)); i += 1
    return ''.join(out)
