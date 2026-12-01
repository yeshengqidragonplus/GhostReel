#!/usr/bin/env python3
"""Writes bindings/cocos/project/assets/scenes/main.scene: an empty scene with one node that carries the Boot
component (assets/app/Boot.ts builds everything else in code), and marks assets/alphaclip/shaders as the asset
bundle "alphaclip-shaders".

    python -I bindings/cocos/scripts/make_scene.py

The scene is derived from the scene of the editor's own "Hello World" template (its global settings are kept, its
nodes and every reference to its assets are dropped), because a scene file is the editor's serialization format and
there is no documented way to write one from scratch. Run it once after the editor has imported the project (the
.meta of Boot.ts must exist: its uuid is what the scene refers to). The result is committed; run it again only if
Boot.ts gets a new uuid.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.join(os.path.dirname(HERE), "project")
TEMPLATE = r"C:\ProgramData\cocos\editors\Creator\3.8.8\resources\templates\hello-3d-world\assets\scene\main.scene"
BASE64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def compress_uuid(uuid):
    """The 23-character form the editor uses as the `__type__` of a script component."""
    h = uuid.replace("-", "")
    out = h[:5]
    for i in range(5, 32, 3):
        a, b, c = int(h[i], 16), int(h[i + 1], 16), int(h[i + 2], 16)
        out += BASE64[(a << 2) | (b >> 2)] + BASE64[((b & 3) << 4) | c]
    return out


def strip_assets(value):
    """Replaces every reference to an asset (the template's skybox, materials ...) by null."""
    if isinstance(value, dict):
        if "__uuid__" in value:
            return None
        return {k: strip_assets(v) for k, v in value.items()}
    if isinstance(value, list):
        return [strip_assets(v) for v in value]
    return value


def main():
    boot_meta = os.path.join(PROJECT, "assets", "app", "Boot.ts.meta")
    if not os.path.exists(boot_meta):
        print("missing " + boot_meta + ": let the editor import the project first (run_cocos_build.ps1)", file=sys.stderr)
        return 1
    boot_uuid = json.load(open(boot_meta, encoding="utf-8"))["uuid"]
    objs = json.load(open(TEMPLATE, encoding="utf-8"))
    assert objs[0]["__type__"] == "cc.SceneAsset" and objs[1]["__type__"] == "cc.Scene"
    scene = objs[1]
    node_id, comp_id = len(objs), len(objs) + 1
    scene["_children"] = [{"__id__": node_id}]
    scene["_prefab"] = None   # the template's prefab instances and their overrides go with its nodes
    scene["_name"] = "main"
    objs[0]["_name"] = "main"
    vec3 = lambda x, y, z: {"__type__": "cc.Vec3", "x": x, "y": y, "z": z}
    objs.append({
        "__type__": "cc.Node", "_name": "Boot", "_objFlags": 0, "__editorExtras__": {}, "_parent": {"__id__": 1},
        "_children": [], "_active": True, "_components": [{"__id__": comp_id}], "_prefab": None,
        "_lpos": vec3(0, 0, 0), "_lrot": {"__type__": "cc.Quat", "x": 0, "y": 0, "z": 0, "w": 1}, "_lscale": vec3(1, 1, 1),
        "_mobility": 0, "_layer": 1073741824, "_euler": vec3(0, 0, 0), "_id": "alphaclipBootNode",
    })
    objs.append({
        "__type__": compress_uuid(boot_uuid), "_name": "", "_objFlags": 0, "__editorExtras__": {},
        "node": {"__id__": node_id}, "_enabled": True, "__prefab": None, "_id": "alphaclipBootComp",
    })
    # Keep only what the scene still reaches, and renumber.
    keep, order = set(), []

    def visit(i):
        if i in keep:
            return
        keep.add(i)
        order.append(i)
        stack = [objs[i]]
        while stack:
            v = stack.pop()
            if isinstance(v, dict):
                if "__id__" in v and len(v) == 1:
                    visit(v["__id__"])
                else:
                    stack.extend(v.values())
            elif isinstance(v, list):
                stack.extend(v)

    visit(0)
    order.sort()
    remap = {old: new for new, old in enumerate(order)}

    def renumber(v):
        if isinstance(v, dict):
            if "__id__" in v and len(v) == 1:
                return {"__id__": remap[v["__id__"]]}
            return {k: renumber(x) for k, x in v.items()}
        if isinstance(v, list):
            return [renumber(x) for x in v]
        return v

    result = [renumber(strip_assets(objs[i])) for i in order]
    for o in result:
        if o.get("__type__") == "cc.SkyboxInfo":
            o["_enabled"] = False
    out_dir = os.path.join(PROJECT, "assets", "scenes")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "main.scene")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(f"wrote {path}: {len(result)} objects ({', '.join(sorted({o['__type__'] for o in result}))})")

    # The folder with the effects becomes an asset bundle, so that a build contains them although no scene refers
    # to them (AlphaClipPlayer loads the bundle by name).
    shaders_meta = os.path.join(PROJECT, "assets", "alphaclip", "shaders.meta")
    meta = json.load(open(shaders_meta, encoding="utf-8"))
    meta["userData"] = {"isBundle": True, "bundleName": "alphaclip-shaders", "bundleConfigID": "default", "priority": 1}
    with open(shaders_meta, "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    print("marked assets/alphaclip/shaders as the bundle alphaclip-shaders")
    return 0


if __name__ == "__main__":
    sys.exit(main())
