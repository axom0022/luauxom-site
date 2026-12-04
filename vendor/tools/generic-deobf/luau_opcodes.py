import struct
# LuauXom - Luau opcode tables (common versions, best-effort)
# Based on public Luau bytecode spec patterns. Used for structural disassembly.

# Common Luau v3+ opcodes (simplified names; arg formats vary by version)
OPCODES_V3 = {
0:'NOP',1:'BREAK',2:'LOADNIL',3:'LOADB',4:'LOADN',5:'LOADK',6:'MOVE',7:'GETGLOBAL',8:'SETGLOBAL',
9:'GETUPVAL',10:'SETUPVAL',11:'CLOSEUPVALS',12:'GETIMPORT',13:'GETTABLE',14:'SETTABLE',15:'GETTABLEKS',16:'SETTABLEKS',
17:'GETTABLEN',18:'SETTABLEN',19:'NEWCLOSURE',20:'NAMECALL',21:'CALL',22:'RETURN',23:'JUMP',24:'JUMPBACK',
25:'JUMPIF',26:'JUMPIFNOT',27:'JUMPIFEQ',28:'JUMPIFLE',29:'JUMPIFLT',30:'JUMPIFNOTEQ',31:'JUMPIFNOTLE',32:'JUMPIFNOTLT',
33:'ADD',34:'SUB',35:'MUL',36:'DIV',37:'MOD',38:'POW',39:'ADDK',40:'SUBK',41:'MULK',42:'DIVK',43:'MODK',44:'POWK',
45:'AND',46:'OR',47:'ANDK',48:'ORK',49:'CONCAT',50:'NOT',51:'MINUS',52:'LENGTH',53:'NEWTABLE',54:'DUPTABLE',
55:'SETLIST',56:'FORNPREP',57:'FORNLOOP',58:'FORGLOOP',59:'FORGPREP_INEXT',60:'FASTCALL3',61:'FORGPREP_NEXT',62:'DEP_FORGLOOP_NEXT',
63:'GETVARARGS',64:'DUPCLOSURE',65:'PREPVARARGS',66:'LOADKX',67:'JUMPX',68:'FASTCALL',69:'COVERAGE',70:'CAPTURE',
71:'SUBRK',72:'DIVRK',73:'FASTCALL1',74:'FASTCALL2',75:'FASTCALL2K',76:'FORGPREP',77:'JUMPXEQKNIL',78:'JUMPXEQKB',
79:'JUMPXEQKN',80:'JUMPXEQKS',81:'IDIV',82:'IDIVK'
}

# Luau v4/v5 has similar core; differences exist but names are close for structural lift
OPCODES = OPCODES_V3.copy()
# Add some later opcodes seen in newer Luau
OPCODES.update({
83:'IDIV',84:'IDIVK',85:'NATIVECALL',86:'GETGLOBAL',87:'SETGLOBAL'
})

def opcode_name(op):
    return OPCODES.get(op, f'OP_{op}')

def decode_insn(insn):
    op = insn & 0xFF
    a = (insn >> 8) & 0xFF
    b = (insn >> 16) & 0xFF
    c = (insn >> 24) & 0xFF
    d = (insn >> 16) & 0xFFFF
    e = (insn >> 8) & 0xFFFFFF
    return op,a,b,c,d,e

def format_insn(pc, insn, strings=None, consts=None):
    strings=strings or []
    consts=consts or []
    op,a,b,c,d,e = decode_insn(insn)
    name=opcode_name(op)
    def ks(idx): 
        s=strings[idx] if idx < len(strings) else f'Kstr[{idx}]'
        s=s.replace('\n','\\n')
        return repr(s[:60])
    def kc(idx):
        if idx < len(consts): return repr(consts[idx])[:60]
        return f'K[{idx}]'
    # common formats
    if name in ('LOADK','GETIMPORT','DUPTABLE'):
        return f'{pc:04d} {name:<12} R{a}, K[{d}] ({kc(d)})'
    if name in ('LOADN',):
        return f'{pc:04d} {name:<12} R{a}, {struct.unpack("<h", struct.pack("<H", d))[0]}'
    if name in ('LOADB',):
        return f'{pc:04d} {name:<12} R{a}, {b}, c={c}'
    if name in ('MOVE','NOT','MINUS','LENGTH'):
        return f'{pc:04d} {name:<12} R{a}, R{b}'
    if name in ('GETGLOBAL','SETGLOBAL'):
        return f'{pc:04d} {name:<12} R{a}, {ks(b)}'
    if name in ('GETTABLE','SETTABLE'):
        return f'{pc:04d} {name:<12} R{a}, R{b}, R{c}'
    if name in ('GETTABLEKS','SETTABLEKS','NAMECALL'):
        return f'{pc:04d} {name:<12} R{a}, R{b}, {ks(c)}'
    if name in ('GETTABLEN','SETTABLEN'):
        return f'{pc:04d} {name:<12} R{a}, R{b}, {c+1}'
    if name in ('CALL',):
        return f'{pc:04d} {name:<12} R{a}, nargs={b-1 if b>0 else "var"}, nres={c-1 if c>0 else "var"}'
    if name in ('RETURN',):
        return f'{pc:04d} {name:<12} R{a}, n={b-1 if b>0 else "var"}'
    if name in ('JUMP','JUMPBACK'):
        off = struct.unpack('<i', struct.pack('<I', e<<8))[0]>>8
        return f'{pc:04d} {name:<12} -> {pc+1+off}'
    if name.startswith('JUMPIF'):
        off = struct.unpack('<h', struct.pack('<H', d))[0]
        return f'{pc:04d} {name:<12} R{a}, -> {pc+1+off}'
    if name in ('CONCAT',):
        return f'{pc:04d} {name:<12} R{a}, R{b}, R{c}'
    if name in ('NEWTABLE',):
        return f'{pc:04d} {name:<12} R{a}, narray={b}, nhash={c}'
    if name in ('NEWCLOSURE','DUPCLOSURE'):
        return f'{pc:04d} {name:<12} R{a}, P[{d}]'
    if name in ('FORNPREP','FORNLOOP'):
        off = struct.unpack('<h', struct.pack('<H', d))[0]
        return f'{pc:04d} {name:<12} R{a}, -> {pc+1+off}'
    if name in ('GETVARARGS',):
        return f'{pc:04d} {name:<12} R{a}, n={b-1 if b>0 else "var"}'
    return f'{pc:04d} {name:<12} A={a} B={b} C={c} D={d}'
