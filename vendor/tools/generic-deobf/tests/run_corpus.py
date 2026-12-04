#!/usr/bin/env python3
"""Run the repository's fixed 22-sample corpus and persist outputs + summary."""
import json
import os
import sys
import time
import subprocess

ROOT = '/home/user'
ENGINE = os.path.join(ROOT, 'tools/generic-deobf')
SAMPLES = os.path.join(ROOT, 'luauxom-site/dist/samples')
OUTDIR = os.path.join(ROOT, 'work/corpus/deobfuscated')
os.makedirs(OUTDIR, exist_ok=True)
sys.path.insert(0, ENGINE)
import deobf

names = sorted(n for n in os.listdir(SAMPLES) if n.endswith(('.lua', '.luau')))
names.insert(0, 'updateMapCenter.lua.txt')
results = []
for i, name in enumerate(names, 1):
    src_path = (os.path.join(ROOT, 'uploads/updateMapCenter.lua.txt')
                if name == 'updateMapCenter.lua.txt' else os.path.join(SAMPLES, name))
    with open(src_path, encoding='utf-8', errors='replace') as fh:
        source = fh.read()
    start = time.time()
    try:
        output, report = deobf.deobfuscate(source, {
            'dynamic': True,
            'runtime': True,
            'runtime_timeout': 8,
            'differential': True,
            'maximum': True,
            'beautify': True,
            'bridge': False,
        })
        out_path = os.path.join(OUTDIR, name)
        with open(out_path, 'w', encoding='utf-8', errors='replace') as fh:
            fh.write(output)
        try:
            parsed = subprocess.run(['/home/user/tools/tools/luau-compile', '--only-parse', out_path],
                                    capture_output=True, text=True, timeout=10)
            syntax_valid = parsed.returncode == 0
            syntax_error = (parsed.stderr or parsed.stdout or '')[:500]
        except Exception as exc:
            syntax_valid = False
            syntax_error = repr(exc)
        recovery_passes = {'runtime_payload_recovery', 'dynamic_payload_recovery', 'vm_devirtualize'}
        source_recovery_candidate = any(p.get('name') in recovery_passes for p in report.get('passes', []))
        item = {
            'sample': name,
            'input_bytes': len(source.encode('utf-8', errors='replace')),
            'output_bytes': len(output.encode('utf-8', errors='replace')),
            'output_path': os.path.relpath(out_path, ROOT),
            'syntax_valid': syntax_valid,
            'syntax_error': syntax_error,
            'source_recovery_candidate': source_recovery_candidate,
            'seconds': round(time.time() - start, 3),
            'signatures': report.get('signatures', []),
            'passes': report.get('passes', []),
            'runtime': report.get('runtime', {}),
            'constant_decode': report.get('constant_decode', {}),
            'vm_analysis': report.get('vm_analysis', {}),
            'confidence': report.get('confidence'),
            'notes': report.get('notes', []),
        }
        print('%02d/%02d %-48s %.2fs runtime=%s passes=%d' % (
            i, len(names), name, item['seconds'], item['runtime'].get('ok'), len(item['passes'])), flush=True)
    except Exception as exc:
        item = {'sample': name, 'seconds': round(time.time() - start, 3), 'error': repr(exc)}
        print('%02d/%02d %-48s ERROR %r' % (i, len(names), name, exc), flush=True)
    results.append(item)
    with open(os.path.join(ROOT, 'work/corpus/pipeline3.json'), 'w', encoding='utf-8') as fh:
        json.dump({'total': len(names), 'results': results}, fh, indent=2)
