#!/usr/bin/env python3
"""Generates the engine variants of the AlphaClip master shaders (design section 8.3).

The master sources are the two GLSL ES 3.0 fragment shaders in this folder. The WebGL preview uses them as they
are. This script writes the variants for the engines whose shading language is not GLSL ES:

    python -I shaders/generate.py godot --out-dir <dir>         two .gdshader files (Godot Shading Language)
    python -I shaders/generate.py godot-header --out <file.h>   the same two texts as C++ string constants
                                                                (what the GDExtension compiles in)

Backends that do NOT exist yet: Unity (bindings/unity/.../YuvToRgb.shader and Edge.shader are still written by
hand and kept equal by core/tests/test_preview.py) and Cocos.

What the master sources may contain (the generator refuses anything else it would have to guess about):
  * `uniform <type> <name>;` at file level, one per line. A sampler line ends with `// filter: nearest` or
    `// filter: linear`: how the texture must be sampled (every texture is clamped to its edge, without mipmaps).
  * `in vec2 vUv;` and `out vec4 oColor;`, used ONLY inside main(). A helper function that needs the coordinate
    takes it as a parameter (Godot does not let a function other than the entry point see the built-in ones).
  * Functions and expressions of the common subset of GLSL ES 3.0 and the target languages: float / vec2 / vec3 /
    vec4, texture / textureLod, mix, clamp, min, max, step, pow, floor, dot, the ternary operator, if / else.
The variants are text transformations of these files, statement for statement: nothing is re-ordered or rewritten,
so the arithmetic of every variant is the master's arithmetic.
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# name -> (master file, Godot render modes). Both shaders write their result as it is: the blending with what is
# behind the picture is done later, by whoever draws the output texture.
SHADERS = {
    "alphaclip_yuv_to_rgba": ("alphaclip_yuv_to_rgba.frag.glsl", "blend_disabled, unshaded"),
    "alphaclip_edge": ("alphaclip_edge.frag.glsl", "blend_disabled, unshaded"),
}

UNIFORM_RE = re.compile(r"^uniform\s+(\w+)\s+(\w+)\s*;\s*(?://\s*(.*))?$")
FILTER_RE = re.compile(r"^filter:\s*(nearest|linear)\b")
FUNCTION_RE = re.compile(r"^(\w+)\s+(\w+)\s*\(([^)]*)\)\s*\{\s*$")


class MasterError(Exception):
    pass


def split_comment(line):
    """Returns (code, comment) of one line; the comment keeps its `//`. The masters have no block comments in code."""
    pos = line.find("//")
    return (line, "") if pos < 0 else (line[:pos], line[pos:])


def replace_identifier(code, name, replacement):
    return re.sub(r"(?<![\w.])" + re.escape(name) + r"\b", replacement, code)


def parse_master(path):
    """Returns {'uniforms': [(type, name, filter or None)], 'functions': [(name, [lines])]} in file order."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    uniforms, functions = [], []
    i, seen_in, seen_out = 0, False, False
    while i < len(lines):
        line = lines[i]
        code = split_comment(line)[0].strip()
        if not code or code.startswith("#version") or code.startswith("precision "):
            i += 1
            continue
        m = UNIFORM_RE.match(line.strip())
        if m:
            utype, name, note = m.group(1), m.group(2), m.group(3) or ""
            flt = None
            if utype.startswith("sampler"):
                if utype != "sampler2D":
                    raise MasterError(f"{path}:{i + 1}: only sampler2D is supported, found {utype}")
                fm = FILTER_RE.match(note)
                if not fm:
                    raise MasterError(f"{path}:{i + 1}: sampler {name} needs a `// filter: nearest|linear` note")
                flt = fm.group(1)
            uniforms.append((utype, name, flt))
            i += 1
            continue
        if code == "in vec2 vUv;":
            seen_in = True
            i += 1
            continue
        if code == "out vec4 oColor;":
            seen_out = True
            i += 1
            continue
        m = FUNCTION_RE.match(code)
        if m:
            depth, body = 0, []
            while i < len(lines):
                body.append(lines[i])
                c = split_comment(lines[i])[0]
                depth += c.count("{") - c.count("}")
                i += 1
                if depth == 0:
                    break
            if depth != 0:
                raise MasterError(f"{path}: function {m.group(2)} is not closed")
            functions.append((m.group(2), body))
            continue
        raise MasterError(f"{path}:{i + 1}: the generator does not know this file-level line: {line.strip()!r}")
    if not (seen_in and seen_out):
        raise MasterError(f"{path}: expected `in vec2 vUv;` and `out vec4 oColor;`")
    names = [name for name, _ in functions]
    if names.count("main") != 1 or names[-1] != "main":
        raise MasterError(f"{path}: main() must exist once and be the last function")
    for name, body in functions[:-1]:
        for line in body:
            code = split_comment(line)[0]
            if re.search(r"\bvUv\b|\boColor\b", code):
                raise MasterError(f"{path}: helper function {name}() uses vUv / oColor; pass the value as a parameter")
    return {"uniforms": uniforms, "functions": functions}


