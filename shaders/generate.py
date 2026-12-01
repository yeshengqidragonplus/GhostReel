#!/usr/bin/env python3
"""Generates the engine variants of the AlphaClip master shaders (design section 8.3).

The master sources are the two GLSL ES 3.0 fragment shaders in this folder. The WebGL preview uses them as they
are. This script writes the variants for the engines whose shading language is not GLSL ES:

    python -I shaders/generate.py godot --out-dir <dir>         two .gdshader files (Godot Shading Language)
    python -I shaders/generate.py godot-header --out <file.h>   the same two texts as C++ string constants
                                                                (what the GDExtension compiles in)
    python -I shaders/generate.py cocos --out-dir <dir>         two .effect files (Cocos Creator 3.8); the copies in
                                                                bindings/cocos/project/assets/alphaclip/shaders are
                                                                committed (the editor needs them as assets) and
                                                                core/tests/test_cocos.py checks they are up to date

The backend that does NOT exist yet: Unity (bindings/unity/.../YuvToRgb.shader and Edge.shader are still written by
hand and kept equal by core/tests/test_preview.py).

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


# ---- Cocos Creator 3.8 ----------------------------------------------------------------------------------------------
#
# A Cocos .effect is YAML (the technique: render states and property defaults) plus GLSL programs. Its fragment
# program is the master's text with the differences the effect compiler demands, none of which touches the arithmetic:
#   * non-sampler uniforms live in ONE uniform block, ordered so that the std140 layout has no hidden padding (the
#     compiler refuses a block that has any). It also refuses vec3 members: a vec3 uniform is carried by a vec4
#     member `<name>V4`; the entry point starts with `vec3 <name> = <name>V4.xyz;` and the effect's property
#     `<name>` targets `<name>V4.xyz`, so the body and the binding keep using the master's name.
#   * the entry point is `vec4 frag ()` returning the colour: the master's main() body follows unchanged after
#     `vec2 vUv = v_uv; vec4 oColor;` and is closed by `return oColor;`.
#   * textureLod is written fragTextureLod, the engine's own wrapper (chunk common/texture/texture-lod): the effect
#     compiler validates every effect as GLSL ES 1.00 (WebGL 1 / GLES 2, not a target of AlphaClip), where a
#     fragment shader has no textureLod, and the wrapper is how the engine's own effects get past that. On GLSL ES 3
#     and Vulkan, the targets, the wrapper is textureLod. This is the one place where a statement differs from the
#     master's, by that name only.
#   * how a texture is filtered is not part of the shader in Cocos: the binding sets it on the texture. The
#     `// filter:` notes are kept as comments; bindings/cocos has the same table (ALPHACLIP_SAMPLER_FILTERS in
#     AlphaClipTexture.ts) and core/tests/test_cocos.py checks that both agree.
# The vertex program is the same for both effects: a quad whose a_texCoord is the picture coordinate.
#
# name -> (effect file, the program reads a render target at vUv, {sampler: default texture})
COCOS = {
    "alphaclip_yuv_to_rgba": ("alphaclip-yuv-to-rgba.effect", False,
                              {"uTexY": "black", "uTexU": "grey", "uTexV": "grey", "uTexA": "white", "uTexLut": "black"}),
    "alphaclip_edge": ("alphaclip-edge.effect", True, {"uTex": "black"}),
}

# std140: (size, alignment) in bytes of the member types the block may hold
COCOS_STD140 = {"vec4": (16, 16), "vec2": (8, 8), "float": (4, 4)}


def cocos_block(uniforms, where):
    """Lays out the non-sampler uniforms so that std140 needs no hidden padding. Returns
    ([(type, member name)], [vec3 uniform names]): a vec3 uniform `x` is the member `vec4 xV4`; members whose names
    start with `acPad` are fillers this function added."""
    by_type = {"vec4": [], "vec2": [], "float": []}
    vec3s = []
    for utype, name, _ in uniforms:
        if utype.startswith("sampler"):
            continue
        if utype == "vec3":
            vec3s.append(name)
            by_type["vec4"].append(name + "V4")
        elif utype in by_type:
            by_type[utype].append(name)
        else:
            raise MasterError(f"{where}: the Cocos backend does not know how to lay out a uniform of type {utype}")
    members = [("vec4", n) for n in by_type["vec4"]] + [("vec2", n) for n in by_type["vec2"]] + [("float", n) for n in by_type["float"]]
    offset, pads = 0, 0
    for utype, name in members:
        size, align = COCOS_STD140[utype]
        if offset % align != 0:  # cannot happen with this order (16s, then 8s, then 4s)
            raise MasterError(f"{where}: internal error, {name} would need hidden padding")
        offset += size
    while offset % 16 != 0:
        members.append(("float", f"acPad{pads}"))
        pads += 1
        offset += 4
    return members, vec3s


def cocos_line(line):
    """One line of a master function as the Cocos variant has it: textureLod becomes the engine's fragTextureLod."""
    code, comment = split_comment(line)
    return re.sub(r"(?<![\w.])textureLod(?=\s*\()", "fragTextureLod", code) + comment


