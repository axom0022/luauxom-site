# LuauXom Luau bytecode structural lifter/disassembler (best-effort, real)
# Supports common Luau bytecode versions for structural recovery.
import struct, json

def read_varint(b, i):
    r=0; s=0
    while i < len(b):
        c=b[i]; i+=1
        r |= (c & 0x7F) << s
        if not (c & 0x80): break
        s+=7
        if s>35: break
    return r,i

def safe_str(b):
    return b.decode('utf-8', errors='replace')

def disassemble_luau(b):
    if len(b)<4: return None, 'too small'
    ver=b[0]
    if ver==0: return None, 'version 0'
    i=1
    # types/version strings in some versions
    typestring=''
    if ver >= 4:
        # Luau v4+: types version byte, then string table
        pass
    # String table
    try:
        str_count, i = read_varint(b,i)
    except Exception:
        return None, 'bad string count'
    strings=['']
    for _ in range(str_count):
        sl,i = read_varint(b,i)
        if i+sl > len(b): sl=max(0,len(b)-i)
        s=safe_str(b[i:i+sl]); i+=sl
        strings.append(s)
    # Proto table
    try:
        proto_count, i = read_varint(b,i)
    except Exception:
        proto_count=0
    protos=[]
    for pi in range(proto_count):
        if i>=len(b): break
        p={}
        p['maxstacksize']=b[i] if i<len(b) else 0; i+=1
        p['numparams']=b[i] if i<len(b) else 0; i+=1
        p['nups']=b[i] if i<len(b) else 0; i+=1
        p['is_vararg']=b[i] if i<len(b) else 0; i+=1
        if ver >= 4:
            p['flags']=b[i] if i<len(b) else 0; i+=1
            typesize,i = read_varint(b,i)
            i += min(typesize, max(0,len(b)-i))
        # code
        code_size,i = read_varint(b,i)
        code_start=i
        code_bytes=b[i:i+min(code_size*4, max(0,len(b)-i))]
        i += min(code_size*4, max(0,len(b)-i))
        p['code_size']=code_size
        p['code_bytes']=code_bytes
        # constants
        k_count,i = read_varint(b,i)
        consts=[]
        for _ in range(k_count):
            if i>=len(b): break
            kt=b[i]; i+=1
            if kt==0: consts.append(None)
            elif kt==1: consts.append(bool(b[i]) if i<len(b) else False); i+=1
            elif kt==2:
                if i+4<=len(b): consts.append(struct.unpack_from('<I',b,i)[0]); i+=4
                else: i=len(b)
            elif kt==3:
                if i+8<=len(b): consts.append(struct.unpack_from('<d',b,i)[0]); i+=8
                else: i=len(b)
            elif kt==4:
                sid,i = read_varint(b,i)
                consts.append(strings[sid] if sid < len(strings) else f'<s{sid}>')
            elif kt==5: consts.append('import')
            elif kt==6:
                # table
                keys,i = read_varint(b,i)
                for _ in range(keys):
                    kid,i = read_varint(b,i)
                consts.append({'table_keys':keys})
            elif kt==7:
                cid,i = read_varint(b,i)
                consts.append({'closure':cid})
            else:
                consts.append(f'<k{kt}>')
        p['constants']=consts
        # protos
        p_count,i = read_varint(b,i)
        p_protos=[]
        for _ in range(p_count):
            pid,i = read_varint(b,i)
            p_protos.append(pid)
        p['protos']=p_protos
        # line info/debug
        line_defined,i = read_varint(b,i)
        proto_name_sid,i = read_varint(b,i)
        p['line_defined']=line_defined
        p['name']=strings[proto_name_sid] if proto_name_sid < len(strings) else ''
        # lineinfo
        if b[i-0:i] is not None and i < len(b):
            has_lineinfo=b[i]; i+=1
            if has_lineinfo:
                # compressed line info - skip roughly
                # interval/log2
                pass
        # skip debug info best effort: we may desync on complex protos; keep structural
        protos.append(p)
    # main proto id
    main_id,i = read_varint(b,i) if i < len(b) else (0,i)
    return {'version':ver,'strings':strings[:500],'protos':protos,'main':main_id}, None

def lift_luau_to_pseudolua(b):
    info,err = disassemble_luau(b)
    if not info: return None, err
    lines=[]
    lines.append(f'-- LuauXom Luau bytecode structural lift (version={info["version"]})')
    lines.append(f'-- Main proto: p{info.get("main",0)}; protos={len(info.get("protos",[]))}; strings={len(info.get("strings",[]))}')
    lines.append('-- This is a structural recovery: constants, prototype layout, names, and string table. Full instruction-to-AST decompilation is partial.')
    # emit string table
    strs=[s for s in info.get('strings',[]) if isinstance(s,str) and s]
    if strs:
        lines.append('-- String table:')
        for si,s in enumerate(strs[:120]):
            ss=s.replace('\n','\\n').replace('\r','\\r')[:180]
            lines.append(f'-- [{si}] {ss!r}')
    # emit protos
    for idx,p in enumerate(info.get('protos',[])):
        name=p.get('name') or f'proto_{idx}'
        lines.append(f'\n-- Proto p{idx} name={name!r} params={p.get("numparams")} vararg={p.get("is_vararg")} maxstack={p.get("maxstacksize")} nups={p.get("nups")} code={p.get("code_size")}')
        consts=p.get('constants',[])
        if consts:
            lines.append('  -- constants:')
            for ci,c in enumerate(consts[:120]):
                if isinstance(c,str): cv=c.replace('\n','\\n')[:120]; lines.append(f'  --   K[{ci}] = {cv!r}')
                else: lines.append(f'  --   K[{ci}] = {c!r}')
        if p.get('protos'):
            lines.append(f'  -- child protos: {p.get("protos")}')
        # emit pseudo skeleton
        args=', '.join(f'a{i}' for i in range(p.get('numparams',0)))
        if p.get('is_vararg'): args = (args + ', ...').strip(', ')
        lines.append(f'local function {name.replace("-","_").replace(".","_")}({args})')
        # instruction disassembly
        code_bytes = p.get('code_bytes', b'')
        if code_bytes and len(code_bytes)>=4:
            try:
                from luau_opcodes import format_insn
                insns=[]
                for pc in range(len(code_bytes)//4):
                    insn=struct.unpack_from('<I', code_bytes, pc*4)[0]
                    insns.append(format_insn(pc, insn, info.get('strings',[]), consts))
                lines.append(f'  -- Disassembly ({len(insns)} instructions):')
                for ins in insns[:200]:
                    lines.append('  -- ' + ins)
                if len(insns)>200: lines.append(f'  -- ... {len(insns)-200} more instructions')
            except Exception as e:
                lines.append(f'  -- disassembly error: {e}')
        else:
            lines.append('  -- [[LuauXom: no code bytes recovered for this proto]]')
        # constant hints
        for ci,c in enumerate(consts[:20]):
            if isinstance(c,str) and len(c)>0 and len(c)<120:
                safe=c.replace('\\','\\\\').replace('"','\\"').replace('\n','\\n')
                lines.append(f'  local _k{ci} = "{safe}"')
        lines.append('end')
    return '\n'.join(lines), None