def godot_shader(name):
    """The Godot Shading Language text (a canvas_item shader) of one master shader."""
    master_file, render_modes = SHADERS[name]
    master = parse_master(os.path.join(HERE, master_file))
    out = [
        f"// GENERATED by shaders/generate.py from shaders/{master_file}: do not edit, change the master source.",
        "// The uniforms, the textures and the arithmetic are described there.",
        "shader_type canvas_item;",
        f"render_mode {render_modes};",
        "",
    ]
    for utype, uname, flt in master["uniforms"]:
        if flt:
            out.append(f"uniform {utype} {uname} : filter_{flt}, repeat_disable;")
        else:
            out.append(f"uniform {utype} {uname};")
    for fname, body in master["functions"]:
        out.append("")
        for n, line in enumerate(body):
            code, comment = split_comment(line)
            if fname == "main":
                if n == 0:
                    code = re.sub(r"\bvoid\s+main\s*\(\s*\)", "void fragment()", code)
                code = replace_identifier(code, "vUv", "UV")
                code = replace_identifier(code, "oColor", "COLOR")
            out.append((code + comment).rstrip())
    return "\n".join(out) + "\n"


def godot_header():
    parts = [
        "// GENERATED by shaders/generate.py (godot-header): do not edit.",
        "#pragma once",
        "",
        "namespace alphaclip_godot {",
        "",
    ]
    for name in SHADERS:
        text = godot_shader(name)
        if ')ACSHADER"' in text:
            raise MasterError("the shader text contains the raw-string delimiter")
        const = "k" + "".join(p.capitalize() for p in name.split("_")[1:]) + "Shader"
        parts.append(f'inline constexpr char {const}[] = R"ACSHADER({text})ACSHADER";')
        parts.append("")
    parts.append("}  // namespace alphaclip_godot")
    return "\n".join(parts) + "\n"


def write_if_changed(path, text, always=False):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    try:
        with open(path, encoding="utf-8", newline="") as f:
            if f.read() == text and not always:
                return False
    except OSError:
        pass
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return True


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="backend", required=True)
    g = sub.add_parser("godot", help="write the two .gdshader files")
    g.add_argument("--out-dir", required=True)
    h = sub.add_parser("godot-header", help="write the two Godot shaders as C++ string constants")
    h.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    try:
        if args.backend == "godot":
            for name in SHADERS:
                path = os.path.join(args.out_dir, name + ".gdshader")
                changed = write_if_changed(path, godot_shader(name))
                print(("wrote " if changed else "unchanged ") + path)
        else:
            changed = write_if_changed(args.out, godot_header(), always=True)
            print(("wrote " if changed else "unchanged ") + args.out)
    except MasterError as e:
        print("error: " + str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
