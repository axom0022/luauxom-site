# LuauXom VM lifter registry - extensible per-family semantic hints/validators
import re

FAMILIES = {
    'luraph': {
        'detect': [r'LPH!', r'luraph', r'\bLPH_'],
        'hints': ['Luraph VM often uses opaque predicates, state dispatch, encrypted constants, and custom bytecode blobs.'],
        'recover': ['constant pool extraction','dispatch case extraction','dynamic loadstring capture','script-key bootstrapper replay']
    },
    'moonsec': {
        'detect': [r'MoonSec', r'moonsec', r'\bMS_'],
        'hints': ['MoonSec V2/V3 uses VM dispatch and serialized bytecode; V3 tail patterns vary.'],
        'recover': ['dispatch extraction','bytecode blob detection','dynamic hook capture']
    },
    'prometheus': {
        'detect': [r'Prometheus', r'prometheus'],
        'hints': ['Prometheus uses AST transforms, string encoding, control flow, and VM modes.'],
        'recover': ['string decode','control-flow deflatten','family engine']
    },
    'ironbrew': {
        'detect': [r'IronBrew', r'IB2', r'ironbrew'],
        'hints': ['IronBrew uses Luau/Lua VM virtualization with opcode handlers and constant pools.'],
        'recover': ['VM handler extraction','constant pool','family engine']
    },
    'psu': {
        'detect': [r'PSU', r'Obfuscator\.io'],
        'hints': ['PSU uses deserialization and VM execution.'],
        'recover': ['bytecode lift','family engine']
    },
    'vmprotect_like': {
        'detect': [r'while\s+true\s+do.*(?:if|elseif)\s+\w+\s*==\s*\d+', r'\bstack\b.*\bopcode\b'],
        'hints': ['Generic VM dispatcher detected. Requires handler semantic mapping and trace validation.'],
        'recover': ['dispatch graph','pseudo-IR','dynamic trace','handler clustering']
    }
}

def detect_families(src):
    found=[]
    for name, spec in FAMILIES.items():
        for pat in spec['detect']:
            try:
                if re.search(pat, src, re.I|re.S):
                    found.append(name); break
            except re.error:
                pass
    return found

def family_report(src):
    fams = detect_families(src)
    lines=[]
    for f in fams:
        spec=FAMILIES[f]
        lines.append(f'-- family: {f}')
        for h in spec['hints']: lines.append(f'--   hint: {h}')
        lines.append(f'--   recovery: {", ".join(spec["recover"])}')
    return fams, '\n'.join(lines)
