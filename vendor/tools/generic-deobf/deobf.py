#!/usr/bin/env python3
import argparse, base64, json, math, re, sys, os
from collections import Counter, defaultdict
try:
    from vm_lift import lift_vm_heuristic, detect_vm_patterns, extract_bytecode_blobs
except Exception:
    def lift_vm_heuristic(src): return '-- VM lift unavailable', {}
    def detect_vm_patterns(src): return {'is_vm_like':False,'score':0,'patterns':{}}
    def extract_bytecode_blobs(src): return []
try:
    from vm_registry import family_report
except Exception:
    def family_report(src): return [], '' 

# LuauXom Site Generic Deobfuscator - real multi-pass engine
# No fake/static fallback behavior; this engine performs actual transforms.

MAX_OUT = 2_000_000

def read_file(p):
    with open(p,'rb') as f: b=f.read()
    try: return b.decode('utf-8')
    except: return b.decode('latin1')

def write_file(p,s):
    with open(p,'w',encoding='utf-8',errors='replace') as f: f.write(s)

def decode_lua_escapes(s):
    out=[]; i=0; n=len(s)
    while i<n:
        c=s[i]
        if c!='\\':
            out.append(c); i+=1; continue
        i+=1
        if i>=n: out.append('\\'); break
        e=s[i]; i+=1
        if e=='a': out.append('\a')
        elif e=='b': out.append('\b')
        elif e=='f': out.append('\f')
        elif e=='n': out.append('\n')
        elif e=='r': out.append('\r')
        elif e=='t': out.append('\t')
        elif e=='v': out.append('\v')
        elif e=='\\': out.append('\\')
        elif e=='"': out.append('"')
        elif e=="'": out.append("'")
        elif e=='z':
            while i<n and s[i].isspace(): i+=1
        elif e=='x' and i+1<n:
            h=s[i:i+2]
            if re.fullmatch(r'[0-9a-fA-F]{2}',h): out.append(chr(int(h,16))); i+=2
            else: out.append('\\x')
        elif e=='u' and i<n and s[i]=='{':
            j=i+1
            while j<n and s[j]!='}': j+=1
            hx=s[i+1:j]
            if j<n and re.fullmatch(r'[0-9a-fA-F]+',hx or ''):
                try: out.append(chr(int(hx,16)))
                except: out.append('\\u{'+hx+'}')
                i=j+1
            else: out.append('\\u')
        elif e.isdigit():
            num=e
            while i<n and s[i].isdigit() and len(num)<3: num+=s[i]; i+=1
            out.append(chr(int(num)%256))
        else:
            out.append(e)
    return ''.join(out)

def encode_lua_string(s):
    # Always emit a quoted literal: long-bracket literals cannot safely encode
    # control bytes and alter a leading newline's value.
    q='"' if s.count('"') <= s.count("'") else "'"
    out=[q]
    short={'\\':'\\\\','\n':'\\n','\r':'\\r','\t':'\\t','\a':'\\a','\b':'\\b','\f':'\\f','\v':'\\v'}
    for ch in s:
        if ch in short:
            out.append(short[ch])
        elif ch==q:
            out.append('\\'+ch)
        elif ord(ch)<32 or ord(ch)==127:
            out.append(f'\\{ord(ch):03d}')
        else:
            out.append(ch)
    out.append(q)
    return ''.join(out)

def is_printable(s, ratio=0.85):
    if not s: return True
    ok=sum(1 for c in s if 32<=ord(c)<127 or c in '\n\r\t')
    return ok/len(s) >= ratio

# ---------- Signature / pattern matching ----------
SIGNATURES = {
    'MoonSec V3': [r'MoonSec V3', r'\[\[This file was protected with MoonSec V3\]\]'],
    'Luraph': [r'Luraph', r'LPH_ENCFUNC', r'LPH_ENCSTR', r'LPH_CRASH'],
    'Prometheus': [r'Prometheus', r'__PROMETHEUS'],
    'IronBrew': [r'IronBrew', r'IB2'],
    'FlowAuth': [r'flowauth\.net', r'FlowAuth'],
    'Luarmor': [r'luarmor', r'LRM_', r'_bsdata'],
    'PSU': [r'PSU', r'Obfuscated with PSU'],
    'Hercules': [r'Hercules', r'Obfuscated by Hercules'],
    'AztupBrew': [r'AztupBrew'],
    'wYnFuscate': [r'wYnFuscate', r'WYNFUSCATE'],
    'GoofyScator': [r'Goofy', r'goofyscator'],
    'Jayfuscator': [r'Jayfuscator', r'jayfuscator'],
}

def detect_signatures(src):
    hits=[]
    for name,pats in SIGNATURES.items():
        for p in pats:
            if re.search(p, src, re.I):
                hits.append(name); break
    return hits

# ---------- Decoding passes ----------
def decode_string_escapes_pass(src):
    """Decode escapes in short Lua strings without matching comments/long strings."""
    out=[]; i=0; n=len(src); changes=0
    while i<n:
        # Preserve comments verbatim. Long comments use Lua's [=[ ... ]=] form.
        if src.startswith('--', i):
            k=i+2
            while k<n and src[k]=='=': k+=1
            if k<n and src[k]=='[':
                close=']'+src[i+2:k]+']'
                end=src.find(close,k+1)
                end=n if end<0 else end+len(close)
            else:
                end=src.find('\n',i)
                end=n if end<0 else end
            out.append(src[i:end]); i=end; continue
        # Preserve long-bracket strings; their contents are not escape-decoded.
        if src[i]=='[':
            k=i+1
            while k<n and src[k]=='=': k+=1
            if k<n and src[k]=='[':
                close=']'+src[i+1:k]+']'
                end=src.find(close,k+1)
                end=n if end<0 else end+len(close)
                out.append(src[i:end]); i=end; continue
        if src[i] in ('"', "'"):
            q=src[i]; j=i+1
            while j<n:
                if src[j]=='\\': j+=2; continue
                if src[j]==q: j+=1; break
                j+=1
            token=src[i:j]
            if len(token)>=2 and '\\' in token[1:-1]:
                dec=decode_lua_escapes(token[1:-1])
                enc=encode_lua_string(dec)
                if enc!=token:
                    out.append(enc); changes+=1
                else: out.append(token)
            else: out.append(token)
            i=j; continue
        out.append(src[i]); i+=1
    return ''.join(out), changes

def decode_string_char_pass(src):
    changes=0
    def repl(m):
        nonlocal changes
        nums=re.findall(r'-?\d+', m.group(1))
        if not nums: return m.group(0)
        vals=[]
        for n in nums:
            v=int(n)
            if v<0: v%=256
            if v>255: return m.group(0)
            vals.append(v)
        if len(vals)>4096: return m.group(0)
        s=''.join(chr(v) for v in vals)
        if is_printable(s): changes+=1; return encode_lua_string(s)
        return m.group(0)
    src=re.sub(r'\bstring\.char\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)', repl, src)
    return src, changes

def decode_base64_pass(src):
    changes=0
    def maybe_decode(b64):
        try:
            pad=(-len(b64))%4
            raw=base64.b64decode(b64+('='*pad), validate=False)
            if len(raw)<4: return None
            txt=raw.decode('utf-8', errors='ignore')
            if is_printable(txt,0.8) and len(txt)>=4: return txt
        except: pass
        return None
    def repl(m):
        nonlocal changes
        body=m.group(2)
        dec=maybe_decode(body)
        if dec is not None:
            # avoid decoding tiny tokens
            if len(body)>=16:
                changes+=1
                return encode_lua_string(dec)
        return m.group(0)
    src=re.sub(r'''(?s)(["'])([A-Za-z0-9+/=\n\r]{16,})(?<!\\)\1''', repl, src)
    return src, changes

def decode_hex_blob_pass(src):
    changes=0
    def repl(m):
        nonlocal changes
        body=m.group(1)
        hx=re.sub(r'[^0-9a-fA-F]','', body)
        if len(hx)<16 or len(hx)%2!=0: return m.group(0)
        try:
            raw=bytes.fromhex(hx)
            txt=raw.decode('utf-8','ignore')
            if is_printable(txt,0.75): changes+=1; return encode_lua_string(txt)
        except: pass
        return m.group(0)
    src=re.sub(r'''(?s)["']([0-9a-fA-F\s]{16,})["']''', repl, src)
    return src, changes

def decode_xor_pass(src):
    # detect patterns like bit32.bxor(string.byte(s,i), K) or bxor(byte(...),K)
    changes=0
    # find simple single-byte key in string.char/bit32.bxor patterns
    m=re.search(r'bit32\.bxor\(\s*string\.byte\([^,]+,\s*\w+\s*\)\s*,\s*(\d{1,3})\s*\)', src)
    if m:
        key=int(m.group(1))%256
        def repl(sm):
            nonlocal changes
            body=decode_lua_escapes(sm.group(2))
            dec=''.join(chr((ord(c)^key)%256) for c in body)
            if is_printable(dec,0.8) and len(dec)>2:
                changes+=1; return encode_lua_string(dec)
            return sm.group(0)
        src=re.sub(r'''(?s)(["'])(.*?)(?<!\\)\1''', repl, src)
    return src, changes