def cocos_effect(name):
    """The Cocos Creator .effect text of one master shader."""
    master_file = SHADERS[name][0]
    effect_file, rt_input, defaults = COCOS[name]
    master = parse_master(os.path.join(HERE, master_file))
    samplers = [(n, f) for t, n, f in master["uniforms"] if t.startswith("sampler")]
    if sorted(n for n, _ in samplers) != sorted(defaults):
        raise MasterError(f"{master_file}: the samplers changed; update COCOS in shaders/generate.py")
    block, vec3s = cocos_block(master["uniforms"], master_file)
    for fname, body in master["functions"][:-1]:
        for line in body:
            for v in vec3s:
                if re.search(r"(?<![\w.])" + re.escape(v) + r"\b", split_comment(line)[0]):
                    raise MasterError(f"{master_file}: helper function {fname}() uses the vec3 uniform {v}; in Cocos it exists "
                                      "only inside the entry point, pass it as a parameter")
    out = [
        f"// GENERATED by shaders/generate.py from shaders/{master_file}: do not edit, change the master source.",
        "// The uniforms, the textures and the arithmetic are described there. The result is written as it is",
        "// (no blending): whoever draws the output texture blends it, as premultiplied alpha.",
        "CCEffect %{",
        "  techniques:",
        "  - passes:",
        "    - vert: alphaclip-vs:vert",
        "      frag: alphaclip-fs:frag",
        "      depthStencilState:",
        "        depthTest: false",
        "        depthWrite: false",
        "      rasterizerState:",
        "        cullMode: none",
        "      blendState:",
        "        targets:",
        "        - blend: false",
        "      properties:",
    ]
    for sname, _ in samplers:
        out.append(f"        {sname}: {{ value: {defaults[sname]} }}")
    for v in vec3s:
        out.append(f"        {v}: {{ value: [0, 0, 0], target: {v}V4.xyz }}")
    out += [
        "}%",
        "",
        "CCProgram alphaclip-vs %{",
        "  precision highp float;",
        "  #include <builtin/uniforms/cc-global>",
        "  #include <builtin/uniforms/cc-local>",
        "  in vec3 a_position;",
        "  in vec2 a_texCoord;",
        "  out vec2 v_uv;",
        "",
        "  vec4 vert () {",
        "    v_uv = a_texCoord;",
        "    return cc_matViewProj * (cc_matWorld * vec4(a_position, 1.0));",
        "  }",
        "}%",
        "",
        "CCProgram alphaclip-fs %{",
        "  precision highp float;",
    ]
    if rt_input:
        out += ["  #include <builtin/uniforms/cc-global>", "  #include <common/common-define>"]
    out.append("  in vec2 v_uv;")
    for sname, flt in samplers:
        out.append(f"  uniform sampler2D {sname};  // filter: {flt}")
    out.append("  uniform AlphaClipParams {")
    for utype, uname in block:
        out.append(f"    {utype} {uname};")
    out.append("  };")
    if any("textureLod" in split_comment(line)[0] for _, body in master["functions"] for line in body):
        out.append("  #include <common/texture/texture-lod>  // fragTextureLod: textureLod on GLSL ES 3 and Vulkan")
    for fname, body in master["functions"]:
        out.append("")
        body = [cocos_line(line) for line in body]
        if fname != "main":
            out += [("  " + line).rstrip() for line in body]
            continue
        if not re.match(r"^\s*void\s+main\s*\(\s*\)\s*\{\s*$", split_comment(body[0])[0]) or split_comment(body[-1])[0].strip() != "}":
            raise MasterError(f"{master_file}: main() must open with `void main() {{` and close with a `}}` of its own")
        for line in body[1:-1]:
            if re.search(r"\breturn\b", split_comment(line)[0]):
                raise MasterError(f"{master_file}: main() must not return early (the Cocos entry point returns the colour)")
        out.append("  vec4 frag () {")
        out.append("    vec2 vUv = v_uv;")
        if rt_input:
            out.append("    CC_HANDLE_RT_SAMPLE_FLIP(vUv);  // the engine stores render targets bottom row first on some backends")
        out.append("    vec4 oColor;")
        for v in vec3s:
            out.append(f"    vec3 {v} = {v}V4.xyz;")
        out += [("  " + line).rstrip() for line in body[1:-1]]
        out.append("    return oColor;")
        out.append("  }")
    out.append("}%")
    return "\n".join(out) + "\n"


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
    c = sub.add_parser("cocos", help="write the two Cocos Creator .effect files")
    c.add_argument("--out-dir", required=True)
    args = ap.parse_args(argv)
    try:
        if args.backend == "cocos":
            for name in SHADERS:
                path = os.path.join(args.out_dir, COCOS[name][0])
                changed = write_if_changed(path, cocos_effect(name))
                print(("wrote " if changed else "unchanged ") + path)
        elif args.backend == "godot":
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
