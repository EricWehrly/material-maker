"""Bakes a project's Material Maker graphs into lossless WebP texture sets, without opening a window.

    python bake/bake.py <materials_dir> <out_dir> [name ...]

Each <materials_dir>/<name>/<name>.ptex becomes <out_dir>/<name>/{albedo,normal,orm}.webp.

Env: GODOT_CMD  Godot 4.6+ binary (default: godot on PATH)
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageStat

from hidden_desktop import TIMED_OUT, run_hidden

MM_PATH = Path(__file__).resolve().parents[1]
SIZE = 2048
EXPORT_TARGET = 'Godot/Godot 4 Standard'
EXPORTED_MAPS = ('albedo', 'normal', 'orm')
TIMEOUT_S = 600
# A map whose every channel varies less than this came out blank
FLAT_STDDEV = 0.5


class BakeError(Exception):
    pass


def build_graph(graph_path):
    """The graph with each shader node's `glsl_global` and `glsl_code` files read into it.

    Those two keys are ours: they keep shader code in .glsl files, named relative to the graph.
    """
    graph = json.loads(graph_path.read_text(encoding='utf-8'))
    for node in graph['nodes']:
        model = node.get('shader_model', {})
        if 'glsl_code' in model:
            folder = graph_path.parent
            model['global'] = ''.join((folder / name).read_text(encoding='utf-8')
                                      for name in model.pop('glsl_global', []))
            model['code'] = (folder / model.pop('glsl_code')).read_text(encoding='utf-8')
    return graph


def find_godot(env):
    godot = shutil.which(env.get('GODOT_CMD') or 'godot')
    if not godot:
        raise BakeError('Godot not found: set GODOT_CMD to the binary')
    return godot


def check_export(bake_dir, name):
    """An export can report success while skipping a map or writing a blank one."""
    for map_name in EXPORTED_MAPS:
        path = bake_dir / f'{name}_{map_name}.png'
        if not path.is_file():
            raise BakeError(f'{path.name} was not exported')
        with Image.open(path) as image:
            if all(deviation < FLAT_STDDEV for deviation in ImageStat.Stat(image.convert('RGB')).stddev):
                raise BakeError(f'{path.name} is blank')


def export(graph_path, bake_dir, godot):
    log = bake_dir / 'export.log'
    # No --headless: the export needs a real rendering device and otherwise never finishes
    code = run_hidden([godot, '--path', MM_PATH.as_posix(), '--', '--export-material', '-t', EXPORT_TARGET,
                       '-o', bake_dir.as_posix(), '--size', str(SIZE), graph_path.as_posix()], log, TIMEOUT_S)
    try:
        if code == TIMED_OUT:
            raise BakeError(f'export still running after {TIMEOUT_S} s')
        # The exit code is not checked: Godot can crash on exit after writing every map
        check_export(bake_dir, graph_path.stem)
    except BakeError as error:
        output = log.read_text(encoding='utf-8', errors='replace')
        raise BakeError(f'{error}\n--- Material Maker output ---\n{output[-4000:]}') from error


def publish(bake_dir, name, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    for map_name in EXPORTED_MAPS:
        with Image.open(bake_dir / f'{name}_{map_name}.png') as image:
            image.convert('RGB').save(out_dir / f'{map_name}.webp', lossless=True, method=6)


def bake(materials_dir, out_dir, name, env):
    graph_path = materials_dir / name / f'{name}.ptex'
    if not graph_path.is_file():
        raise BakeError(f'no graph at {graph_path}')
    godot = find_godot(env)
    with tempfile.TemporaryDirectory() as work:
        bake_dir = Path(work)
        filled = bake_dir / graph_path.name
        filled.write_text(json.dumps(build_graph(graph_path)), encoding='utf-8')
        export(filled, bake_dir, godot)
        publish(bake_dir, name, out_dir / name)
    return out_dir / name


def material_names(materials_dir):
    return sorted(graph.parent.name for graph in materials_dir.glob('*/*.ptex'))


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    materials_dir, out_dir = Path(argv[0]), Path(argv[1])
    try:
        names = argv[2:] or material_names(materials_dir)
        if not names:
            raise BakeError(f'no graphs under {materials_dir}')
        for name in names:
            print(f'baked to {bake(materials_dir, out_dir, name, os.environ)}')
    except BakeError as error:
        print(f'bake: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
