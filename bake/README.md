# Baking a project's materials

Ours, not upstream's. Projects keep their graphs in their own repo and call:

```
python <this checkout>/bake/bake.py <materials_dir> <out_dir> [name ...]
```

Each `<materials_dir>/<name>/<name>.ptex` becomes `<out_dir>/<name>/{albedo,normal,orm}.webp` (2048, lossless).
The export runs on a desktop that is never shown.

A shader node can name `.glsl` files, relative to the graph, in `glsl_code` (the node's body) and
`glsl_global` (a list of shared functions). Those keys are ours: the node is empty if the graph is opened in
Material Maker's editor.

Needs Python 3 with Pillow, Godot 4.6 or newer (`GODOT_CMD`, or `godot` on PATH), and this checkout opened
once in Godot so its import cache exists.

Tests: `python -m unittest discover bake/test`.
