import os
import sys
import unittest
import base64

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
import deobf
import lxrt
import lxdecode
import lxvm


class GenericDeobfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not lxrt.find_luau():
            raise unittest.SkipTest('Luau runtime is unavailable')

    def test_static_decoding_passes(self):
        source = 'local a="\\104\\105"; local b="VGhpcyBpcyBhIHRlc3Qgb2YgYmFzZTY0IQ=="; print(a .. b)'
        out, rep = deobf.deobfuscate(source, {
            'dynamic': False, 'runtime': False, 'differential': False,
            'beautify': False, 'strip_comments': False,
        })
        names = {p['name'] for p in rep['passes']}
        self.assertIn('decode_string_escapes', names)
        self.assertIn('decode_base64', names)
        self.assertIn('hi', out)
        self.assertIn('This is a test', out)

    def test_lexical_passes_preserve_literals_comments_and_shadowed_names(self):
        src = 'local s="1 + 2"; -- 3 + 4\nlocal x=1+2; local shadow=6; local function f(a,shadow) return shadow end; return shadow'
        folded, _ = deobf.fold_literal_arithmetic(src)
        self.assertIn('"1 + 2"', folded)
        self.assertIn('-- 3 + 4', folded)
        self.assertIn('x=3', folded)
        propagated, changes = deobf.constant_propagation(src)
        self.assertEqual(changes, 0)
        self.assertIn('return shadow', propagated)
        escaped = 'local s="\\110"; local raw=[[\\110]]; -- "\\110"' + chr(10) + 'return s,raw'
        decoded, _ = deobf.decode_string_escapes_pass(escaped)
        self.assertIn('"n"', decoded)
        self.assertIn('[[\\110]]', decoded)
        self.assertIn('-- "\\110"', decoded)

    def test_chained_base64_xor_source_decode(self):
        plaintext = 'local x=1; print(x)'
        xored = bytes(ord(ch) ^ 9 for ch in plaintext)
        encoded = base64.b64encode(xored).decode('ascii')
        method, decoded = lxdecode.best_text(encoded)
        self.assertIn('>xor:9', method)
        self.assertEqual(decoded, plaintext)

    def test_runtime_capture_and_promotion(self):
        source = 'local f=loadstring("print(\\\'recovered\\\')"); f()'
        captured = lxrt.capture_payloads(source, timeout=5)
        self.assertTrue(captured)
        self.assertIn('print', captured[0])
        out, rep = deobf.deobfuscate(source, {
            'dynamic': False, 'runtime': True, 'runtime_timeout': 5,
            'differential': False, 'beautify': False,
        })
        self.assertIn('runtime_payload_recovery', [p['name'] for p in rep['passes']])
        self.assertIn('recovered', out)

    def test_recursive_loader_layers_recover_leaf(self):
        source = 'local nested="local f=loadstring(\\\"print(\\\\\\\'leaf\\\\\\\')\\\"); f()"; local g=loadstring(nested)'
        payloads = lxrt.capture_payload_tree(source, timeout=5)
        self.assertEqual(max(p['depth'] for p in payloads), 2)
        out, rep = deobf.deobfuscate(source, {
            'dynamic': False, 'runtime': True, 'runtime_timeout': 5,
            'differential': False, 'beautify': False,
        })
        self.assertEqual(rep['runtime'].get('depth'), 2)
        self.assertIn("print('leaf')", out)

    def test_memory_guard_is_reported_without_killing_worker(self):
        rep = lxrt.run_dynamic('return string.rep("x", 1000000000)', timeout=5)
        self.assertTrue(rep['ran'])
        self.assertFalse(rep['ok'])
        self.assertEqual(rep.get('failure_class'), 'resource_limit')
        self.assertIn('cap exceeded', rep['err'])
        unpack = lxrt.run_dynamic('return string.unpack("c1000001", "x")', timeout=5)
        self.assertFalse(unpack['ok'])
        self.assertEqual(unpack.get('failure_class'), 'resource_limit')

    def test_unknown_global_diagnostic_preserves_nil_semantics(self):
        rep = lxrt.run_dynamic('return MissingRuntimeThing.value', timeout=5,
                               trace_unknown='names')
        self.assertTrue(rep['ran'])
        self.assertFalse(rep['ok'])
        self.assertIn('MissingRuntimeThing', rep['missing_globals'])

    def test_roblox_service_and_attribute_surface(self):
        source = 'local p=game:GetService("Players"); p:SetAttribute("x",7); print(p:GetAttribute("x"))'
        rep = lxrt.run_dynamic(source, timeout=5)
        self.assertTrue(rep['ok'], msg=rep.get('err'))
        self.assertEqual(rep['prints'], ['7'])
        missing = lxrt.run_dynamic('game:GetService("Players"):GetAttribute("missing")', timeout=5)
        self.assertIn('game.service:Players.missing', missing.get('missing_attributes', []))

    def test_generic_proto_lift_recovers_compact_vm_samples(self):
        samples = '/home/user/luauxom-site/dist/samples'
        cases = {
            'ironbrew2__004b0fc2847ecaca.lua': ('ChillzAntiSkid123', '__player["Kick"](__player'),
            'ironbrew2__00917ac838264567.lua': ('https://raw.githubusercontent.com/shakar60/fearless/main/lock', 'loadstring(game:HttpGet'),
            'prometheus__a3437f4f1d903603.lua': ('Hello, World!', 'print('),
            'prometheus__0cb3db9bc3fa57f1.lua': ('Username = "Barney_official8"', 'game:HttpGet('),
            'luaobfuscator__109c06072975ee4e.lua': ('print(hello)',),
        }
        for name, needles in cases.items():
            with self.subTest(sample=name):
                with open(os.path.join(samples, name), encoding='utf-8', errors='replace') as fh:
                    source = fh.read()
                output, report = lxvm.recover_vm(source)
                self.assertTrue(output, msg=report)
                for needle in needles:
                    self.assertIn(needle, output)
                self.assertNotIn('while true do', output)
                self.assertIn('source-lift', report['stages'])
                if name == 'prometheus__0cb3db9bc3fa57f1.lua':
                    self.assertTrue(report['probe']['runtime_match'])
                if name == 'prometheus__a3437f4f1d903603.lua' or name == 'luaobfuscator__109c06072975ee4e.lua':
                    original_run = lxrt.run_dynamic(source, timeout=8)
                    lifted_run = lxrt.run_dynamic(output, timeout=8)
                    self.assertEqual(original_run.get('prints'), lifted_run.get('prints'))

    def test_dynamic_opcode_effect_probe_is_bounded_and_observes_handlers(self):
        sample = '/home/user/luauxom-site/dist/samples/luaobfuscator__11834bb7d7a5c661.lua'
        with open(sample, encoding='utf-8', errors='replace') as fh:
            source = fh.read()
        tree = lxvm.trace_nested_prototype(source, timeout=8)
        self.assertTrue(tree.get('ok'), msg=tree)
        self.assertEqual(tree.get('instruction_total'), 45)
        probe = lxvm.probe_vm_opcode_effects(source, max_opcode=39, timeout=8)
        self.assertTrue(probe.get('ok'), msg=probe)
        self.assertEqual(probe.get('probed'), 40)
        # In this VM, op 5 stores its immediate operand in the selected register;
        # op 37 is a terminating instruction. These are observed, not assumed.
        self.assertIn(['1', 'number', '2'], probe['effects']['5']['writes'])
        self.assertTrue(probe['effects']['37']['ok'])
        lifted, analysis = lxvm.recover_vm(source)
        self.assertIsNone(lifted)  # mapping opcodes is not falsely counted as source recovery
        self.assertIn('runtime-prototype-tree', analysis['stages'])
        self.assertIn('dynamic-opcode-effect-probe', analysis['stages'])

    def test_live_samples_that_now_run(self):
        samples = os.path.join('/home/user/luauxom-site/dist/samples')
        cases = {
            'prometheus__a3437f4f1d903603.lua': 'Hello, World!',
            'psu__039e306e8b642629.lua': None,
            'ironbrew2__004b0fc2847ecaca.lua': None,
            'boronide__0031e3dfa2d8c61e.lua': None,
        }
        for name, expected_print in cases.items():
            with self.subTest(sample=name):
                with open(os.path.join(samples, name), encoding='utf-8', errors='replace') as fh:
                    source = fh.read()
                rep = lxrt.run_dynamic(source, timeout=10)
                self.assertTrue(rep['ran'])
                self.assertTrue(rep['ok'], msg=rep.get('err'))
                if expected_print:
                    self.assertIn(expected_print, '\n'.join(rep['prints']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