# ---------- Constant / alias propagation ----------
def _replace_identifier_in_code(src, name, replacement):
    """Replace a single identifier only in Lua code, never in strings/comments."""
    out = []
    i, n = 0, len(src)
    while i < n:
        # Line and long comments.
        if src.startswith('--', i):
            j = i + 2
            k = j
            while k < n and src[k] == '=':
                k += 1
            if k < n and src[k] == '[':
                close = ']' + src[j:k] + ']'
                end = src.find(close, k + 1)
                end = n if end < 0 else end + len(close)
            else:
                end = src.find('\n', i)
                end = n if end < 0 else end
            out.append(src[i:end]); i = end
            continue
        # Quoted strings.
        if src[i] in ('"', "'"):
            q = src[i]; j = i + 1
            while j < n:
                if src[j] == '\\': j += 2; continue
                if src[j] == q: j += 1; break
                j += 1
            out.append(src[i:j]); i = j
            continue
        # Lua long-bracket strings.
        if src[i] == '[':
            k = i + 1
            while k < n and src[k] == '=': k += 1
            if k < n and src[k] == '[':
                close = ']' + src[i + 1:k] + ']'
                end = src.find(close, k + 1)
                end = n if end < 0 else end + len(close)
                out.append(src[i:end]); i = end
                continue
        # Identifier token.
        if src[i].isalpha() or src[i] == '_':
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == '_'): j += 1
            token = src[i:j]
            if token == name:
                prefix = src[max(0, i - 64):i]
                after = src[j:j + 8]
                is_decl = bool(re.search(rf'\blocal\s+{re.escape(name)}\s*$', prefix))
                is_field = i > 0 and src[i - 1] in '.:'
                is_function_name = bool(re.search(r'\bfunction\s*$', prefix))
                is_lhs = bool(re.match(r'\s*(?:,\s*[A-Za-z_][\w]*\s*)*=[^=]', after))
                if not (is_decl or is_field or is_function_name or is_lhs):
                    out.append(replacement)
                else:
                    out.append(token)
            else:
                out.append(token)
            i = j
            continue
        out.append(src[i]); i += 1
    return ''.join(out)


def _has_ambiguous_binding(src, name):
    """Avoid propagation when a name is rebound/shadowed in another Lua binding."""
    bindings=[]
    for m in re.finditer(r'\blocal\s+((?:[A-Za-z_][\w]*\s*,\s*)*[A-Za-z_][\w]*)\s*=', src):
        names=[x.strip() for x in m.group(1).split(',')]
        if name in names: bindings.append(names)
    # The simple local name=value binding is the only form the candidate finder
    # understands. Multi-result locals and repeated locals make textual
    # substitution unsafe, especially in minified VM code.
    if len(bindings)!=1 or bindings[0] != [name]:
        return True
    if re.search(r'\blocal\s+function\s+'+re.escape(name)+r'\b', src):
        return True
    if re.search(r'\bfunction\s*(?:[A-Za-z_][\w.:]*\s*)?\([^)]*\b'+re.escape(name)+r'\b', src):
        return True
    if re.search(r'\bfor\s+'+re.escape(name)+r'\s*(?:=|,|\bin\b)', src):
        return True
    return False


def constant_propagation(src):
    changes = 0
    consts = {}
    for m in re.finditer(r'\blocal\s+([A-Za-z_][\w]*)\s*=\s*(["\'])(.*?)(?<!\\)\2\s*(?:[;\n]|$)', src):
        name = m.group(1); val = decode_lua_escapes(m.group(3))
        if len(name) <= 32 and len(val) <= 200: consts[name] = encode_lua_string(val)
    for m in re.finditer(r'\blocal\s+([A-Za-z_][\w]*)\s*=\s*(-?\d+(?:\.\d+)?)\s*(?:[;\n]|$)', src):
        consts.setdefault(m.group(1), m.group(2))
    for name, val in consts.items():
        if _has_ambiguous_binding(src, name): continue
        assigns = list(re.finditer(rf'\b{re.escape(name)}\s*=[^=]', src))
        decls = list(re.finditer(rf'\blocal\s+{re.escape(name)}\s*=', src))
        if len(assigns) > len(decls): continue
        updated = _replace_identifier_in_code(src, name, val)
        if updated != src:
            # Count actual replaced tokens for reporting.
            before = len(re.findall(rf'\b{re.escape(name)}\b', src))
            after = len(re.findall(rf'\b{re.escape(name)}\b', updated))
            changes += max(0, before - after)
            src = updated
    return src, changes


def alias_propagation(src):
    changes = 0
    aliases = {}
    for m in re.finditer(r'\blocal\s+([A-Za-z_][\w]*)\s*=\s*([A-Za-z_][\w\.]*)\s*(?:[;\n]|$)', src):
        a, b = m.group(1), m.group(2)
        if a != b and len(a) < 40 and re.fullmatch(r'[A-Za-z_][\w\.]*', b): aliases[a] = b
    for a, b in aliases.items():
        if _has_ambiguous_binding(src, a): continue
        assigns = list(re.finditer(rf'\b{re.escape(a)}\s*=[^=]', src))
        decls = list(re.finditer(rf'\blocal\s+{re.escape(a)}\s*=', src))
        if len(assigns) > len(decls): continue
        updated = _replace_identifier_in_code(src, a, b)
        if updated != src:
            before = len(re.findall(rf'\b{re.escape(a)}\b', src))
            after = len(re.findall(rf'\b{re.escape(a)}\b', updated))
            changes += max(0, before - after)
            src = updated
    return src, changes

# ---------- Dead code / anti-tamper ----------
def fold_constant_conditionals(src):
    chg=0
    # Conservative: only fold when body has no else/elseif
    def rep_true(m):
        body=m.group(1)
        if re.search(r'\belse\b|\belseif\b', body): return m.group(0)
        nonlocal chg; chg+=1
        return body
    def rep_false(m):
        body=m.group(1)
        if re.search(r'\belse\b|\belseif\b', body): return m.group(0)
        nonlocal chg; chg+=1
        return ''
    src2=re.sub(r'\bif\s+true\s+then\b([\s\S]*?)\bend\b', rep_true, src)
    src2=re.sub(r'\bif\s+false\s+then\b([\s\S]*?)\bend\b', rep_false, src2)
    src2=re.sub(r'\bwhile\s+false\s+do\b([\s\S]*?)\bend\b', rep_false, src2)
    return src2, chg

def _map_lua_code(src, transform):
    """Apply a text transform to Lua code spans, preserving strings/comments."""
    out=[]; i=0; start=0; n=len(src)
    while i<n:
        end=None
        if src.startswith('--', i):
            k=i+2
            while k<n and src[k]=='=': k+=1
            if k<n and src[k]=='[':
                close=']'+src[i+2:k]+']'
                j=src.find(close,k+1)
                end=n if j<0 else j+len(close)
            else:
                j=src.find('\n',i)
                end=n if j<0 else j
        elif src[i] in ('"', "'"):
            q=src[i]; j=i+1
            while j<n:
                if src[j]=='\\': j+=2; continue
                if src[j]==q: j+=1; break
                j+=1
            end=j
        elif src[i]=='[':
            k=i+1
            while k<n and src[k]=='=': k+=1
            if k<n and src[k]=='[':
                close=']'+src[i+1:k]+']'
                j=src.find(close,k+1)
                end=n if j<0 else j+len(close)
        if end is None:
            i+=1; continue
        out.append(transform(src[start:i])); out.append(src[i:end])
        i=end; start=end
    out.append(transform(src[start:n]))
    return ''.join(out)


def fold_literal_arithmetic(src):
    chg=0
    def repl(m):
        nonlocal chg
        a,op,b=m.group(1),m.group(2),m.group(3)
        try:
            a=float(a); b=float(b)
            if op=='+': r=a+b
            elif op=='-': r=a-b
            elif op=='*': r=a*b
            elif op=='/' and b!=0: r=a/b
            elif op=='%': r=a%b
            else: return m.group(0)
            if abs(r-round(r))<1e-9: r=int(round(r))
            chg+=1
            return str(r)
        except: return m.group(0)
    pattern=r'(?<![\w.])(-?\d+(?:\.\d+)?)\s*([+\-*/%])\s*(-?\d+(?:\.\d+)?)(?![\w.])'
    # Operate only on code tokens; numeric text inside strings/comments is data.
    def fold_code(code):
        for _ in range(3):
            newer=re.sub(pattern,repl,code)
            if newer==code: break
            code=newer
        return code
    return _map_lua_code(src, fold_code), chg

