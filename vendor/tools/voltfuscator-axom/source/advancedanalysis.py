import hashlib
import json
from pathlib import Path as path2
from luaast import parser2, binder2, emit
from staticpasses import passes2
from handlerir import opcodecatalog, dotgraph
from payloadlayers import extractdirectories
from voltfuscatordeobfuscate import lualiteral

def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + '\n')

def runadvanced(output):
    output = path2(output)
    tree = parser2((output / 'decoded_vm.lua').read_text()).parse()
    passes = passes2(tree)
    tree = passes.run(tree)
    binder2().block(tree)
    source = '-- Optimized interpreter wrapper. NOT recovered original-program source.\n-- Standard built-in library semantics assumed. Do not execute untrusted artifacts.\n' + emit(tree)
    parser2(source).parse()
    (output / 'optimized_vm.lua').write_text(source)
    catalog = opcodecatalog(tree)
    index = []
    handlercount = 0
    blockcount = 0
    for vm in catalog:
        folder = output / 'handlers' / ('vm_' + str(vm['id']))
        folder.mkdir(parents=True, exist_ok=True)
        records = []
        for handler in vm['handlers']:
            opcode = handler['opcode']
            stem = 'op_' + str(opcode)
            header = f"-- Recovered interpreter handler candidate: selector {vm['selector']} == {opcode}\n-- Context-dependent fragment, NOT a standalone recovered user program.\n"
            (folder / (stem + '.lua')).write_text(header + emit(handler['body']))
            dump(folder / (stem + '.ir.json'), handler['cfg'])
            (folder / (stem + '.dot')).write_text(dotgraph(handler['cfg'], f"VM {vm['id']} handler {opcode}"))
            cfg = handler['cfg']
            handlercount += 1
            blockcount += len(cfg['blocks'])
            records.append({'opcode': opcode, 'source': str((folder / (stem + '.lua')).relative_to(output)), 'ir': str((folder / (stem + '.ir.json')).relative_to(output)), 'dot': str((folder / (stem + '.dot')).relative_to(output)), 'basic_blocks': len(cfg['blocks']), 'expression_effect_counts': handler['expression_effect_counts'], 'vm_semantic_name': None, 'program_instruction_instances_decoded': 0})
        index.append({'id': vm['id'], 'selector': vm['selector'], 'selector_binding': vm['selector_binding'], 'handlers': records, 'scope': 'source-level interpreter-dispatch candidates; numeric arms are not a decoded program', 'semantic_opcode_names_assigned': False})
    dump(output / 'handler_catalog.json', index)
    directories = extractdirectories(tree)
    directoryindex = []
    entrycount = 0
    for i, directory in enumerate(directories):
        folder = output / 'payload_directories' / ('directory_' + str(i))
        folder.mkdir(parents=True, exist_ok=True)
        records = []
        for j, entry in enumerate(directory['entries']):
            filename = folder / (str(j) + '.bin')
            filename.write_bytes(entry['bytes'])
            entrycount += 1
            records.append({k: v for k, v in entry.items() if k != 'bytes'} | {'file': str(filename.relative_to(output)), 'sha256': hashlib.sha256(entry['bytes']).hexdigest(), 'lua': lualiteral(entry['bytes'])})
        directoryindex.append({k: v for k, v in directory.items() if k != 'entries'} | {'entries': records})
    dump(output / 'payload_directories.json', directoryindex)
    dot = ['digraph dispatchers {']
    for dispatcher in passes.dispatchers:
        i = dispatcher['id']
        dot.append(f'''  subgraph cluster_{i} {{ label="{dispatcher['selector']}: {dispatcher['status']}";''')
        for state in dispatcher['path']:
            dot.append(f'    d{i}_{int(state)} [label="{int(state)}"];')
        for a, b in dispatcher['edges']:
            dot.append(f'    d{i}_{int(a)} -> d{i}_{int(b)};')
        dot.append('  }')
    dot.append('}')
    (output / 'dispatcher_cfg.dot').write_text('\n'.join(dot) + '\n')
    report = {'schema': 'voltfuscator.advanced-report.v1', 'status': 'partial_devirtualization_analysis', 'original_source_recovered': False, 'program_bytecode_decoded': False, 'program_instruction_instances_decoded': 0, 'sample_lua_executed': False, 'generated_source_reparsed': True, 'stats': dict(passes.stats), 'dispatcher_paths': passes.dispatchers, 'vm_dispatch_candidates': len(index), 'handler_candidates_lifted': handlercount, 'handler_basic_blocks': blockcount, 'literal_directories_decoded': len(directories), 'literal_directory_entries': entrycount, 'assumptions': passes.model.assumptions, 'capture_avoiding_local_renames': passes.renames, 'implemented': ['lexically bound AST parsing', 'scalar constant propagation and folding', 'immutable local-alias propagation', 'bounded proven dispatcher-path deflattening', 'constant conditional simplification', 'interpreter dispatch-arm extraction', 'handler-source CFG IR lifting', 'dominators and exit-conditioned postdominators', 'natural-loop discovery', 'binding-level liveness analysis', 'validated length-prefixed literal-directory decoding'], 'unresolved': ['The protected program instruction/prototype stream is not deserialized.', 'Runtime data-dependent payload decryption and lazy instruction decoding are not fully reconstructed.', 'Delegate/microcode callbacks in v8.1 are not semantically lifted from their encrypted payloads.', 'No verified mapping from serialized instruction operands to recovered handler semantics.', 'No original-program Lua/Luau reconstruction; handler IR is not program IR.'], 'full_devirtualizer_complete': False}
    from programir import runnative
    native = runnative(tree, output)
    report['native_program_decode'] = native
    report['program_bytecode_partially_decoded'] = native['program_count'] > 0
    report['serialized_program_records_decoded'] = native['decoded_record_count']
    report['implemented'] += ['authenticated literal-ticket pool decoding', 'recognized encrypted prototype deserialization', 'partial keyed instruction-block decoding', 'callback manifest and fixed-word request IR export']
    report['unresolved'][0] = 'Program stream decoding supports two sample layouts; four remain unrecognized.'
    dump(output / 'advanced_report.json', report)
    return report
