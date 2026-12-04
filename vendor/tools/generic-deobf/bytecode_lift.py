import struct, json, subprocess, os, tempfile, shutil

def is_lua51_bytecode(b):
    return len(b)>=4 and b[:4]==b'\x1bLua'

def is_luau_bytecode(b):
    # Luau bytecode starts with version byte, commonly 1-6+; also check common signatures
    if len(b)<2: return False
    v=b[0]
    if 1 <= v <= 6 and len(b)>8:
        # heuristic: luau bytecode often has string table etc; weak check
        return True
    return False

def decompile_lua51(b):
    work=tempfile.mkdtemp(prefix='luauxom-unluac-')
    try:
        inp=os.path.join(work,'in.luac')
        out=os.path.join(work,'out.lua')
        with open(inp,'wb') as f: f.write(b)
        unluac=None
        for c in ['/home/user/tools/memcpython/IronBrew2Deobfuscator/tools/unluac.jar','/home/user/tools/psu-memcpython/tools/unluac.jar','/home/user/tools/memcpython/hercules/src/tools/unluac.jar']:
            if os.path.exists(c): unluac=c; break
        if not unluac: return None, 'unluac.jar not found'
        r=subprocess.run(['java','-jar',unluac, inp], capture_output=True, text=True, timeout=30, cwd=work)
        o=(r.stdout or '').strip()
        if o and 'Exception' not in o[:200] and len(o)>10:
            return o, 'unluac'
        return None, (r.stderr or r.stdout or '')[:500]
    finally:
        shutil.rmtree(work, ignore_errors=True)

def disassemble_luau_bytecode(b):
    try:
        from luau_bc import lift_luau_to_pseudolua
        out, err = lift_luau_to_pseudolua(b)
        if out: return out, 'luau-structural-lift'
    except Exception as e:
        pass
    # fallback minimal
    try:
        ver=b[0] if b else 0
        lines=[f'-- LuauXom Luau Bytecode Disassembly (partial, version={ver}, size={len(b)})']
        strings=[]; cur=bytearray()
        for ch in b:
            if 32 <= ch < 127 or ch in (9,10,13): cur.append(ch)
            else:
                if len(cur)>=4: strings.append(cur.decode('latin1',errors='ignore'))
                cur=bytearray()
        if len(cur)>=4: strings.append(cur.decode('latin1',errors='ignore'))
        for s in strings[:80]: lines.append(f'--   {s[:160]!r}')
        return '\n'.join(lines), 'luau-disasm-partial'
    except Exception as e:
        return None, str(e)

def try_bytecode_lift(src_or_bytes):
    b = src_or_bytes if isinstance(src_or_bytes,(bytes,bytearray)) else src_or_bytes.encode('latin1',errors='ignore')
    # detect embedded \x1bLua
    idx=b.find(b'\x1bLua')
    if idx!=-1:
        chunk=b[idx:]
        out,eng=decompile_lua51(chunk)
        if out: return out, eng, {'type':'lua51'}
    # detect Luau version byte signature in raw binary
    if len(b)>8 and b[0] in (1,2,3,4,5,6) and b[1] == 0:
        out,eng=disassemble_luau_bytecode(b)
        if out: return out, eng, {'type':'luau'}
    return None, None, {}
