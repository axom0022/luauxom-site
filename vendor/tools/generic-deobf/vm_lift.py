# LuauXom Site - VM detection/lifting helpers (heuristic but real)
import re, struct, json, math
from collections import defaultdict, Counter

def detect_vm_patterns(src):
    pats = {
        'dispatcher_while': bool(re.search(r'while\s+true\s+do.*?(?:if|elseif).*?==\s*\d+', src, re.S)),
        'opcode_table': bool(re.search(r'\b(?:op|opcode|inst|instruction|enum)\b', src, re.I)),
        'bytecode_string': bool(re.search(r'(?:\\x[0-9a-fA-F]{2}|\\\d{3}){32,}', src)),
        'vm_registers': bool(re.search(r'\b(?:stack|regs?|registers?|R\[\d+\]|S\[\w+\]|memory|constants|protos|instructions)\b', src, re.I)),
        'luavm51': bool(re.search(r'\x1bLua', src)),
        'luau_bytecode': bool(re.search(r'\b(?:Luau|LUAU)\b', src)),
        'state_machine': bool(re.search(r'\blocal\s+[A-Za-z_]\w*\s*=\s*\d+\s*;?\s*while\s+true\s+do', src)),
        'large_numeric_array': bool(re.search(r'\{\s*\d+\s*(?:,\s*\d+\s*){64,}\}', src)),
    }
    score = sum(1 for v in pats.values() if v)
    return {'is_vm_like': score >= 2, 'score': score, 'patterns': pats}

def extract_bytecode_blobs(src):
    blobs=[]
    for m in re.finditer(r'''(["'])([\\x0-9a-fA-F]{64,})\1''', src):
        body=m.group(2)
        try:
            b = bytes(int(x,16) for x in re.findall(r'\\x([0-9a-fA-F]{2})', body))
            if len(b)<32:
                b = bytes(int(x)%256 for x in re.findall(r'\\(\d{1,3})', body))
            if len(b)>=32: blobs.append({'kind':'escaped', 'len':len(b), 'hex':b[:64].hex()})
        except: pass
    for m in re.finditer(r'\{(\s*\d+\s*(?:,\s*\d+\s*){31,})\}', src):
        nums=[int(x) for x in re.findall(r'\d+', m.group(1))[:4096]]
        if nums and max(nums)<=255:
            b=bytes(nums)
            blobs.append({'kind':'byte_array','len':len(b),'hex':b[:64].hex()})
    return blobs[:10]

def lift_vm_heuristic(src):
    info = detect_vm_patterns(src)
    blobs = extract_bytecode_blobs(src)
    notes=[]
    out=[]
    out.append('-- LuauXom VM Analysis / Structural Lift')
    out.append(f"-- vm_like={info['is_vm_like']} score={info['score']}")
    for k,v in info['patterns'].items():
        if v: out.append(f'-- pattern: {k}')
    if blobs:
        out.append(f'-- bytecode/serialized blobs detected: {len(blobs)}')
        for i,bl in enumerate(blobs):
            out.append(f'-- blob[{i}] kind={bl["kind"]} len={bl["len"]} head={bl["hex"][:48]}')

    # Dispatch extraction
    all_cases=[]
    for db in re.finditer(r'(?ms)\bwhile\s+true\s+do\b(.*?)(?:\bend\s*;\s*end\b|\bend\s*end\b|\bend\b)', src):
        body=db.group(1)
        cases=list(re.finditer(r'(?:if|elseif)\s+([A-Za-z_][\w\[\]\.\(\),\s]*)\s*==\s*(-?\d+)\s+then', body))
        for c in cases[:80]:
            reg=c.group(1).strip(); op=c.group(2)
            tail=body[c.end():c.end()+220]
            hint=re.sub(r'\s+',' ', tail).strip()[:140]
            all_cases.append((reg,op,hint))
    if all_cases:
        out.append(f'-- dispatch cases extracted: {len(all_cases)}')
        for reg,op,hint in all_cases[:60]:
            out.append(f'--   case {reg} == {op}: {hint}')
        notes.append('dispatch-cases-extracted')

    # Constant pools
    pools=re.findall(r'\{(?:\s*(?:nil|true|false|-?\d+(?:\.\d+)?|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')\s*,?){8,}\s*\}', src)
    if pools:
        out.append(f'-- constant pools found: {len(pools)}')
        for pi,p in enumerate(pools[:5]):
            out.append(f'--   pool[{pi}] size~{p.count(",")+1}: {p[:160]}...')
        notes.append('constant-pools-found')

    # VM identifiers
    regs=re.findall(r'\b(?:stack|regs?|registers?|memory|constants|protos?|instructions?|opcodes?)\b', src, re.I)
    if regs:
        top=Counter([r.lower() for r in regs]).most_common(10)
        out.append('-- vm identifiers: ' + ', '.join(f'{k}:{v}' for k,v in top))

    # Pseudo IR
    if all_cases:
        out.append('-- Pseudo-IR (heuristic, structural):')
        for reg,op,hint in all_cases[:40]:
            ops=[]
            if 'return' in hint: ops.append('RET')
            if any(x in hint for x in ['+','-','*','/','%']): ops.append('ARITH')
            if '(' in hint and ')' in hint: ops.append('CALL')
            if 'if ' in hint: ops.append('BRANCH')
            if '[' in hint and ']=' in hint.replace('==',''): ops.append('STORE/LOAD')
            if 'string.char' in hint or 'table.concat' in hint: ops.append('DECODE')
            if not ops: ops.append('OP')
            out.append(f'--   [{op}] {"+".join(ops)} :: {hint}')
        notes.append('pseudo-ir-generated')

    # Environment/upvalue tracing hints
    env_refs=re.findall(r'\b(getfenv|setfenv|getgenv|getrenv|debug\.getupvalue|debug\.setupvalue|debug\.getinfo)\b', src)
    if env_refs:
        out.append('-- env/upvalue refs: ' + ', '.join(sorted(set(env_refs))[:20]))
        notes.append('env-traced')

    return '\n'.join(out), {'vm':info,'blobs':blobs,'notes':notes,'dispatch_cases':len(all_cases),'pools':len(pools)}
