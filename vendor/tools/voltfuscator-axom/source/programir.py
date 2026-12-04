import hashlib
import json
from luaast import emit
from encryptedpool2 import decodepools
from programdecode import extractprograms

def jsonvalue(value):
    if isinstance(value, bytes):
        return {'encoding': 'hex', 'data': value.hex(), 'byte_length': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
    if isinstance(value, dict):
        return {str(k): jsonvalue(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonvalue(v) for v in value]
    return value

def callbackir(program):
    calls = []
    for block in program['decoded_blocks']:
        op = block['instructions'][0]['opcode']
        manifest = program['callback_manifest'].get(op)
        if manifest is None:
            continue
        for slot, indices in manifest['slots'].items():
            if not indices:
                kind = 'entry_record'
                values = block['word_values'][:4]
            elif indices[0] == -1:
                kind = 'dynamic_word_request'
                values = None
            elif all((0 <= i <= len(block['instructions']) * 4 and i % 4 != 1 for i in indices)):
                kind = 'fixed_word_request'
                values = [op if i == 0 else block['word_values'][i - 1] for i in indices]
            else:
                kind = 'unresolved_word_request'
                values = None
            calls.append({'block_pc': block['pc'], 'opcode': op, 'slot': slot, 'kind': kind, 'word_indices': indices, 'normalized_values': values, 'biases': {k: v for k, v in manifest.items() if k != 'slots'}, 'semantics': 'normalized wire values only; handler effects and constant values unresolved'})
    return calls

def runnative(tree, output):
    pools = decodepools(tree)
    (output / 'decrypted_wrapper.lua').write_text('-- Analysis wrapper, NOT recovered original source. Do not execute untrusted input.\n' + emit(tree))
    programs, errors = extractprograms(tree)
    for p in programs:
        p['callback_requests'] = callbackir(p)
        p['reconstruction'] = {'status': 'unresolved', 'executable_source': None, 'reason': 'constant values, full successor semantics and fused handler effects are not verified'}
    report = {'schema': 'voltfuscator.program-ir.v1', 'status': 'partial' if programs else 'unsupported_program_layout', 'sample_lua_executed': False, 'original_source_recovered': False, 'validation': 'container and callback rolling checksums; bounded structural decoding, not runtime equivalence', 'record_semantics': 'serialized records, including possible fused-handler data; NOT source instruction count', 'pool_count': len(pools['pools']), 'authenticated_calls_decoded': pools['calls_decoded'], 'pool_discovery_errors': pools['discovery_errors'], 'pool_call_errors': pools['failed_calls'], 'extraction_errors': errors, 'program_count': len(programs), 'serialized_block_count': sum((len(p['prototype']['blocks']) for p in programs)), 'decoded_block_count': sum((len(p['decoded_blocks']) for p in programs)), 'decoded_record_count': sum((len(b['instructions']) for p in programs for b in p['decoded_blocks'])), 'unresolved_edge_count': sum((len(p['unresolved_edges']) for p in programs)), 'callback_opcode_count': sum((len(p['callback_manifest']) for p in programs)), 'programs': programs, 'limitations': ['Unrecognized program layouts are retained in the analysis wrapper.', 'Constant ciphertexts and encoded references are preserved, not guessed.', 'Second successor targets require semantic lifting.', 'Non-entry records may be fused data; no independent execution is asserted.', 'No executable original-program reconstruction or equivalence verification.']}
    (output / 'program.ir.json').write_text(json.dumps(jsonvalue(report), indent=2, allow_nan=False) + '\n')
    lines = ['; PARTIAL SERIALIZED PROGRAM LISTING — NOT executable Lua', '; Record counts include possible fused-handler data; constants remain encrypted.']
    for n, p in enumerate(programs):
        lines.append(f"program {n}: {len(p['decoded_blocks'])}/{len(p['prototype']['blocks'])} blocks decoded")
        for b in p['decoded_blocks']:
            lines.append(f"  block {b['pc']} key={b['key']}")
            for i, r in enumerate(b['instructions']):
                ops = ', '.join((str(x['value']) for x in r['operands']))
                lines.append(f"    {r['pc']:6} op={r['opcode']:3} ({ops})" + (' ; dispatch entry' if i == 0 else ' ; record/data, execution unresolved'))
        lines.append('  unresolved block PCs: ' + str(p['undecoded_block_pcs']))
    if not programs:
        lines.append('; Program layout not recognized; see decrypted_wrapper.lua for preserved data.')
    (output / 'program.disasm.txt').write_text('\n'.join(lines) + '\n')
    return {k: v for k, v in report.items() if k != 'programs'}
