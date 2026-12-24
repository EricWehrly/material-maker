"""python -m unittest discover bake/test (no GPU needed)"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bake  # noqa: E402
from hidden_desktop import TIMED_OUT, run_hidden  # noqa: E402


def noisy_map(path):
    Image.effect_noise((16, 16), 64).convert('RGB').save(path)


class WorkDirTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)


class BuildGraphTest(WorkDirTest):
    def test_reads_the_named_glsl_files_into_the_shader_node(self):
        (self.work / 'shared.glsl').write_text('float shared_fn();\n')
        (self.work / 'body.glsl').write_text('vec4 body;\n')
        model = {'glsl_code': 'body.glsl', 'glsl_global': ['shared.glsl']}
        graph = self.work / 'graph.ptex'
        graph.write_text(json.dumps({'nodes': [{'shader_model': model}, {}]}))

        built = bake.build_graph(graph)['nodes'][0]['shader_model']

        self.assertEqual(built, {'global': 'float shared_fn();\n', 'code': 'vec4 body;\n'})


class CheckExportTest(WorkDirTest):
    def export(self, names):
        for name in names:
            noisy_map(self.work / f'rug_{name}.png')

    def test_accepts_a_full_set(self):
        self.export(bake.EXPORTED_MAPS)
        bake.check_export(self.work, 'rug')

    def test_rejects_a_missing_map(self):
        self.export(bake.EXPORTED_MAPS[:-1])
        with self.assertRaisesRegex(bake.BakeError, 'not exported'):
            bake.check_export(self.work, 'rug')

    def test_rejects_a_blank_map(self):
        self.export(bake.EXPORTED_MAPS)
        Image.new('RGB', (16, 16), (128, 128, 255)).save(self.work / 'rug_normal.png')
        with self.assertRaisesRegex(bake.BakeError, 'blank'):
            bake.check_export(self.work, 'rug')


class PublishTest(WorkDirTest):
    def test_writes_the_maps_as_lossless_webp(self):
        for name in bake.EXPORTED_MAPS:
            noisy_map(self.work / f'rug_{name}.png')

        bake.publish(self.work, 'rug', self.work / 'out' / 'rug')

        for name in bake.EXPORTED_MAPS:
            with Image.open(self.work / f'rug_{name}.png') as baked, \
                    Image.open(self.work / 'out' / 'rug' / f'{name}.webp') as published:
                self.assertEqual(published.convert('RGB').tobytes(), baked.tobytes(), name)


class MaterialNamesTest(WorkDirTest):
    def test_lists_folders_that_hold_a_graph(self):
        for folder, file in (('rug', 'rug.ptex'), ('shared', 'noise.glsl')):
            (self.work / folder).mkdir()
            (self.work / folder / file).write_text('')
        self.assertEqual(bake.material_names(self.work), ['rug'])


class FindGodotTest(unittest.TestCase):
    def test_takes_godot_cmd(self):
        self.assertTrue(bake.find_godot({'GODOT_CMD': sys.executable}))

    def test_says_what_to_set_when_missing(self):
        with self.assertRaisesRegex(bake.BakeError, 'GODOT_CMD'):
            bake.find_godot({'GODOT_CMD': 'no-such-godot'})


class RunHiddenTest(WorkDirTest):
    def run_python(self, code, timeout_s=30):
        log = self.work / 'run.log'
        result = run_hidden([sys.executable, '-c', code], log, timeout_s)
        return result, log.read_text()

    def test_returns_the_exit_code_and_captures_output(self):
        result, output = self.run_python('import sys; print("baking"); sys.exit(3)')
        self.assertEqual(result, 3)
        self.assertIn('baking', output)

    def test_stops_a_program_that_outlives_the_timeout(self):
        result, _ = self.run_python('import time; time.sleep(60)', timeout_s=1)
        self.assertEqual(result, TIMED_OUT)


if __name__ == '__main__':
    unittest.main()