def fold_string_concat_literals(src):
    chg=0
    def repl(m):
        nonlocal chg
        parts=re.findall(r'"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'', m.group(0))
        if not parts: return m.group(0)
        s=''.join(p[0] if p[0]!='' else p[1] for p in parts)
        chg+=1
        return json.dumps(s)
    for _ in range(2):
        src2=re.sub(r'(?:"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')(?:\s*\.\.\s*(?:"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'))+', repl, src)
        if src2==src: break
        src=src2
    return src, chg

def remove_empty_blocks(src):
    chg=0
    src2,n=re.subn(r'\bdo\s*end\b','',src); chg+=n
    return src2, chg

def remove_anti_debug_loops(src):
    chg=0
    patterns=[
        r'\bwhile\s+true\s+do\s*end\b',
        r'\bwhile\s+true\s+do\s*\n\s*end\b',
        r'\bpcall\s*\(\s*function\s*\(\s*\)\s*while\s+true\s+do\s*end\s*end\s*\)',
    ]
    for p in patterns:
        src,n=re.subn(p, '--[[removed anti-debug loop]]', src)
        chg+=n
    return src, chg

def inline_simple_string_locals(src):
    # local a="..."; ... a ... -> inline when used few times and simple
    chg=0
    # find local var = "string" or 'string' or number
    for m in list(re.finditer(r'^\s*local\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|\d+(?:\.\d+)?)\s*;?\s*$', src, re.M))[:200]:
        name=m.group(1); val=m.group(2)
        # count uses
        uses=len(re.findall(r'\b'+re.escape(name)+r'\b', src))
        if uses<2 or uses>8: continue
        # replace uses except definition
        before=src[:m.start()]
        after=src[m.end():]
        after2, n=re.subn(r'\b'+re.escape(name)+r'\b', val, after)
        if n==uses-1 and n>0:
            src=before+after2
            chg+=n
    return src, chg

def neutralize_anti_tamper(src):
    # Annotate common anti-tamper patterns; do not blindly remove behavior
    patterns=[r'debug\.sethook', r'debug\.getinfo', r'getfenv\s*\(\s*0\s*\)', r'pcall\s*\(\s*function\s*\(\).*?debug']
    found=[]
    for p in patterns:
        if re.search(p, src, re.S|re.I):
            found.append(p)
    if found:
        src = '-- LuauXom: anti-tamper patterns detected\n' + src
    return src, 0

def dead_code_removal(src):
    changes=0
    src2=re.sub(r'\bif\s+false\s+then\b.*?\bend\b', '', src, flags=re.S)
    if src2!=src: changes+=1; src=src2
    src2=re.sub(r'\bwhile\s+false\s+do\b.*?\bend\b', '', src, flags=re.S)
    if src2!=src: changes+=1; src=src2
    for _ in range(5):
        src2=re.sub(r'\bdo\s*end\b', '', src)
        if src2==src: break
        changes+=1; src=src2
    return src, changes

def strip_unnecessary_comments(src):
    out=[]; i=0; n=len(src)
    while i<n:
        if src.startswith('--[[', i):
            j = src.find(']]', i+4)
            i = (j+2) if j!=-1 else n
            continue
        if src.startswith('--', i):
            j = src.find('\n', i)
            i = j if j!=-1 else n
            continue
        if src[i] in '"\'':
            q=src[i]; j=i+1
            while j<n:
                if src[j]=='\\': j+=2; continue
                if src[j]==q: j+=1; break
                j+=1
            out.append(src[i:j]); i=j; continue
        if src[i]=='[':
            m=re.match(r'\[(=*)\[', src[i:])
            if m:
                close=']'+m.group(1)+']'
                j=src.find(close, i+len(m.group(0)))
                j = j+len(close) if j!=-1 else n
                out.append(src[i:j]); i=j; continue
        out.append(src[i]); i+=1
    res=''.join(out)
    res=re.sub(r'\n{3,}', '\n\n', res)
    return res.strip() + ('\n' if res.strip() else '')

def pro_dead_code_elimination(src):
    changes=0
    for _ in range(8):
        removed=False
        # remove unused simple single-line local assignments (no open braces/brackets spanning lines, no function)
        for m in list(re.finditer(r'^[ \t]*local\s+([A-Za-z_][\w]*)\s*=\s*([^\n]+)\n', src, re.M)):
            name=m.group(1); rhs=m.group(2).strip()
            if rhs.endswith('{') or rhs.endswith('(') or rhs.endswith('function') or rhs.endswith('\\'):
                continue
            if '{' in rhs and '}' not in rhs:
                continue
            refs = len(re.findall(r'\b' + re.escape(name) + r'\b', src))
            if refs > 1: continue
            if re.search(r'\b(function|loadstring|load|pcall|xpcall|require|print|warn|error|game|workspace|script|Instance)\b', rhs):
                continue
            src = src[:m.start()] + src[m.end():]
            changes+=1; removed=True; break
        if removed: continue
        # remove empty do-end
        src2=re.sub(r'^[ \t]*do\s*\n\s*end\s*\n?', '', src, flags=re.M)
        if src2!=src: src=src2; changes+=1; removed=True; continue
        # remove unused local with no value
        for m in list(re.finditer(r'^[ \t]*local\s+([A-Za-z_][\w]*(?:\s*,\s*[A-Za-z_][\w]*)*)\s*;?\s*\n', src, re.M)):
            names=[n.strip() for n in m.group(1).split(',')]
            if all(len(re.findall(r'\b'+re.escape(n)+r'\b', src))<=1 for n in names):
                src = src[:m.start()] + src[m.end():]
                changes+=1; removed=True; break
        if removed: continue
        # remove dead do-blocks with no external side effects/calls
        for bm in re.finditer(r'(?m)^[ \t]*do\b', src):
            depth=1; j=bm.end(); tok=re.compile(r'\b(function|if|for|while|repeat|do|end|until)\b|--\[\[.*?\]\]|--[^\n]*|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', re.S)
            endpos=None
            for tm in tok.finditer(src, bm.end()):
                t=tm.group(1)
                if not t: continue
                if t in ('function','if','repeat','do'): depth+=1
                elif t in ('end','until'):
                    depth-=1
                    if depth==0: endpos=tm.end(); break
            if not endpos: continue
            block=src[bm.start():endpos]
            if re.search(r'\b(print|warn|error|loadstring|load|pcall|xpcall|require|game|workspace|script|Instance|HttpService|request|http_request|firesignal|setclipboard)\b', block):
                continue
            inner=block[2:-3]
            defs=set(re.findall(r'\blocal\s+([A-Za-z_][\w]*)', inner))
            outside = src[:bm.start()] + src[endpos:]
            used=False
            for d in defs:
                for rm in re.finditer(r'\b'+re.escape(d)+r'\b', outside):
                    pre=outside[max(0,rm.start()-40):rm.start()]
                    # ignore local declaration
                    if re.search(r'\blocal\s+'+re.escape(d)+r'\s*$', pre): continue
                    used=True; break
                if used: break
            if used: continue
            # also check outer locals assigned inside but never read outside
            assigns=set(re.findall(r'\b([A-Za-z_][\w]*)\s*=[^=]', inner))
            outer_assigned = assigns - defs
            for d in outer_assigned:
                reads=0
                for rm in re.finditer(r'\b'+re.escape(d)+r'\b', outside):
                    pre=outside[max(0,rm.start()-40):rm.start()]
                    post=outside[rm.end():rm.end()+5]
                    if re.search(r'\blocal\s+'+re.escape(d)+r'\s*$', pre): continue
                    if re.match(r'\s*=[^=]', post): continue
                    reads+=1; break
                if reads>0:
                    used=True; break
            if used: continue
            src = src[:bm.start()] + src[endpos:]
            changes+=1; removed=True; break
        if removed: continue
        break
    src=re.sub(r'\n{3,}','\n\n',src)
    return src, changes

def deflatten_control_flow(src):
    # Heuristic: detect while true do ... if state == n then ... state=m end ... end
    changes=0
    m=re.search(r'(?ms)\blocal\s+([A-Za-z_][\w]*)\s*=\s*(\d+)\s*;?\s*while\s+true\s+do\b(.*?)\bend\b', src)
    if not m: return src,0
    var=m.group(1); body=m.group(3)
    # find state cases
    cases=list(re.finditer(rf'(?ms)\bif\s+{re.escape(var)}\s*==\s*(\d+)\s+then\b(.*?)(?=\b(?:elseif\s+{re.escape(var)}\s*==\s*\d+\s+then|end)\b)', body))
    if len(cases)<3: return src,0
    out=['-- LuauXom Generic: control-flow deflattening (heuristic)']
    for c in cases[:50]:
        st=c.group(1); blk=c.group(2).strip()
        blk=re.sub(rf'\b{re.escape(var)}\s*=\s*\d+\s*;?', '-- state transition removed', blk)
        out.append(f'-- state {st}\n{blk}')
    # keep original as fallback comment
    src='\n'.join(out) + '\n\n-- Original source below\n' + src
    return src,1

# ---------- Beautify ----------
def beautify_lua(src):
    # simple indentation beautifier
    lines=src.replace('\r\n','\n').replace('\r','\n').split('\n')
    out=[]; indent=0
    openers=re.compile(r'\b(function|if|for|while|repeat|do)\b|{\s*$|\(\s*$')
    closers=re.compile(r'^\s*(end|until\b|elseif\b|else\b|\}|\))')
    for line in lines:
        s=line.rstrip()
        st=s.strip()
        if not st: out.append(''); continue
        if closers.search(st):
            if re.match(r'^(end|until\b|\}|\))', st): indent=max(0,indent-1)
            elif re.match(r'^(elseif\b|else\b)', st): indent=max(0,indent-1)
        out.append('  '*indent + st)
        inc=0
        # count open/close keywords roughly
        inc += len(re.findall(r'\b(function|if|for|while|repeat|do)\b', st))
        inc -= len(re.findall(r'\bend\b', st))
        inc -= st.count('until ')
        inc -= 1 if st=='until' else 0
        # adjust for elseif/else which both close and open
        if re.match(r'^(elseif\b|else\b)', st): inc += 1
        indent=max(0, indent+inc)
    return '\n'.join(out)

# ---------- Serialization unpacking ----------
def unpack_serialized_strings(src):
    changes=0
    # table.concat({"a","b",...})
    def repl(m):
        nonlocal changes
        inner=m.group(1)
        parts=re.findall(r"""["']((?:[^"'\\]|\\.)*)["']""", inner)
        if not parts: return m.group(0)
        cleaned=re.sub(r"""["'](?:[^"'\\]|\\.)*["']|[,\s]""",'',inner)
        if cleaned!='': return m.group(0)
        changes+=1
        return encode_lua_string(''.join(decode_lua_escapes(p) for p in parts))
    src=re.sub(r'table\.concat\s*\(\s*\{(.*?)\}\s*\)', repl, src, flags=re.S)
    return src, changes

def _lua_extract_balanced_body(src, start_at):
    # extract body from start_at until matching 'end' for a function/if/for/while/do block
    depth=1
    i=start_at
    tokens=re.compile(r'\b(function|if|for|while|repeat|do|end|until)\b|--\[\[.*?\]\]|--[^\n]*|\[(=*)\[.*?\]\1\]|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', re.S)
    for m in tokens.finditer(src, start_at):
        t=m.group(1)
        if not t: continue
        if t in ('function','if','for','while','repeat','do'):
            depth+=1
        elif t in ('end','until'):
            depth-=1
            if depth==0:
                return src[start_at:m.start()], m.end()
    return None, None

def fold_mod256_char_tables(src):
    changes=0
    # Pattern: key table local K={n,...}; data table local D={{n,...},...}; loop string.char((D[i][j]+(256-K[i]))%256) or similar
    def eval_numexpr(expr):
        expr=expr.strip()
        try:
            if re.fullmatch(r'[\d\s\+\-\*\(\)%/]+', expr):
                return int(eval(expr, {"__builtins__":{}}, {}))
        except: pass
        m=re.fullmatch(r'\((\d+)\+(\d+)\)', expr)
        if m: return int(m.group(1))+int(m.group(2))
        if re.fullmatch(r'-?\d+', expr): return int(expr)
        return None
    # parse simple numeric tables
    def extract_braced(s, i):
        if i>=len(s) or s[i]!='{': return None, i
        depth=0
        j=i
        while j < len(s):
            if s[j]=='{': depth+=1
            elif s[j]=='}':
                depth-=1
                if depth==0: return s[i+1:j], j+1
            elif s[j]=='"' or s[j]=="'":
                q=s[j]; j+=1
                while j<len(s) and s[j]!=q:
                    if s[j]=='\\': j+=1
                    j+=1
            j+=1
        return None, i
    tables={}
    for m in re.finditer(r'\blocal\s+([A-Za-z_][\w]*)\s*=\s*\{', src):
        name=m.group(1)
        brace_pos = m.end()-1
        body, _ = extract_braced(src, brace_pos)
        if body is None: continue
        # flat number table
        if '{' not in body:
            nums=[]
            ok=True
            for part in re.split(r',', body):
                part=part.strip()
                if not part: continue
                v=eval_numexpr(part)
                if v is None: ok=False; break
                nums.append(v)
            if ok and len(nums)>=1 and all(0<=n<=256 for n in nums):
                tables[name]=nums
        else:
            # table of tables
            rows=[]
            ok=True
            for rm in re.finditer(r'\{([^{}]*)\}', body):
                nums=[]
                for part in re.split(r',', rm.group(1)):
                    part=part.strip()
                    if not part: continue
                    v=eval_numexpr(part)
                    if v is None: ok=False; break
                    nums.append(v)
                if not ok: break
                if nums: rows.append(nums)
            if ok and rows and all(all(0<=n<=255 for n in row) for row in rows):
                tables[name]=rows
    if not tables: return src,0
    # find decode loops: string.char((DATA[...][...]+(256-KEY[...]))%256) or (DATA-KEY)%256
    for km, kv in tables.items():
        if not isinstance(kv, list) or not kv: continue
        if isinstance(kv[0], list): continue # key should be flat
        for dm, dv in tables.items():
            if not isinstance(dv, list) or not dv: continue
            if not isinstance(dv[0], list):
                # single flat array
                dv2=[dv]
            else:
                dv2=dv
            # check for loop pattern using these names
            pat=re.compile(
                rf'string\.char\(\(\s*{re.escape(dm)}\s*\[\s*\w+\s*\]\s*\[\s*\w+\s*\]\s*\+\s*\(\s*256\s*-\s*{re.escape(km)}\s*\[\s*\w+\s*\]\s*\)\s*\)\s*%\s*256\s*\)',
                re.S
            )
            if not pat.search(src):
                # try without nested index on key
                pat2=re.compile(
                    rf'string\.char\(\(\s*{re.escape(dm)}\s*\[\s*\w+\s*\]\s*\+\s*\(\s*256\s*-\s*{re.escape(km)}\s*\[\s*\w+\s*\]\s*\)\s*\)\s*%\s*256\s*\)',
                    re.S
                )
                if not pat2.search(src):
                    continue
            # decode
            decoded=[]
            for i,row in enumerate(dv2):
                key = kv[i % len(kv)] if kv else 0
                try:
                    s=''.join(chr((b + (256-key)) % 256) for b in row)
                except: s=''
                if s: decoded.append(s)
            if decoded:
                repl = encode_lua_string(''.join(decoded)) if len(decoded)==1 else '{' + ','.join(encode_lua_string(s) for s in decoded) + '}'
                # replace the whole decode block with result assignment if simple
                # look for print(__P[1]) or table.concat(__P)
                # safer: append decoded result comment and replace obvious print(table[1]) patterns
                src += '\n-- LuauXom static decode: ' + encode_lua_string(''.join(decoded)) + '\n'
                # try to replace print(VAR[1]) with print("decoded")
                if len(decoded)==1:
                    for vm in re.finditer(r'print\(\s*([A-Za-z_][\w]*)\s*\[\s*1\s*\]\s*\)', src):
                        src = src[:vm.start()] + f'print({encode_lua_string(decoded[0])})' + src[vm.end():]
                        changes+=1
                        break
                changes+=1
    return src, changes

def fold_char_table_functions(src):
    changes=0
    tables={}
    for m in re.finditer(r'\blocal\s+([A-Za-z_][\w]*)\s*=\s*\{(\s*-?\d+\s*(?:,\s*-?\d+\s*){2,})\}', src):
        name=m.group(1)
        nums=[int(x) for x in re.findall(r'-?\d+', m.group(2))]
        if nums and all(0<=n<=255 for n in nums):
            try: tables[name]=bytes(nums).decode('latin1')
            except: pass
    if not tables:
        return src,0
    decoders=set()
    for fm in re.finditer(r'\blocal\s+function\s+([A-Za-z_][\w]*)\s*\(\s*([A-Za-z_][\w]*)\s*\)', src):
        fn=fm.group(1); param=fm.group(2)
        body, endpos = _lua_extract_balanced_body(src, fm.end())
        if not body: continue
        if 'string.char' in body and 'table.concat' in body and re.search(rf'\b{re.escape(param)}\s*\[', body):
            decoders.add(fn)
    for fn in decoders:
        for tname, val in tables.items():
            pat=re.compile(rf'\b{re.escape(fn)}\s*\(\s*{re.escape(tname)}\s*\)')
            def repl(mo):
                nonlocal changes
                pre = src[max(0,mo.start()-20):mo.start()]
                if re.search(r'\bfunction\s+$', pre):
                    return mo.group(0)
                changes += 1
                return encode_lua_string(val)
            src = pat.sub(repl, src)
    return src, changes

def luau_eval_capture(src, opts=None):
    import subprocess, tempfile, shutil
    opts=opts or {}
    work=tempfile.mkdtemp(prefix='luauxom-eval-')
    try:
        target=os.path.join(work,'target.lua')
        wrapper=os.path.join(work,'wrapper.lua')
        mock='/home/user/tools/roblox-mock.lua'
        with open(target,'w',encoding='utf-8',errors='replace') as f: f.write(src)
        pre='local SANDBOX_TARGET='+json.dumps(target)+'\nlocal SCRIPT_KEY='+json.dumps(opts.get("script_key",""))+'\n'
        hook=('local __prints = {}\n'
              'local __loads = {}\n'
              'local __calls = {}\n'
              'local __orig_print = print\n'
              'print = function(...)\n'
              '  local parts={}\n'
              "  for i=1,select('#',...) do parts[i]=tostring(select(i,...)) end\n"
              "  table.insert(__prints, table.concat(parts, '\\t'))\n"
              '  return __orig_print(...)\n'
              'end\n'
              'pcall(function() rawset(_G,"print",print) end)\n'
              'local __old_ls = loadstring or load\n'
              'local function __cap_ls(s,...)\n'
              '  local src=tostring(s)\n'
              '  table.insert(__loads, src)\n'
              '  table.insert(__calls, {fn="loadstring",len=#src})\n'
              '  if __old_ls then return __old_ls(src,...) end\n'
              "  return nil,'no loadstring'\n"
              'end\n'
              'pcall(function() loadstring = __cap_ls end)\n'
              'pcall(function() rawset(_G,"loadstring",__cap_ls) end)\n'
              'pcall(function() if getgenv then getgenv().loadstring = __cap_ls end end)\n'
              'local __old_getfenv = getfenv\n'
              'if type(__old_getfenv)=="function" then\n'
              '  getfenv = function(...)\n'
              '    local e = __old_getfenv(...)\n'
              '    if type(e)=="table" then pcall(function() rawset(e,"loadstring",__cap_ls) end) pcall(function() rawset(e,"print",print) end) end\n'
              '    return e\n'
              '  end\n'
              '  pcall(function() rawset(_G,"getfenv",getfenv) end)\n'
              'end\n')
        # Transform source for better loadstring capture: replace tail loadstring(env[...])() patterns
        src_exec = src
        try:
            import re as _re
            # Replace final IDENT(table.concat(IDENT))() with __LUAUXOM_LS(table.concat(IDENT))()
            m = _re.search(r'(\w+)\(table\.concat\((\w+)\)\)\(\)\s*$', src_exec)
            if m:
                var_payload = m.group(2)
                src_exec = src_exec[:m.start()] + f'__LUAUXOM_LS(table.concat({var_payload}))()' + src_exec[m.end():]
        except Exception:
            pass
        with open(wrapper,'w',encoding='utf-8',errors='replace') as f:
            f.write(pre); f.write(hook)
            f.write('\nlocal __LUAUXOM_LS = __cap_ls\n')
            f.write('\nlocal __mock_ok,__mock_err = true,nil\n')
            # Skip heavy mock for inline capture; hooks already installed
            f.write('\nlocal __run_ok,__run_err=pcall(function()\n')
            f.write(src_exec)
            f.write('\nend)\n')
            f.write('local function __jx(v)\n')
            f.write('  local t=type(v)\n')
            f.write('  if t=="nil" then return "null" end\n')
            f.write('  if t=="boolean" then return v and "true" or "false" end\n')
            f.write('  if t=="number" then return tostring(v) end\n')
            f.write('  if t=="string" then\n')
            f.write('    v=v:gsub("\\\\","\\\\\\\\"):gsub("\\"","\\\\\\""):gsub("\\n","\\\\n"):gsub("\\r","\\\\r"):gsub("\\t","\\\\t")\n')
            f.write('    return "\\"" .. v .. "\\""\n')
            f.write('  end\n')
            f.write('  if t=="table" then\n')
            f.write('    local isArr=true; local n=0\n')
            f.write('    for k,_ in pairs(v) do n=n+1 if type(k)~="number" then isArr=false end end\n')
            f.write('    if isArr then local out={} for i=1,#v do out[i]=__jx(v[i]) end return "["..table.concat(out,",").."]" end\n')
            f.write('    local out={} for k,val in pairs(v) do out[#out+1]=__jx(tostring(k))..":"..__jx(val) end return "{"..table.concat(out,",").."}"\n')
            f.write('  end\n')
            f.write('  return "\\"" .. tostring(v) .. "\\""\n')
            f.write('end\n')
            f.write('pcall(function() print("__LUAUXOM_EVAL__"..__jx({prints=__prints,loads=__loads,run_ok=__run_ok,run_err=tostring(__run_err),mock_ok=__mock_ok,mock_err=tostring(__mock_err)})) end)\n')
        r=subprocess.run(['/home/user/tools/tools/luau', wrapper], capture_output=True, text=True, timeout=opts.get('timeout',20), cwd=work)
        out=(r.stdout or '')+'\n'+(r.stderr or '')
        data={}
        m=re.search(r'__LUAUXOM_EVAL__(\{.*\})', out)
        if m:
            try: data=json.loads(m.group(1))
            except: pass
        cap={}
        m2=re.search(r'__LUAUXOM_CAPTURE__([\s\S]*?)__END__', out)
        if m2:
            try: cap=json.loads(m2.group(1))
            except: pass
        loads=list(data.get('loads',[])) + list(cap.get('loads') or [])
        return {'prints':data.get('prints',[]), 'loads':loads, 'http':cap.get('http') or [], 'log':out[-4000:]}
    except Exception as e:
        return {'prints':[], 'loads':[], 'http':[], 'log':str(e)}
    finally:
        shutil.rmtree(work, ignore_errors=True)

# ---------- Main pipeline ----------
def ast_structure_report(src):
    import subprocess, tempfile, os
    try:
        with tempfile.NamedTemporaryFile('w', suffix='.lua', delete=False, encoding='utf-8', errors='replace') as f:
            f.write(src); fn=f.name
        r=subprocess.run(['/home/user/tools/tools/luau-ast', fn], capture_output=True, text=True, timeout=15)
        os.unlink(fn)
        out=(r.stdout or '').strip()
        if out.startswith('{') or out.startswith('['):
            # count node types roughly
            types={}
            for m in re.finditer(r'"type"\s*:\s*"([^"]+)"', out[:200000]):
                t=m.group(1); types[t]=types.get(t,0)+1
            top=sorted(types.items(), key=lambda x:-x[1])[:20]
            return {'ok':True,'node_types':dict(top),'total_typed_nodes':sum(types.values())}
        return {'ok':False,'error':(r.stderr or r.stdout or '')[:300]}
    except Exception as e:
        return {'ok':False,'error':str(e)}

def roblox_behavior_capture(src, opts=None):
    import subprocess, tempfile, shutil, json, os, re
    opts=opts or {}
    work=tempfile.mkdtemp(prefix='luauxom-rb-')
    try:
        instrument='/home/user/tools/roblox-instrument.lua'
        wrapper=os.path.join(work,'w.lua')
        if os.path.exists(instrument):
            with open(instrument, 'r', encoding='utf-8', errors='replace') as fh:
                inst = fh.read()
        else:
            inst = ''
        # build wrapper: instrument + sample in pcall + dump capture
        code = inst + '\nlocal __ok,__err = pcall(function(...)\n' + src + '\nend)\n'
        code += r"""
local function __jx(v)
  local t=type(v)
  if t=="nil" then return "null" end
  if t=="boolean" then return v and "true" or "false" end
  if t=="number" then return tostring(v) end
  if t=="string" then v=v:gsub("\\","\\\\"):gsub("\"","\\\""):gsub("\n","\\n"):gsub("\r","\\r") return "\"" .. v .. "\"" end
  if t=="table" then
    local isArr=true; local n=0
    for k,_ in pairs(v) do n=n+1 if type(k)~="number" then isArr=false end end
    if isArr then local out={} for i=1,#v do out[i]=__jx(v[i]) end return "["..table.concat(out,",").."]" end
    local out={} for k,val in pairs(v) do out[#out+1]=__jx(tostring(k))..":"..__jx(val) end return "{"..table.concat(out,",").."}"
  end
  return "\"" .. tostring(v) .. "\""
end
pcall(function()
  local mm={} for k,v in pairs(__cap.meta) do mm[tostring(k)]=v end
  print("__LUAUXOM_ROBLOX_CAPTURE__"..__jx({ok=__ok,err=tostring(__err),calls=__cap.calls,news=__cap.news,sets=__cap.sets,prints=__cap.prints,meta=mm,handlers=__cap.handlers}).."__END__")
end)
"""
        with open(wrapper,'w',encoding='utf-8',errors='replace') as f: f.write(code)
        r=subprocess.run(['/home/user/tools/tools/luau', wrapper], capture_output=True, text=True, timeout=opts.get('timeout',35), cwd=work)
        out=(r.stdout or '')+'\n'+(r.stderr or '')
        m=re.search(r'__LUAUXOM_ROBLOX_CAPTURE__([\s\S]*?)__END__', out)
        data={}
        if m:
            try: data=json.loads(m.group(1))
            except: pass
        calls=data.get('calls',[]) or []
        news=data.get('news',[]) or []
        sets=data.get('sets',[]) or []
        prints=data.get('prints',[]) or []
        # reconstruct readable Lua (behavior-level, best-effort)
        lines=[]
        lines.append('-- Behavior-level reconstruction from runtime capture.')
        lines.append('-- This is NOT guaranteed original source; handler bodies/logic may be missing.')
        lines.append('')
        # normalize records (support old string format and new dict format)
        norm_news=[]; norm_sets=[]; norm_calls=[]
        for n in news[:400]:
            if isinstance(n, dict): norm_news.append(n)
            else: norm_news.append({'class':str(n),'id':None})
        for s in sets[:1200]:
            if isinstance(s, dict): norm_sets.append(s)
            else: norm_sets.append({'raw':str(s)})
        for c in calls[:1200]:
            if isinstance(c, dict): norm_calls.append(c)
            else: norm_calls.append({'raw':str(c)})
        meta_raw=data.get('meta',{}) or {}
        meta={}
        if isinstance(meta_raw, dict):
            for k,v in meta_raw.items():
                try: meta[int(k)]=v if isinstance(v,dict) else {}
                except: pass
        elif isinstance(meta_raw, list):
            for i,v in enumerate(meta_raw):
                if isinstance(v,dict): meta[i+1]=v
        handlers=data.get('handlers',[]) or []
        hcalls={}; hsets={}
        for c in norm_calls:
            hid=c.get('handler')
            if hid is not None:
                try: hid=int(hid); hcalls.setdefault(hid,[]).append(c)
                except: pass
        for s in norm_sets:
            hid=s.get('handler')
            if hid is not None:
                try: hid=int(hid); hsets.setdefault(hid,[]).append(s)
                except: pass

        # service vars
        svc_map={} # service name -> var
        for c in norm_calls:
            mth=c.get('method','')
            args=c.get('args',[])
            if mth=='GetService' and args:
                sname=str(args[0]).strip('"\'')
                if sname not in svc_map:
                    v=re.sub(r'[^A-Za-z0-9_]','_',sname)
                    if not v or v[0].isdigit(): v='svc_'+v
                    svc_map[sname]=v
        for sname,v in svc_map.items():
            lines.append(f'local {v} = game:GetService("{sname}")')
        if svc_map: lines.append('')

        # instance vars by id
        id_var={}
        class_counts={}
        for rec in norm_news:
            cls=str(rec.get('class','Instance'))
            iid=rec.get('id')
            base=re.sub(r'[^A-Za-z0-9_]','_',cls)
            if not base: base='inst'
            base=base[0].lower()+base[1:]
            class_counts[base]=class_counts.get(base,0)+1
            v=f"{base}{class_counts[base]}" if class_counts[base]>1 else base
            # avoid collision with service names
            if v in svc_map.values(): v=v+'_obj'
            if iid is not None: id_var[iid]=v
            lines.append(f'local {v} = Instance.new("{cls}")')
        if norm_news: lines.append('')

        # map service GetService return ids to service vars
        for c in norm_calls:
            if c.get('method')=='GetService' and c.get('args'):
                sname=str(c['args'][0]).strip('"\'')
                rid=c.get('ret_id')
                if sname in svc_map and rid is not None:
                    id_var[rid]=svc_map[sname]
        # map root objects
        for iid,mrec in meta.items():
            n=mrec.get('name')
            if n in ('game','workspace','script','Game','Workspace','Script'):
                id_var[iid]=n
            if isinstance(n,str) and n.startswith('Players.LocalPlayer'):
                id_var[iid]=n
        # pre-assign var names for important return objects (Tweens, etc.)
        ret_counts={}
        for c in norm_calls:
            rid=c.get('ret_id'); mth=c.get('method','')
            if rid is None or rid in id_var: continue
            rname=str(c.get('ret_name',''))
            base=None
            if mth=='Create' and str(c.get('obj',''))=='TweenService': base='tween'
            elif mth=='Clone': base='clone'
            elif mth in ('WaitForChild','FindFirstChild','FindFirstChildOfClass','findFirstChild'):
                a=c.get('args',[])
                if a: base=re.sub(r'[^A-Za-z0-9_]','_',str(a[0]).strip('"\''))
                if not base: base='obj'
                base=base[0].lower()+base[1:] if base else 'obj'
            if base:
                ret_counts[base]=ret_counts.get(base,0)+1
                id_var[rid]=f"{base}{ret_counts[base]}" if ret_counts[base]>1 else base

        def resolve_id(iid, fallback=None, _depth=0):
            if iid is None: return fallback
            try: iid=int(iid)
            except: return fallback
            if iid in id_var: return id_var[iid]
            if _depth>8: return fallback or f"inst_{iid}"
            m=meta.get(iid, {})
            name=m.get('name')
            if isinstance(name,str) and name.startswith('Enum.'):
                return name
            parent=m.get('parent'); prop=m.get('prop')
            if parent is not None and prop:
                pv = resolve_id(parent, None, _depth+1)
                if pv:
                    # avoid "inst_x.Prop" when parent unknown - still ok
                    return f"{pv}.{prop}"
            if isinstance(name,str) and name in ('workspace','game','script','Workspace','Game'):
                return name
            return fallback or (name if isinstance(name,str) and not name.startswith('inst_') else f"inst_{iid}")

        def ref(v):
            if v is None: return 'nil'
            if isinstance(v,str):
                m=re.match(r'^__INST_(\d+)$', v)
                if m:
                    return resolve_id(int(m.group(1)))
                return v
            return str(v)

        # apply sets, grouped by instance id in order of appearance
        # but keep readable: emit as var.Prop = value
        emitted_sets=set()
        for srec in norm_sets:
            if 'raw' in srec:
                line=srec['raw'][:300]
                lines.append(line)
                continue
            if srec.get('handler') is not None: continue
            iid=srec.get('id'); prop=srec.get('prop',''); val=ref(srec.get('value'))
            obj=str(srec.get('obj',''))
            v=resolve_id(iid, obj)
            line=f'{v}.{prop} = {val}'
            if line in emitted_sets: continue
            emitted_sets.add(line)
            lines.append(line[:800])
        if norm_sets: lines.append('')

        # calls/connections
        for crec in norm_calls:
            if 'raw' in crec:
                c=crec['raw']
                if ':GetService(' in c: continue
                lines.append(c[:300])
                continue
            if crec.get('handler') is not None: continue
            mth=crec.get('method','')
            if mth=='GetService': continue
            iid=crec.get('id'); obj=str(crec.get('obj',''))
            v=resolve_id(iid, obj)
            args=crec.get('args',[])
            if mth in ('Connect','connect','Once'):
                hid = crec.get('handler_id')
                body=[]
                if hid is not None:
                    try: hid=int(hid)
                    except: hid=None
                if hid is not None:
                    # emit traced sets/calls in order of appearance? simple: sets then calls
                    for srec2 in hsets.get(hid,[])[:80]:
                        prop2=srec2.get('prop',''); val2=ref(srec2.get('value'))
                        v2=resolve_id(srec2.get('id'), str(srec2.get('obj','')))
                        body.append(f'    {v2}.{prop2} = {val2}'[:800])
                    for crec2 in hcalls.get(hid,[])[:120]:
                        m2=crec2.get('method','')
                        if m2 in ('Connect','connect','Once'): continue
                        v2=resolve_id(crec2.get('id'), str(crec2.get('obj','')))
                        a2=crec2.get('args',[])
                        if m2=='__call':
                            # if it's like obj.Method(self,...) render as obj:Method(...)
                            a2r=[ref(x) if isinstance(x,str) and x.startswith("__INST_") else str(x)[:500] for x in a2[:6]]
                            if '.' in v2 and a2r and a2r[0]==v2.rsplit('.',1)[0]:
                                body.append(f'    {v2.rsplit(".",1)[0]}:{v2.rsplit(".",1)[1]}({", ".join(a2r[1:])})')
                            else:
                                body.append(f'    {v2}({", ".join(a2r)})')
                        else:
                            a2r=[ref(x) if isinstance(x,str) and x.startswith("__INST_") else str(x)[:500] for x in a2[:6]]
                            ret_id2=crec2.get('ret_id')
                            lhs=''
                            if ret_id2 is not None and ret_id2 in id_var and m2 in ('Create','Clone','WaitForChild','FindFirstChild','FindFirstChildOfClass','findFirstChild','GetPropertyChangedSignal'):
                                lhs=f'local {id_var[ret_id2]} = '
                            body.append(f'    {lhs}{v2}:{m2}({", ".join(a2r)})')
                lines.append(f'{v}:{mth}(function(...)')
                if body:
                    for b in body[:120]: lines.append(b[:400])
                else:
                    lines.append('    --[[ TODO: handler body not recovered by behavior capture ]]')
                lines.append('end)')
            elif mth=='__call':
                ar=[ref(x) if isinstance(x,str) and x.startswith('__INST_') else str(x)[:500] for x in args[:6]]
                if '.' in v and ar and ar[0]==v.rsplit('.',1)[0]:
                    lines.append(f'{v.rsplit(".",1)[0]}:{v.rsplit(".",1)[1]}({", ".join(ar[1:])})')
                else:
                    lines.append(f'{v}({", ".join(ar)})')
            else:
                ar=[ref(x) if isinstance(x,str) and x.startswith('__INST_') else str(x)[:500] for x in args[:6]]
                ret_id=crec.get('ret_id')
                lhs=''
                if ret_id is not None and ret_id in id_var and mth in ('Create','Clone','WaitForChild','FindFirstChild','FindFirstChildOfClass','findFirstChild','GetPropertyChangedSignal'):
                    lhs=f'local {id_var[ret_id]} = '
                lines.append(f'{lhs}{v}:{mth}({", ".join(ar)})')
        if prints:
            lines.append('')
            for p in prints[:60]: lines.append(f'print({json.dumps(str(p)[:200])})')
        recovered='\n'.join(lines)
        ok=bool(calls or news or sets or prints)
        return {'ok':ok,'calls':calls[:300],'news':news[:120],'sets':sets[:300],'prints':prints[:60],'recovered':recovered,'log':out[-2000:]}
    except Exception as e:
        import traceback as _tb
        return {'ok':False,'calls':[],'news':[],'sets':[],'prints':[],'recovered':'','log':str(e)+'\n'+_tb.format_exc()}
    finally:
        shutil.rmtree(work, ignore_errors=True)

def _run_cmd(cmd, cwd=None, timeout=120):
    import subprocess
    try:
        r=subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
        return r.returncode, r.stdout or '', r.stderr or ''
    except Exception as e:
        return 1, '', str(e)


# ---------------------------------------------------------------------------
# Prometheus / EVIL AXE (STUDIOS V2) structural family test
# ---------------------------------------------------------------------------
def looks_like_prometheus_vm(src):
    """Structural test for Prometheus-family VMs (incl. EVIL AXE Studios V2).

    EVIL AXE wraps the Prometheus engine and salts its string table, so its
    output does not carry the stock family banner. Variants differ a lot:
      - classic Prometheus: `local T = {"\\ddd\\ddd..."; ...}` with %/^ decoding
      - XFuscate/Prometheus-pro: `return(function(...)local T = {"B64=="...}`
    We therefore score a set of independent structural markers and require a
    strong majority, rather than one exact byte pattern.
    """
    if len(src) < 400:
        return False
    head = src[:4000]
    signals = [
        bool(re.search(r'local\s+\w+\s*=\s*\{\s*"', src)),
        bool(re.search(r'return\s*\(?\s*function\s*\(\s*\.\.\.\s*\)\s*local\s+\w+\s*=\s*\{', head)),
        bool(re.search(r'\d+\s*%\s*\d{3,}', src)),
        bool(re.search(r'\(\s*\d+\s*%\s*\d+\s*\)\s*\^', src)),
        bool(re.search(r'while\s+[A-Za-z_]\w*\s+do', src)),
        bool(re.search(r'\bnewproxy\b', src)) or bool(re.search(r'\bgetfenv\b', src)),
        len(re.findall(r'\\\d{2,3}', src[:200000])) > 40,
        bool(re.search(r'"\s*[A-Za-z0-9+/]{8,}={0,2}\s*"', head)),
        bool(re.search(r'\bloadstring\b|\bsetfenv\b', src)) or bool(re.search(r'\bselect\s*\(', src)),
    ]
    # Prometheus forks (Hercules, EVIL AXE, XFuscate, ...) keep the same VM
    # skeleton but may differ in the string-table form; recognise the vendor
    # banner as a structural signal.
    if re.search(r'hercules-obfuscator|Obfuscated by Hercules|STUDIOS V2 OBFUSCATOR|eaxe\.net', src, re.I):
        signals.append(True)
        signals.append(True)
    score = sum(1 for c in signals if c)
    # A Prometheus string-table wrapper plus at least three corroborating VM
    # markers is enough; without the wrapper require five.
    if signals[0] or signals[1]:
        return score >= 4
    return score >= 5

def deobfuscate(src, opts=None):
    opts=dict(opts or {})
    dynamic_explicit = 'dynamic' in opts
    opts.setdefault('dynamic', True)
    opts.setdefault('differential', True)
    opts.setdefault('maximum', True)
    opts.setdefault('beautify', True)
    opts.setdefault('runtime', True)
    opts.setdefault('runtime_timeout', 30)
    opts.setdefault('anti_tamper', True)
    opts.setdefault('strip_comments', True)
    orig_src = src
    vm_info = detect_vm_patterns(src)
    vm_lift_text, vm_lift_report = lift_vm_heuristic(src)
    fams, fam_text = family_report(src)
    report={'passes':[], 'signatures':detect_signatures(src), 'vm':vm_info, 'vm_lift':vm_lift_report, 'families':fams, 'notes':[], 'confidence':'low', 'confidence_reasons':[],
            'options': {k: opts.get(k) for k in ('maximum', 'dynamic', 'differential', 'runtime', 'runtime_timeout', 'anti_tamper', 'beautify', 'strip_comments')}}
    try:
        report['ast'] = ast_structure_report(src)
        if report['ast'].get('ok'): report['notes'].append('AST parsed via luau-ast.')
    except Exception as e:
        report['notes'].append(f'ast: {e}')
    if vm_info.get('is_vm_like'):
        report['notes'].append('VM-like patterns detected; heuristic VM lifting/dispatch analysis applied.')
    passes=[
        ('decode_string_escapes', decode_string_escapes_pass),
        ('remove_anti_debug_loops', remove_anti_debug_loops),
        ('decode_string_char', decode_string_char_pass),
        ('unpack_serialized_strings', unpack_serialized_strings),
        ('fold_char_table_functions', fold_char_table_functions),
        ('fold_mod256_char_tables', fold_mod256_char_tables),
        ('decode_hex_blob', decode_hex_blob_pass),
        ('decode_base64', decode_base64_pass),
        ('decode_xor', decode_xor_pass),
        ('constant_propagation', constant_propagation),
        ('fold_literal_arithmetic', fold_literal_arithmetic),
        ('fold_string_concat_literals', fold_string_concat_literals),
        ('fold_constant_conditionals', fold_constant_conditionals),
        ('inline_simple_string_locals', inline_simple_string_locals),
        ('alias_propagation', alias_propagation),
        ('fold_char_table_functions_2', fold_char_table_functions),
        ('dead_code_removal', dead_code_removal),
        ('pro_dead_code_elimination', pro_dead_code_elimination),
        ('remove_empty_blocks', remove_empty_blocks),
        ('deflatten_control_flow', deflatten_control_flow),
    ]
    max_pass_rounds = 4 if opts.get('maximum', False) else 1
    for round_index in range(max_pass_rounds):
        round_changed = False
        for name, fn in passes:
            try:
                src2, chg = fn(src)
                if chg and src2 != src:
                    entry = {'name': name, 'changes': chg}
                    if round_index:
                        entry['round'] = round_index + 1
                    report['passes'].append(entry)
                    src = src2
                    round_changed = True
            except Exception as e:
                report['notes'].append(f'{name}: {e}')
        if not round_changed:
            break
    report['static_pass_rounds'] = round_index + 1
    # Dynamic eval capture (option or auto for loaders/small scripts)
    loader_like = bool(re.search(r'loadstring|getfenv|table\.concat|bit32\.bxor|string\.char\(|\bload\s*\(', orig_src))
    do_dyn = (bool(opts.get('dynamic')) if dynamic_explicit else
              (len(orig_src) < 250000 and (len(report['passes']) <= 3 or loader_like)))
    dyn_result = None
    if do_dyn:
        try:
            dyn_result = luau_eval_capture(orig_src, {'script_key': opts.get('script_key',''), 'timeout': 25})
            report['dynamic'] = {k:v for k,v in dyn_result.items() if k!='log'}
            if dyn_result.get('prints'):
                report['notes'].append('Dynamic eval captured print output.')
                prints = dyn_result['prints'][:30]
                src += '\n\n-- LuauXom Dynamic Capture: print output\n'
                for p in prints:
                    src += '-- print: ' + str(p)[:500] + '\n'
            if dyn_result.get('loads'):
                loads=[str(x) for x in dyn_result['loads'] if str(x).strip()]
                if loads:
                    report['notes'].append(f'Dynamic eval captured {len(loads)} loadstring payload(s).')
                    best=max(loads, key=len)
                    if len(best)>20:
                        try:
                            inner, inner_rep = deobfuscate(best, {'beautify': True, 'dynamic': False, 'differential': False, 'script_key': opts.get('script_key','')})
                            report['dynamic_inner_passes'] = inner_rep.get('passes',[])
                            report['dynamic_inner_confidence'] = inner_rep.get('confidence')
                            inner_clean = inner
                            inner_stripped = re.sub(r'^-- Deobfuscated by LuauXom.*\n?', '', inner_clean, flags=re.M)
                            inner_stripped = re.sub(r'^-- Capabilities:.*\n?', '', inner_stripped, flags=re.M)
                            inner_stripped = re.sub(r'^-- Confidence:.*\n?', '', inner_stripped, flags=re.M)
                            inner_stripped = re.sub(r'^-- Passes:.*\n?', '', inner_stripped, flags=re.M)
                            inner_stripped = re.sub(r'^-- Detected signatures:.*\n?', '', inner_stripped, flags=re.M)
                            inner_stripped = re.sub(r'^-- VM analysis:.*\n?', '', inner_stripped, flags=re.M)
                            inner_stripped = inner_stripped.strip()
                            inner_body = re.sub(r'^--.*\n', '', inner_stripped, flags=re.M).strip()
                            if len(inner_body) > 0 and (inner_rep.get('passes') or inner_rep.get('dynamic',{}).get('prints') or len(inner_stripped) < len(orig_src)):
                                src = inner_stripped.rstrip() + '\n\n--[[ Original loader (preserved)\n' + orig_src[:120000].replace(']]','] ]') + '\n]]\n'
                                report['notes'].append('Promoted dynamic recovered payload as main output.')
                                report['passes'].append({'name':'dynamic_payload_recovery','changes':1})
                            else:
                                src += '\n\n-- LuauXom Dynamic Capture: deobfuscated loadstring payload\n' + inner[:200000] + '\n'
                        except Exception as e:
                            report['notes'].append(f'dynamic_inner: {e}')
                            src += '\n\n-- LuauXom Dynamic Capture: loadstring payload (captured, not auto-executed)\n--[[\n' + best[:200000].replace(']]','] ]') + '\n]]\n'
        except Exception as e:
            report['notes'].append(f'dynamic_eval: {e}')

    # --- Generic runtime stage (trace-driven) ------------------------------
    # An obfuscator can hide the program behind any amount of string tables,
    # ciphers or nested VMs, but it still has to hand the real program to the
    # runtime eventually.  Running the chunk inside the sandboxed Luau runtime
    # (our own harness, no external deobfuscator) and observing every string
    # that reaches loadstring/load recovers the payload for ANY such
    # construction.  When that produces a program, it *is* the deobfuscation.
    if opts.get('runtime', True):
        try:
            import lxrt
            rt_timeout = int(opts.get('runtime_timeout', 30))
            rt_rep = lxrt.run_dynamic(orig_src, timeout=rt_timeout)
            report['runtime'] = {
                'engine': rt_rep.get('engine'),
                'ran': rt_rep.get('ran'),
                'ok': rt_rep.get('ok'),
                'error': (rt_rep.get('err') or '')[:300],
                'failure_class': rt_rep.get('failure_class'),
                'loads': len(rt_rep.get('loads') or []),
                'prints': len(rt_rep.get('prints') or []),
                'missing_attributes': sorted(set(rt_rep.get('missing_attributes') or []))[:40],
            }
            # On fast missing-global failures, rerun with a nil-preserving
            # diagnostic metatable: report absent environment names without
            # replacing them with truthy proxies or changing script behavior.
            rt_error = str(rt_rep.get('err') or '')
            if rt_rep.get('ran') and not rt_rep.get('ok') and any(
                    marker in rt_error for marker in ("nil value", "index nil", "compare number < nil")):
                diag = lxrt.run_dynamic(orig_src, timeout=min(rt_timeout, 8), trace_unknown='names')
                if diag.get('missing_globals'):
                    report['runtime']['missing_globals'] = sorted(set(diag['missing_globals']))[:40]
            recovered = [l for l in (rt_rep.get('loads') or []) if l.get('kind') == 'src']
            if recovered:
                payloads = lxrt.capture_payload_tree(orig_src, timeout=rt_timeout)
                if payloads:
                    # Prefer the deepest compiled payload (often the decoded
                    # leaf), then break ties by whether it contains recognizable
                    # Lua structure and is not just a short opaque token.
                    def payload_rank(item):
                        text = item['text']
                        words = sum(bool(re.search(r'\b' + w + r'\b', text))
                                    for w in ('local', 'function', 'return', 'end', 'then'))
                        return (item['depth'], words, min(item['bytes'], 200000))
                    best_item = max(payloads, key=payload_rank)
                    best = best_item['text']
                    inner, inner_rep = deobfuscate(
                        best, {'beautify': True, 'dynamic': False, 'differential': False,
                               'runtime': False, 'runtime_timeout': rt_timeout,
                               'script_key': opts.get('script_key', '')})
                    inner_body = '\n'.join(l for l in inner.split('\n') if not l.startswith('--'))
                    if inner_body.strip():
                        src = inner.strip() + '\n\n--[[ original loader preserved ]]\n'
                        report['passes'].append({'name': 'runtime_payload_recovery',
                                                 'changes': 1,
                                                 'engine': rt_rep.get('engine'),
                                                 'depth': best_item['depth']})
                        report['runtime']['recovered'] = len(best)
                        report['runtime']['layers'] = len(payloads)
                        report['runtime']['depth'] = best_item['depth']
                        report['notes'].append(
                            'Runtime capture recovered a compiled payload (%d bytes at depth %d) '
                            'and promoted it as the main output.' % (len(best), best_item['depth']))
            elif rt_rep.get('prints'):
                report['notes'].append(
                    'Runtime executed the chunk and captured %d print(s); no payload load observed.'
                    % len(rt_rep['prints']))
        except Exception as e:
            report['notes'].append('runtime: %s' % e)

    # --- In-house VM stage -------------------------------------------------
    # The generic owns its VM recovery: container -> dispatch -> handler
    # effects -> constant decoding -> lifted listing. Nothing is delegated to
    # another deobfuscator, and when the VM cannot be fully discharged we say so
    # instead of presenting a behaviour-level stub as a deobfuscation.
    vm_source_recovered = False
    vm_is_present = False

    # --- constant / serialisation decoding --------------------------------
    # Same in-house repertoire the VM stage uses, applied to the whole chunk so
    # that non-VM obfuscators benefit too (base64/hex/xor/rot/char tables).
    try:
        import importlib
        lxdecode = importlib.import_module('lxdecode')
        const_info = lxdecode.analyse_constants(orig_src)
        if const_info['tables']:
            methods = sorted(const_info['methods'])
            report['constant_decode'] = {
                'tables': [{'name': t['name'], 'size': t['size'],
                            'methods': t['methods'],
                            'decoded_values': [str(v)[:180] for v in t.get('values', [])[:8]]}
                           for t in const_info['tables'][:20]],
                'methods': methods,
                'payloads': [{'table': p['table'], 'bytes': len(p['text'])}
                             for p in const_info['payloads']][:5],
            }
            if methods:
                report['passes'].append({'name': 'constant_decode', 'changes': len(methods),
                                         'methods': methods})
                report['notes'].append('decoded constant tables with: ' + ', '.join(methods))
            if const_info['payloads']:
                report['notes'].append(
                    'serialised payload(s) found: ' +
                    ', '.join('%s(%dB)' % (p['table'], len(p['text']))
                              for p in const_info['payloads'][:3]))
    except Exception as e:
        report['notes'].append(f'constant_decode: {e}')

    # --- in-house VM engine ------------------------------------------------
    try:
        import importlib
        lxvm = importlib.import_module('lxvm')
        vm_code, vm_report = lxvm.recover_vm(orig_src)
        vm_is_present = bool(vm_report.get('stages'))
        report['vm_analysis'] = {'stages': vm_report.get('stages', []),
                                 'notes': vm_report.get('notes', [])[:12],
                                 'recovered': bool(vm_code)}
        for n in vm_report.get('notes', [])[:6]:
            report['notes'].append('vm: ' + n)
        if vm_code and vm_code.strip():
            src = vm_code.rstrip() + '\n'
            vm_source_recovered = True
            report['passes'].append({'name': 'vm_devirtualize', 'changes': 1,
                                     'engine': 'luauxom-generic-vm'})
            report['vm_devirtualized'] = True
    except Exception as e:
        report['notes'].append(f'vm_analysis: {e}')

    # Roblox/VM behavior capture fallback
    if (not vm_source_recovered) and (not vm_is_present) and (not report.get('dynamic',{}).get('loads')) and (not report.get('dynamic',{}).get('prints')):
        try:
            rb = roblox_behavior_capture(orig_src, {'script_key': opts.get('script_key',''), 'timeout': 35})
            if rb.get('ok') and (rb.get('calls') or rb.get('news') or rb.get('sets')):
                report['roblox_capture'] = {k:v for k,v in rb.items() if k!='log'}
                report['notes'].append('Roblox behavior capture recovered API interactions.')
                recovered = rb.get('recovered','')
                if recovered.strip():
                    src = recovered.rstrip() + '\n'
                    report['passes'].append({'name':'roblox_behavior_recovery','changes':1})
        except Exception as e:
            report['notes'].append(f'roblox_capture: {e}')

    # The generic pipeline never delegates to a family-specific engine.

    if opts.get('anti_tamper', True) and not vm_source_recovered:
        src,_=neutralize_anti_tamper(src)
    if not vm_source_recovered:
        src,chg = pro_dead_code_elimination(src)
        if chg: report['passes'].append({'name':'pro_dead_code_elimination_final','changes':chg})
    if opts.get('strip_comments', True) and not any(p.get('name')=='roblox_behavior_recovery' for p in report.get('passes',[])):
        src = strip_unnecessary_comments(src)
    if opts.get('beautify', True) and not vm_source_recovered:
        src=beautify_lua(src)

    # Confidence scoring
    reasons=[]
    score=0
    if report['passes']: score += min(len(report['passes'])*15, 45); reasons.append(f"{len(report['passes'])} passes applied")
    if report.get('dynamic',{}).get('loads'): score += 25; reasons.append('dynamic loadstring captured')
    if report.get('dynamic',{}).get('prints'): score += 10; reasons.append('dynamic print captured')
    if report.get('signatures'): score += 10; reasons.append('known signatures detected')
    if vm_info.get('is_vm_like'): score += 5; reasons.append('VM patterns analyzed')
    if score>=70: conf='high'
    elif score>=35: conf='medium'
    else: conf='low'
    report['confidence']=conf
    report['confidence_reasons']=reasons

    # Differential behavior check (best-effort, sandboxed)
    if opts.get('differential', False) or (opts.get('dynamic') and len(orig_src)<100000):
        try:
            orig_dyn = dyn_result if dyn_result else luau_eval_capture(orig_src, {'script_key': opts.get('script_key',''), 'timeout': 15})
            out_dyn = luau_eval_capture(src, {'script_key': opts.get('script_key',''), 'timeout': 15})
            report['differential'] = {
                'original_prints': orig_dyn.get('prints',[])[:20],
                'output_prints': out_dyn.get('prints',[])[:20],
                'original_loads': len(orig_dyn.get('loads',[])),
                'output_loads': len(out_dyn.get('loads',[])),
                'match': orig_dyn.get('prints',[]) == out_dyn.get('prints',[])
            }
            if report['differential']['match']:
                report['confidence_reasons'].append('differential print behavior matched')
                score += 10
                if report['confidence']=='low': report['confidence']='medium'
        except Exception as e:
            report['notes'].append(f'differential: {e}')

    # Build footer with errors / missing-things report (requested behavior)
    footer_lines = []
    footer_lines.append('--[[ LuauXom Generic Deobfuscator Report')
    footer_lines.append(f'Confidence: {report.get("confidence","low")}')
    if report.get('confidence_reasons'):
        footer_lines.append('Reasons: ' + '; '.join(str(r) for r in report.get('confidence_reasons',[])[:12]))
    if report.get('passes'):
        footer_lines.append('Passes: ' + ', '.join(str(p.get("name")) + (f"({p.get('engine')})" if p.get('engine') else "") for p in report.get('passes',[])))
    if report.get('families'):
        fams = report.get('families')
        if isinstance(fams, list) and fams:
            footer_lines.append('Detected families: ' + ', '.join(str(f.get('name',f)) if isinstance(f,dict) else str(f) for f in fams[:8]))
    # Missing / unresolved
    missing=[]
    vm=report.get('vm',{}) or {}
    if vm.get('is_vm_like'):
        missing.append('VM-like/virtualized patterns detected; full source-level VM devirtualization is not guaranteed.')
    if any(p.get('name')=='roblox_behavior_recovery' for p in report.get('passes',[])):
        missing.append('Output is behavior-level reconstruction from runtime capture; handler bodies/branching logic/state machines may be missing or stubbed.')
    dyn=report.get('dynamic',{}) or {}
    if not dyn.get('ok') and opts.get('dynamic'):
        missing.append('Dynamic execution did not complete successfully; captured behavior may be incomplete.')
    if dyn.get('ok') and not dyn.get('loads') and not dyn.get('prints') and vm.get('is_vm_like'):
        missing.append('Dynamic capture observed no loadstring/print payloads; VM likely executed internally without exposing recoverable source.')
    if report.get('roblox_capture') and not report.get('roblox_capture',{}).get('ok'):
        missing.append('Roblox behavior capture failed or returned no useful data.')
    if not report.get('passes'):
        missing.append('No meaningful transform pass changed the input; output may still be obfuscated.')
    # include notes as issues/errors context
    notes = report.get('notes',[]) or []
    err_notes=[n for n in notes if isinstance(n,str) and any(k in n.lower() for k in ['error','fail','timeout','exception','traceback','missing'])]
    if err_notes:
        footer_lines.append('Errors/Warnings:')
        for n in err_notes[:12]:
            footer_lines.append(' - ' + str(n)[:400])
    if missing:
        footer_lines.append('Missing/Unresolved:')
        for m in missing[:12]:
            footer_lines.append(' - ' + m)
    if notes:
        footer_lines.append('Notes:')
        for n in notes[:16]:
            footer_lines.append(' - ' + str(n)[:400])
    footer_lines.append(']]')
    footer = '\n' + '\n'.join(footer_lines) + '\n'

    header='--[[ deobfuscated by LuauXom Site Generic Deobfuscator\n\nour yt : https://youtube.com/@axos0022\n\nour discord (LuauXom server) : https://discord.gg/hX4sbTbXyM\n\n]]\n\n'
    src=header + src + footer
    if len(src)>MAX_OUT: src=src[:MAX_OUT] + '\n-- [truncated]\n' + footer
    return src, report

def dynamic_trace(src, opts=None):
    import subprocess, tempfile, shutil
    opts=opts or {}
    work=tempfile.mkdtemp(prefix='luauxom-dyn-')
    try:
        target=os.path.join(work,'target.lua')
        wrapper=os.path.join(work,'wrapper.lua')
        mock='/home/user/tools/roblox-mock.lua'
        with open(target,'w',encoding='utf-8',errors='replace') as f: f.write(src)
        hook=r"""
local __lx_calls = {}
local __lx_loads = {}
local __old_loadstring = loadstring or load
local function __lx_wrap(name, fn)
  return function(...)
    table.insert(__lx_calls, {name=name, n=select('#',...)})
    return fn(...)
  end
end
if type(bit32)=='table' and type(bit32.bxor)=='function' then bit32.bxor = __lx_wrap('bit32.bxor', bit32.bxor) end
if type(string)=='table' and type(string.char)=='function' then string.char = __lx_wrap('string.char', string.char) end
loadstring = function(s,...)
  table.insert(__lx_loads, tostring(s))
  if __old_loadstring then return __old_loadstring(s,...) end
  return nil, 'no loadstring'
end
_G.loadstring = loadstring
"""
        pre=f'local SANDBOX_TARGET={json.dumps(target)}\nlocal SCRIPT_KEY={json.dumps(opts.get("script_key",""))}\n_G.SCRIPT_KEY=SCRIPT_KEY\n'
        with open(wrapper,'w',encoding='utf-8',errors='replace') as f:
            f.write(pre)
            f.write(hook)
            if os.path.exists(mock):
                f.write('\n'+open(mock,'r',encoding='utf-8',errors='replace').read())
        r=subprocess.run(['/home/user/tools/tools/luau', wrapper], capture_output=True, text=True, timeout=opts.get('timeout',25), cwd=work)
        out=(r.stdout or '') + '\n' + (r.stderr or '')
        cap={}
        m=re.search(r'__LUAUXOM_CAPTURE__([\s\S]*?)__END__', out)
        if m:
            try: cap=json.loads(m.group(1))
            except: pass
        return {'ok':True,'capture':cap,'log':out[:6000]}
    finally:
        shutil.rmtree(work, ignore_errors=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('-o','--output', required=True)
    ap.add_argument('--report', default=None)
    ap.add_argument('--no-beautify', action='store_true')
    ap.add_argument('--dynamic', action='store_true', default=True)
    ap.add_argument('--no-dynamic', dest='dynamic', action='store_false')
    ap.add_argument('--differential', action='store_true', default=True)
    ap.add_argument('--no-differential', dest='differential', action='store_false')
    ap.add_argument('--maximum', action='store_true', default=True)
    ap.add_argument('--no-maximum', dest='maximum', action='store_false')
    ap.add_argument('--script-key', default='')
    args=ap.parse_args()
    src=read_file(args.input)
    out,report=deobfuscate(src, {'beautify': not args.no_beautify, 'dynamic': args.dynamic, 'differential': args.differential, 'maximum': args.maximum, 'script_key': args.script_key})
    if args.dynamic and not report.get('dynamic'):
        dyn=dynamic_trace(src, {'script_key': args.script_key})
        report['dynamic']= {k:v for k,v in dyn.items() if k!='log'}
        report['dynamic_log_tail']=dyn.get('log','')[-2000:]
    write_file(args.output, out)
    if args.report:
        write_file(args.report, json.dumps(report, indent=2))

if __name__=='__main__':
    main()
