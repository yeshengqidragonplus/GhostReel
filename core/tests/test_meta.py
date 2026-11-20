"""Sidecar metadata (clip.acmeta.json, schema 1) through the shared library, with ctypes. M4; "keyed" and "edge": M7.

Run isolated:
  python -I core/tests/test_meta.py --dll build/core-win64/bin/alphaclip.dll alpha_clip.webm opaque_clip.webm

The first clip must carry an alpha stream, the second must not; both must be at least 4 pixels wide and 2 high and
have an even width (the layout checks below derive their expectations from the actual video size).
What is tested: auto mode without a sidecar, every field of a valid sidecar, how the alpha stream is treated per
mode, the packed layouts and their rejections, every kind of invalid or unsupported sidecar (with the status code the
header documents), and a deterministic mutation fuzz of the sidecar text (no crash, always a documented status).
M7: the keyed mode (its lookup table against a reference written here from the rule in docs/m7-notes.md) and the
edge parameters with the weights the core derives from them.
"""
import argparse
import ctypes as C
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_shared_lib import (AC_AGAIN, AC_END, AC_ERR_ARG, AC_ERR_FORMAT, AC_ERR_OOM, AC_ERR_UNSUPPORTED,  # noqa: E402
                             AC_OK, Frame, Info, load)
import test_shared_lib as base  # noqa: E402

ALPHA_OPAQUE, PACKED_RIGHT, PACKED_BOTTOM, ALPHA_NATIVE, ALPHA_KEYED = 0, 1, 2, 3, 4
AC_ERR_STATE = base.AC_ERR_STATE
LUT_N = 32
RANGE_UNSPEC, RANGE_LIMITED, RANGE_FULL = 0, 1, 2
MATRIX_UNSPEC, MATRIX_601, MATRIX_709 = 0, 1, 2

check = base.check


def open_meta(lib, data, meta):
    """Returns (status, info_or_None, last_error_text). Closes the player again."""
    buf = C.create_string_buffer(data, len(data))
    p = C.c_void_p(12345)  # a stale value: the library must clear it on failure
    mj = None if meta is None else (meta if isinstance(meta, bytes) else meta.encode())
    st = lib.ac_open_memory(buf, len(data), mj, C.byref(p))
    if st != AC_OK:
        err = (lib.ac_last_error(None) or b"").decode("utf-8", "replace")
        return st, (None if p.value is None else "out not cleared"), err
    info = Info()
    assert lib.ac_get_info(p, C.byref(info)) == AC_OK
    lib.ac_close(p)
    return st, info, ""


def expect(lib, data, meta, status, label, text=None):
    st, info, err = open_meta(lib, data, meta)
    ok = st == status and (info is None or status == AC_OK)
    if status != AC_OK:
        ok = ok and info is None and len(err) > 0 and (text is None or text in err)
    check(ok, label, f"status {st} (want {status}), error '{err}'" + ("" if info is None or status == AC_OK else ", out not cleared"))
    return st, info, err


def key_color(p, rgb):
    """The keying rule of docs/m7-notes.md for one colour (components 0..1): premultiplied colour and alpha."""
    key = [k / 255.0 for k in p["key_color"]]
    s = max(range(3), key=lambda i: (key[i], -i))  # the screen channel: the largest, the first of equals
    o1, o2 = (s + 1) % 3, (s + 2) % 3
    balance = p.get("balance", 0.0)

    def ref(c):
        return (1.0 - balance) * max(c[o1], c[o2]) + balance * min(c[o1], c[o2])

    matte = 1.0 - (rgb[s] - ref(rgb)) / (key[s] - ref(key))   # not cut off: it is above 1 for a colour "less screen" than grey
    lo, hi, gamma = p.get("floor", 0.0), p.get("ceil", 1.0), p.get("gamma", 1.0)
    level = min(1.0, max(0.0, (matte - lo) / (hi - lo)))
    alpha = level if gamma == 1.0 else level ** gamma
    c = [min(1.0, max(0.0, rgb[i] - (1.0 - alpha) * key[i])) for i in range(3)]
    excess = c[s] - max(c[o1], c[o2])
    if excess > 0:
        c[s] -= p.get("despill", 1.0) * excess
    return [min(x, alpha) for x in c] + [alpha]


def reference_lut(p):
    """1024 x 32 RGBA: texel (x = blue * 32 + red, y = green)."""
    out = bytearray(LUT_N * LUT_N * LUT_N * 4)
    step = 1.0 / (LUT_N - 1)
    for g in range(LUT_N):
        for b in range(LUT_N):
            for r in range(LUT_N):
                v = key_color(p, (r * step, g * step, b * step))
                at = (g * LUT_N * LUT_N + b * LUT_N + r) * 4
                for i in range(4):
                    out[at + i] = int(v[i] * 255.0 + 0.5)
    return bytes(out)


def get_lut(lib, data, meta):
    """Returns (open status, info, lut status, lut bytes or None, width, height)."""
    buf = C.create_string_buffer(data, len(data))
    p = C.c_void_p()
    st = lib.ac_open_memory(buf, len(data), meta.encode(), C.byref(p))
    if st != AC_OK:
        return st, None, None, None, 0, 0
    info = Info()
    assert lib.ac_get_info(p, C.byref(info)) == AC_OK
    ptr = C.POINTER(C.c_ubyte)()
    w, h = C.c_int32(-1), C.c_int32(-1)
    ls = lib.ac_get_lut(p, C.byref(ptr), C.byref(w), C.byref(h))
    lut = C.string_at(ptr, w.value * h.value * 4) if ls == AC_OK else None
    cleared = bool(ptr) is False and w.value == 0 and h.value == 0
    lib.ac_close(p)
    return st, info, ls, (lut if ls == AC_OK else cleared), w.value, h.value


def edge_weights(shrink, feather):
    def h0(x):
        x = min(x, 1.0)
        return x - 0.5 * x * x

    def h2(x):
        return 0.0 if x <= 1.0 else 0.5 * (min(x, 2.0) - 1.0) ** 2

    if feather < 1e-6:
        w0, w2 = max(0.0, 1.0 - shrink), max(0.0, shrink - 1.0)
    else:
        w0, w2 = (h0(shrink + feather) - h0(shrink)) / feather, (h2(shrink + feather) - h2(shrink)) / feather
    return w0, max(0.0, 1.0 - w0 - w2), w2


def edge_weights_by_definition(shrink, feather, steps=4000):
    """The definition itself: the average, for r from shrink to shrink + feather, of 'erode by r pixels', where the
    erosion by a fraction is linear between whole pixels."""
    acc = [0.0, 0.0, 0.0]
    for k in range(steps):
        r = shrink + feather * (k + 0.5) / steps
        i = min(int(r), 1)
        f = r - i
        acc[i] += 1.0 - f
        acc[i + 1] += f
    return [a / steps for a in acc]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dll", required=True)
    ap.add_argument("alpha_clip")
    ap.add_argument("opaque_clip")
    ap.add_argument("--mutations", type=int, default=3000, help="mutated sidecars in the fuzz section (default 3000)")
    ap.add_argument("--seed", type=int, default=20261106)
    args = ap.parse_args()
    lib = load(os.path.abspath(args.dll))
    alpha = open(args.alpha_clip, "rb").read()
    opaque = open(args.opaque_clip, "rb").read()
    print("core", lib.ac_version().decode())

    # video sizes (auto mode)
    _, ia, _ = open_meta(lib, alpha, None)
    _, io, _ = open_meta(lib, opaque, None)
    W, H = io.width, io.height
    check(ia.alpha_mode == ALPHA_NATIVE and ia.has_alpha_plane == 1 and (ia.content_w, ia.content_h) == (ia.width, ia.height),
          "auto mode, alpha file: native_alpha, A plane, content == video")
    check(io.alpha_mode == ALPHA_OPAQUE and io.has_alpha_plane == 0 and (io.content_w, io.content_h) == (W, H),
          "auto mode, plain file: opaque, no A plane, content == video")
    check((ia.premultiplied, ia.color_range, ia.matrix, ia.loop_hint, ia.alpha_x, ia.alpha_y, ia.lut_size) == (0,) * 7,
          "auto mode: premultiplied 0, range / matrix unspecified, no loop hint, alpha origin 0,0, no lookup table")
    check((ia.edge_shrink, ia.edge_feather, ia.edge_denoise, tuple(ia.edge_weight)) == (0.0, 0.0, 0.0, (1.0, 0.0, 0.0)),
          "auto mode: the edge pass is off (all zero, weights 1, 0, 0)")
    st, i2, _ = open_meta(lib, opaque, "")
    check(st == AC_OK and i2.alpha_mode == ALPHA_OPAQUE, "an empty meta_json string means no sidecar")
    expect(lib, opaque, " ", AC_ERR_FORMAT, "a whitespace-only meta_json is not 'no sidecar': malformed", "sidecar metadata")

    # --- a valid sidecar, every field
    st, i, _ = open_meta(lib, alpha, '{"schema":1,"alpha_mode":"native_alpha","premultiplied":true,"color_range":"full",'
                                      '"matrix":"bt709","loop_hint":true,"content_size":[%d,%d]}' % (ia.width, ia.height))
    check(st == AC_OK and i.alpha_mode == ALPHA_NATIVE and i.premultiplied == 1 and i.color_range == RANGE_FULL and
          i.matrix == MATRIX_709 and i.loop_hint == 1 and i.has_alpha_plane == 1, "native_alpha sidecar: every field arrives in ac_info")
    st, i, _ = open_meta(lib, alpha, '{"schema":1,"alpha_mode":"native_alpha","color_range":"limited","matrix":"bt601"}')
    check(st == AC_OK and i.color_range == RANGE_LIMITED and i.matrix == MATRIX_601 and i.premultiplied == 0 and i.loop_hint == 0,
          "limited / bt601, defaults for the rest")
    st, i, _ = open_meta(lib, opaque, b"\xef\xbb\xbf" + b'{"schema":1,"alpha_mode":"opaque"}')
    check(st == AC_OK, "a UTF-8 byte-order mark in front of the JSON is accepted (Windows tools write one)")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"opaque","future_field":{"a":[1,2,{"b":null}]},"keyed":{"lut":"x.png"},"edge":{"shrink":0,"feather":0.0,"denoise":0e5}}')
    check(st == AC_OK, "unknown keys are ignored; keyed section is ignored outside keyed mode; all-zero edge is accepted")
    st, i, _ = open_meta(lib, opaque, '\n\t {"schema" : 1 ,\r\n "alpha_mode" : "opaque"} \n')
    check(st == AC_OK, "whitespace between tokens is accepted")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"\\u006fpaque"}')
    check(st == AC_OK and i.alpha_mode == ALPHA_OPAQUE, "a \\u escape inside a value is decoded")

    # --- how the alpha stream is treated
    st, i, _ = open_meta(lib, alpha, '{"schema":1,"alpha_mode":"opaque"}')
    check(st == AC_OK and i.has_alpha_plane == 0 and i.alpha_mode == ALPHA_OPAQUE, "opaque sidecar on an alpha file: the alpha stream is ignored")
    buf = C.create_string_buffer(alpha, len(alpha))
    p = C.c_void_p()
    assert lib.ac_open_memory(buf, len(alpha), b'{"schema":1,"alpha_mode":"opaque"}', C.byref(p)) == AC_OK
    f = Frame()
    n = 0
    while lib.ac_decode_next(p, C.byref(f)) == AC_OK:
        n += 1
        if f.plane[3]:
            n = -10 ** 6
            break
    check(n == ia.packet_count, f"opaque sidecar on an alpha file: {n} frames, none with a 4th plane")
    lib.ac_close(p)
    p = C.c_void_p()
    assert lib.ac_open_memory(buf, len(alpha), b'{"schema":1,"alpha_mode":"opaque"}', C.byref(p)) == AC_OK
    assert lib.ac_set_queue_depth(p, 4) == AC_OK and lib.ac_start(p) == AC_OK
    got, planes3 = 0, 0
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 8:
        clock = int((time.perf_counter() - t0) * 1e6 * 2)  # the clip at double speed
        s = lib.ac_acquire_frame(p, clock, C.byref(f))
        if s == AC_OK:
            got += 1
            planes3 += 1 if f.plane[3] else 0
            lib.ac_release_frame(p, C.byref(f))
        elif s == AC_END:
            break
        else:
            time.sleep(0.002)
    check(got > 0 and planes3 == 0, f"opaque sidecar on an alpha file, threaded player: {got} frames, none with a 4th plane")
    lib.ac_close(p)
    expect(lib, opaque, '{"schema":1,"alpha_mode":"native_alpha"}', AC_ERR_FORMAT, "native_alpha sidecar on a file without alpha is contradictory", "no alpha stream")

    # --- packed layouts on a plain file (the file's own size decides)
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"packed_right"}')
    ok_right = W % 4 == 0
    check((st == AC_OK) == ok_right and (not ok_right or (i.content_w, i.content_h, i.alpha_x, i.alpha_y, i.has_alpha_plane) == (W // 2, H, W // 2, 0, 0)),
          f"packed_right without content_size on {W}x{H}: content {W // 2}x{H}, alpha image at x={W // 2}")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"packed_bottom"}')
    ok_bottom = H % 4 == 0
    check((st == AC_OK) == ok_bottom and (not ok_bottom or (i.content_w, i.content_h, i.alpha_x, i.alpha_y) == (W, H // 2, 0, H // 2)),
          f"packed_bottom without content_size on {W}x{H}: content {W}x{H // 2}, alpha image at y={H // 2}")
    cw, ch = (W // 2) // 2 * 2, 2 * ((H - 2) // 2 // 2)
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"packed_right","content_size":[%d,%d],"premultiplied":true}' % (cw, ch))
    check(st == AC_OK and (i.content_w, i.content_h, i.alpha_x, i.alpha_y) == (cw, ch, cw, 0) and i.premultiplied == 1 and i.width == W,
          f"packed_right with a smaller content_size {cw}x{ch}: the alpha image starts at x={cw}, coded size stays {W}x{H}")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"packed_bottom","content_size":[%d,%d]}' % (W - W % 2, H // 2 - (H // 2) % 2))
    check(st == AC_OK and i.alpha_x == 0 and i.alpha_y == i.content_h, "packed_bottom with an explicit content_size: the alpha image starts at y = content height")
    expect(lib, opaque, '{"schema":1,"alpha_mode":"packed_right","content_size":[%d,%d]}' % (W // 2 + 2 - (W // 2) % 2, H),
           AC_ERR_FORMAT, "packed_right: picture plus alpha image wider than the video is rejected", "needs")
    expect(lib, opaque, '{"schema":1,"alpha_mode":"packed_bottom","content_size":[%d,%d]}' % (W, H // 2 + 2 - (H // 2) % 2),
           AC_ERR_FORMAT, "packed_bottom: picture plus alpha image taller than the video is rejected", "needs")
    expect(lib, opaque, '{"schema":1,"alpha_mode":"packed_right","content_size":[%d,%d]}' % (cw - 1, ch),
           AC_ERR_FORMAT, "packed_right: odd picture width is rejected (chroma would straddle the border)", "even")
    expect(lib, opaque, '{"schema":1,"alpha_mode":"packed_right","content_size":[%d,%d]}' % (cw, ch - 1),
           AC_ERR_FORMAT, "packed_right: odd picture height is rejected", "even")
    expect(lib, opaque, '{"schema":1,"alpha_mode":"packed_right","content_size":[0,%d]}' % ch, AC_ERR_FORMAT, "content_size 0 is rejected")
    expect(lib, alpha, '{"schema":1,"alpha_mode":"packed_right"}', AC_ERR_FORMAT, "packed_right on a file that also carries an alpha stream is contradictory", "alpha stream")
    expect(lib, opaque, '{"schema":1,"alpha_mode":"opaque","content_size":[%d,%d]}' % (W // 2 or 1, H), AC_ERR_FORMAT,
           "opaque with a content_size that is not the video size is rejected", "differs")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"opaque","content_size":[%d,%d]}' % (W, H))
    check(st == AC_OK, "opaque with content_size equal to the video size is accepted")

    # --- invalid / unsupported sidecars: the status code is part of the contract
    bad = [
        ('[]', AC_ERR_FORMAT, "top level is an array"),
        ('"x"', AC_ERR_FORMAT, "top level is a string"),
        ('null', AC_ERR_FORMAT, "top level is null"),
        ('{}', AC_ERR_FORMAT, "no schema"),
        ('{"alpha_mode":"opaque"}', AC_ERR_FORMAT, "schema missing"),
        ('{"schema":"1","alpha_mode":"opaque"}', AC_ERR_FORMAT, "schema is a string"),
        ('{"schema":1.0,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "schema 1.0 is not an integer"),
        ('{"schema":1e0,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "schema 1e0 is not an integer"),
        ('{"schema":true,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "schema is a boolean"),
        ('{"schema":2,"alpha_mode":"opaque"}', AC_ERR_UNSUPPORTED, "schema 2 is unsupported"),
        ('{"schema":0,"alpha_mode":"opaque"}', AC_ERR_UNSUPPORTED, "schema 0 is unsupported"),
        ('{"schema":-1,"alpha_mode":"opaque"}', AC_ERR_UNSUPPORTED, "schema -1 is unsupported"),
        ('{"schema":99999999999999999999,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "schema beyond int64 is not an integer"),
        ('{"schema":1}', AC_ERR_FORMAT, "alpha_mode missing"),
        ('{"schema":1,"alpha_mode":3}', AC_ERR_FORMAT, "alpha_mode is a number"),
        ('{"schema":1,"alpha_mode":"Opaque"}', AC_ERR_FORMAT, "alpha_mode is case sensitive"),
        ('{"schema":1,"alpha_mode":"sideways"}', AC_ERR_FORMAT, "unknown alpha_mode"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited"}', AC_ERR_FORMAT, "keyed without a keyed object"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":[0,255,0]}', AC_ERR_FORMAT, "keyed is not an object"),
        ('{"schema":1,"alpha_mode":"keyed","color_range":"limited","keyed":{"key_color":[0,255,0]}}', AC_ERR_FORMAT, "keyed without matrix (the key colour depends on it)"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt709","keyed":{"key_color":[0,255,0]}}', AC_ERR_FORMAT, "keyed without color_range"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{}}', AC_ERR_FORMAT, "keyed.key_color missing"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":"green"}}', AC_ERR_FORMAT, "keyed.key_color is a string"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255]}}', AC_ERR_FORMAT, "keyed.key_color with two elements"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0,255]}}', AC_ERR_FORMAT, "keyed.key_color with four elements"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255.5,0]}}', AC_ERR_FORMAT, "keyed.key_color with a fraction"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,256,0]}}', AC_ERR_FORMAT, "keyed.key_color above 255"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[-1,255,0]}}', AC_ERR_FORMAT, "keyed.key_color negative"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[128,128,128]}}', AC_ERR_FORMAT, "a grey key colour cannot be keyed on"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[255,255,0]}}', AC_ERR_FORMAT, "a key colour with two equal largest channels"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[100,131,100]}}', AC_ERR_FORMAT, "a key colour that stands out by less than 1/8"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"floor":0.5,"ceil":0.5}}', AC_ERR_FORMAT, "keyed.floor equal to keyed.ceil"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"floor":0.6,"ceil":0.4}}', AC_ERR_FORMAT, "keyed.floor above keyed.ceil"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"floor":-0.1}}', AC_ERR_FORMAT, "keyed.floor negative"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"ceil":4.5}}', AC_ERR_FORMAT, "keyed.ceil above 4"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"gamma":0}}', AC_ERR_FORMAT, "keyed.gamma 0"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"gamma":11}}', AC_ERR_FORMAT, "keyed.gamma above 10"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"gamma":"1"}}', AC_ERR_FORMAT, "keyed.gamma is a string"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"balance":2}}', AC_ERR_FORMAT, "keyed.balance above 1"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"despill":-1}}', AC_ERR_FORMAT, "keyed.despill negative"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"lut_size":"32"}}', AC_ERR_FORMAT, "keyed.lut_size is a string"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"lut_size":16}}', AC_ERR_UNSUPPORTED, "keyed.lut_size other than 32"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0],"lut":"clip.aclut.png"}}', AC_ERR_UNSUPPORTED, "a lookup-table file"),
        ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0]},"content_size":[%d,%d]}' % (W + 2, H), AC_ERR_FORMAT, "keyed with a content_size that is not the video size"),
        ('{"schema":1,"alpha_mode":"opaque","premultiplied":1}', AC_ERR_FORMAT, "premultiplied must be a boolean"),
        ('{"schema":1,"alpha_mode":"opaque","loop_hint":"yes"}', AC_ERR_FORMAT, "loop_hint must be a boolean"),
        ('{"schema":1,"alpha_mode":"opaque","matrix":"bt2020"}', AC_ERR_FORMAT, "unknown matrix"),
        ('{"schema":1,"alpha_mode":"opaque","matrix":709}', AC_ERR_FORMAT, "matrix must be a string"),
        ('{"schema":1,"alpha_mode":"opaque","color_range":"tv"}', AC_ERR_FORMAT, "unknown color_range"),
        ('{"schema":1,"alpha_mode":"opaque","content_size":[640]}', AC_ERR_FORMAT, "content_size with one element"),
        ('{"schema":1,"alpha_mode":"opaque","content_size":[1,2,3]}', AC_ERR_FORMAT, "content_size with three elements"),
        ('{"schema":1,"alpha_mode":"opaque","content_size":"640x360"}', AC_ERR_FORMAT, "content_size is a string"),
        ('{"schema":1,"alpha_mode":"opaque","content_size":[640.5,360]}', AC_ERR_FORMAT, "content_size with a fraction"),
        ('{"schema":1,"alpha_mode":"opaque","content_size":[-4,360]}', AC_ERR_FORMAT, "content_size negative"),
        ('{"schema":1,"alpha_mode":"opaque","content_size":[100000,360]}', AC_ERR_FORMAT, "content_size above the maximum dimension"),
        ('{"schema":1,"alpha_mode":"opaque","content_size":["a","b"]}', AC_ERR_FORMAT, "content_size of strings"),
        ('{"schema":1,"alpha_mode":"opaque","edge":3}', AC_ERR_FORMAT, "edge is not an object"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"shrink":-1}}', AC_ERR_FORMAT, "edge.shrink negative"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"feather":"a"}}', AC_ERR_FORMAT, "edge.feather not a number"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"denoise":-0.5}}', AC_ERR_FORMAT, "edge.denoise negative"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"shrink":true}}', AC_ERR_FORMAT, "edge.shrink is a boolean"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"shrink":2.5}}', AC_ERR_UNSUPPORTED, "edge.shrink beyond 2 pixels"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"shrink":1.5,"feather":1}}', AC_ERR_UNSUPPORTED, "edge.shrink + edge.feather beyond 2 pixels"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"feather":2.01}}', AC_ERR_UNSUPPORTED, "edge.feather beyond 2 pixels"),
        ('{"schema":1,"alpha_mode":"opaque","edge":{"denoise":1.5}}', AC_ERR_UNSUPPORTED, "edge.denoise above 1"),
        ('{"schema":1,"schema":1,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "duplicate key"),
        ('{"schema":1,"alpha_mode":"opaque",}', AC_ERR_FORMAT, "trailing comma in an object"),
        ('{"schema":1,"alpha_mode":"opaque","a":[1,]}', AC_ERR_FORMAT, "trailing comma in an array"),
        ('{"schema":1,"alpha_mode":"opaque"} x', AC_ERR_FORMAT, "content after the value"),
        ('{"schema":1,"alpha_mode":"opaque"}{}', AC_ERR_FORMAT, "two values"),
        ("{'schema':1,'alpha_mode':'opaque'}", AC_ERR_FORMAT, "single quotes"),
        ('{schema:1}', AC_ERR_FORMAT, "unquoted keys"),
        ('{"schema":01,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "leading zero"),
        ('{"schema":+1,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "plus sign"),
        ('{"schema":1.,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "digit missing after the point"),
        ('{"schema":1e,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "digit missing in the exponent"),
        ('{"schema":-,"alpha_mode":"opaque"}', AC_ERR_FORMAT, "lone minus"),
        ('{"schema":1,"alpha_mode":"opaque","a":1e999}', AC_ERR_FORMAT, "number out of range"),
        ('{"schema":1,"alpha_mode":"opaque","a":tru}', AC_ERR_FORMAT, "broken literal"),
        ('{"schema":1,"alpha_mode":"opaque","a":nul}', AC_ERR_FORMAT, "broken null"),
        ('{"schema":1,"alpha_mode":"opaque', AC_ERR_FORMAT, "unterminated string"),
        ('{"schema":1,"alpha_mode":"opaque"', AC_ERR_FORMAT, "unterminated object"),
        ('{"schema":1,"alpha_mode":"opaque","a":[1', AC_ERR_FORMAT, "unterminated array"),
        ('{"schema":1,"alpha_mode":"op\\aque"}', AC_ERR_FORMAT, "invalid escape"),
        ('{"schema":1,"alpha_mode":"op\\u00zzque"}', AC_ERR_FORMAT, "invalid \\u escape"),
        ('{"schema":1,"alpha_mode":"op\\ud800que"}', AC_ERR_FORMAT, "lone high surrogate"),
        ('{"schema":1,"alpha_mode":"op\\udc00que"}', AC_ERR_FORMAT, "lone low surrogate"),
        ('{"schema":1,"alpha_mode":"op\\u0000que"}', AC_ERR_FORMAT, "NUL escape"),
        ('{"schema":1,"alpha_mode":"op\tque"}', AC_ERR_FORMAT, "raw control character in a string"),
        ('{"schema":1,"alpha_mode":"opaque","a":' + "[" * 20 + "]" * 20 + '}', AC_ERR_FORMAT, "nesting beyond the depth limit"),
        ('{"schema":1,"alpha_mode":"opaque","a":"' + "x" * 5000 + '"}', AC_ERR_FORMAT, "string longer than the limit"),
        ('{"schema":1,"alpha_mode":"opaque","a":[' + ",".join("0" * 1 for _ in range(70)) + ']}', AC_ERR_FORMAT, "too many array elements"),
        ('{"schema":1,"alpha_mode":"opaque",' + ",".join('"k%d":0' % n for n in range(70)) + '}', AC_ERR_FORMAT, "too many object members"),
    ]
    for text, status, label in bad:
        expect(lib, opaque, text, status, f"invalid sidecar: {label}", "sidecar metadata")
    for raw, label in [(b'{"schema":1,"alpha_mode":"opa\xffque"}', "invalid UTF-8 byte"),
                       (b'{"schema":1,"alpha_mode":"op\xc0\x80que"}', "overlong UTF-8"),
                       (b'{"schema":1,"alpha_mode":"op\xed\xa0\x80que"}', "UTF-8 encoded surrogate"),
                       (b'{"schema":1,"alpha_mode":"op\xf4\x90\x80\x80que"}', "UTF-8 above U+10FFFF"),
                       (b'{"schema":1,"alpha_mode":"op\xe2\x82"}', "truncated UTF-8 sequence")]:
        expect(lib, opaque, raw, AC_ERR_FORMAT, f"invalid sidecar: {label}", "sidecar metadata")
    st, i, err = open_meta(lib, alpha, '{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,255,0]}}')
    check(st == AC_ERR_FORMAT and "alpha stream" in err, "keyed on a file that carries an alpha stream is refused as contradictory", err)

    # --- keyed mode: the lookup table (M7)
    G = '"keyed":{"key_color":[0,254,0]}'
    st, i, ls, lut, lw, lh = get_lut(lib, opaque, '{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited",%s}' % G)
    check(st == AC_OK and i.alpha_mode == ALPHA_KEYED and i.has_alpha_plane == 0 and i.lut_size == 32 and
          (i.content_w, i.content_h) == (W, H) and (i.alpha_x, i.alpha_y) == (0, 0),
          "keyed sidecar: mode 4, no A plane, a 32-node lookup table, content == video")
    check(st == AC_OK and i.premultiplied == 1, "keyed: ac_info says premultiplied (the table holds premultiplied colour)")
    check(ls == AC_OK and (lw, lh) == (1024, 32) and lut is not None and len(lut) == 131072, "ac_get_lut: 1024 x 32 RGBA")
    ref = reference_lut({"key_color": [0, 254, 0]})
    check(lut == ref, "the table equals the reference built from the documented rule, byte for byte",
          sum(1 for a, b in zip(lut or b"", ref) if a != b))

    def texel(t, r, g, b):
        at = (g * 1024 + b * 32 + r) * 4
        return tuple(t[at:at + 4])

    check(texel(lut, 0, 31, 0) == (0, 0, 0, 0), "table: pure screen green becomes transparent black", texel(lut, 0, 31, 0))
    check(texel(lut, 31, 31, 31) == (255, 255, 255, 255) and texel(lut, 0, 0, 0) == (0, 0, 0, 255) and
          texel(lut, 31, 0, 0) == (255, 0, 0, 255) and texel(lut, 0, 0, 31) == (0, 0, 255, 255) and
          texel(lut, 31, 31, 0) == (255, 255, 0, 255), "table: white, black, red, blue and yellow stay as they are, opaque")
    keep = all(texel(lut, r, g, b) == (round(r * 255 / 31), round(g * 255 / 31), round(b * 255 / 31), 255)
               for r in range(0, 32, 3) for g in range(0, 32, 3) for b in range(0, 32, 3) if g <= max(r, b))
    check(keep, "table: every colour whose green does not stand out is kept unchanged and opaque")
    mono = all(texel(lut, 4, g, 6)[3] >= texel(lut, 4, g + 1, 6)[3] for g in range(31))
    check(mono and texel(lut, 4, 6, 6)[3] == 255 and texel(lut, 4, 31, 6)[3] == 49, "table: alpha falls steadily as green rises above the other channels",
          [texel(lut, 4, g, 6)[3] for g in range(32)])
    check(all(max(texel(lut, r, g, b)[:3]) <= texel(lut, r, g, b)[3] for r in range(32) for g in range(32) for b in range(0, 32, 5)),
          "table: the colour never exceeds its alpha (premultiplied)")
    check(all(texel(lut, r, g, b)[1] <= max(texel(lut, r, g, b)[0], texel(lut, r, g, b)[2])
              for r in range(32) for g in range(32) for b in range(0, 32, 5)),
          "table: with despill 1, green never stands out of the colour that is left")
    st, i, ls, lut2, _, _ = get_lut(lib, opaque, '{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","premultiplied":false,"keyed":{"key_color":[0,254,0],"lut_size":32}}')
    check(st == AC_OK and i.premultiplied == 1 and lut2 == lut, "keyed: \"premultiplied\": false in the sidecar changes nothing; lut_size 32 is accepted")

    variants = [
        ("floor / ceil", {"key_color": [0, 254, 0], "floor": 0.05, "ceil": 0.9}, 0),
        ("ceil above 1", {"key_color": [20, 220, 50], "floor": 0.02, "ceil": 1.8}, 0),
        ("ceil 4, balance 0.5", {"key_color": [20, 220, 50], "ceil": 4, "balance": 0.5}, 0),
        ("balance 0.5, despill 0.5", {"key_color": [12, 230, 30], "balance": 0.5, "despill": 0.5}, 0),
        ("balance 1, despill 0", {"key_color": [40, 200, 60], "balance": 1, "despill": 0}, 0),
        ("blue screen", {"key_color": [10, 20, 250], "floor": 0.02, "ceil": 0.98}, 0),
        ("red screen", {"key_color": [240, 16, 32]}, 0),
        ("gamma 2.2", {"key_color": [0, 254, 0], "floor": 0.03, "ceil": 0.97, "gamma": 2.2}, 1),
        ("gamma 0.5", {"key_color": [0, 0, 255], "gamma": 0.5}, 1),
    ]
    import json
    for label, params, tolerance in variants:
        st, i, ls, got, _, _ = get_lut(lib, opaque, json.dumps({"schema": 1, "alpha_mode": "keyed", "matrix": "bt709", "color_range": "full", "keyed": params}))
        want = reference_lut(params)
        worst = max(abs(a - b) for a, b in zip(got, want)) if (st == AC_OK and ls == AC_OK) else 999
        check(worst <= tolerance, f"table for {label}: equals the reference" + (" within 1 (pow)" if tolerance else ", byte for byte"), worst)
    st, i, ls, b_lut, _, _ = get_lut(lib, opaque, '{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,0,255]}}')
    check(st == AC_OK and texel(b_lut, 0, 0, 31) == (0, 0, 0, 0) and texel(b_lut, 0, 31, 0) == (0, 255, 0, 255),
          "blue screen: blue becomes transparent, green stays")
    st, i, ls, cleared, lw, lh = get_lut(lib, opaque, '{"schema":1,"alpha_mode":"opaque"}')
    check(st == AC_OK and ls == AC_ERR_STATE and cleared is True and i.lut_size == 0,
          "ac_get_lut on a clip that is not keyed: AC_ERR_STATE, outputs cleared", (ls, cleared))
    buf = C.create_string_buffer(opaque, len(opaque))
    p = C.c_void_p()
    assert lib.ac_open_memory(buf, len(opaque), ('{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited",%s}' % G).encode(), C.byref(p)) == AC_OK
    w0, h0 = C.c_int32(), C.c_int32()
    ptr = C.POINTER(C.c_ubyte)()
    check(lib.ac_get_lut(p, None, C.byref(w0), C.byref(h0)) == AC_ERR_ARG and lib.ac_get_lut(None, C.byref(ptr), C.byref(w0), C.byref(h0)) == AC_ERR_ARG,
          "ac_get_lut: null arguments are AC_ERR_ARG")
    f = Frame()
    n = 0
    while lib.ac_decode_next(p, C.byref(f)) == AC_OK:
        n += 1
        if f.plane[3]:
            n = -10 ** 6
    check(n > 0, "a keyed clip decodes like an opaque one: frames without an A plane", n)
    lib.ac_close(p)

    # --- edge parameters (M7)
    worst = worst_def = 0.0
    all_ok = True
    for s10 in range(0, 21):
        for f10 in range(0, 21 - s10):
            shrink, feather = s10 / 10.0, f10 / 10.0
            st, i, _ = open_meta(lib, alpha, '{"schema":1,"alpha_mode":"native_alpha","edge":{"shrink":%g,"feather":%g,"denoise":0.25}}' % (shrink, feather))
            if st != AC_OK:
                all_ok = False
                continue
            got = tuple(i.edge_weight)
            want = edge_weights(shrink, feather)
            worst = max(worst, max(abs(a - b) for a, b in zip(got, want)))
            if f10 > 0:
                worst_def = max(worst_def, max(abs(a - b) for a, b in zip(got, edge_weights_by_definition(shrink, feather))))
            all_ok = all_ok and abs(sum(got) - 1.0) < 1e-5 and min(got) >= 0 and abs(i.edge_shrink - shrink) < 1e-6 and \
                abs(i.edge_feather - feather) < 1e-6 and abs(i.edge_denoise - 0.25) < 1e-6
    check(all_ok and worst < 1e-6, "edge: every shrink / feather with shrink + feather <= 2 is accepted; the weights are those of the formula, sum to 1", worst)
    check(worst_def < 2e-4, "edge: the weights are the average of the erosions between shrink and shrink + feather (numerical integration)", worst_def)
    for meta, want, label in [
        ('{"shrink":0}', (1, 0, 0), "no shrink: the alpha itself"),
        ('{"shrink":1}', (0, 1, 0), "shrink 1: the 1-pixel erosion"),
        ('{"shrink":2}', (0, 0, 1), "shrink 2: the 2-pixel erosion"),
        ('{"shrink":0.5}', (0.5, 0.5, 0), "shrink 0.5: half way"),
        ('{"feather":1}', (0.5, 0.5, 0), "feather 1: the average of the erosions from 0 to 1 pixel"),
        ('{"feather":2}', (0.25, 0.5, 0.25), "feather 2: the average from 0 to 2 pixels"),
        ('{"shrink":1,"feather":1}', (0, 0.5, 0.5), "shrink 1 + feather 1"),
    ]:
        st, i, _ = open_meta(lib, alpha, '{"schema":1,"alpha_mode":"native_alpha","edge":%s}' % meta)
        check(st == AC_OK and all(abs(a - b) < 1e-6 for a, b in zip(i.edge_weight, want)), f"edge weights, {label}", tuple(i.edge_weight) if i else st)
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"opaque","edge":{"shrink":1,"feather":0.5,"denoise":1}}')
    check(st == AC_OK and (i.edge_shrink, i.edge_feather, i.edge_denoise, tuple(i.edge_weight)) == (0.0, 0.0, 0.0, (1.0, 0.0, 0.0)),
          "edge on an opaque clip is accepted and switched off (there is no alpha to work on)")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited",%s,"edge":{"shrink":1,"feather":1,"denoise":1}}' % G)
    check(st == AC_OK and (i.edge_shrink, i.edge_feather, i.edge_denoise) == (1.0, 1.0, 1.0) and tuple(i.edge_weight) == (0.0, 0.5, 0.5),
          "edge on a keyed clip: the values and the weights arrive in ac_info")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"packed_right","edge":{"denoise":0.001}}') if W % 4 == 0 else (AC_OK, None, "")
    check(st == AC_OK and (i is None or (abs(i.edge_denoise - 0.001) < 1e-9 and tuple(i.edge_weight) == (1.0, 0.0, 0.0))),
          "edge on a packed clip: denoise alone leaves the weights at 1, 0, 0")

    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"opaque","note":"café 中文 \U0001f600 ok"}'.encode("utf-8"))
    check(st == AC_OK, "valid multi-byte UTF-8 inside an ignored value is accepted")
    st, i, _ = open_meta(lib, opaque, '{"schema":1,"alpha_mode":"opaque","note":"\\ud83d\\ude00"}')
    check(st == AC_OK, "a surrogate pair written as two \\u escapes is accepted")
    big = '{"schema":1,"alpha_mode":"opaque","pad":"' + "x" * 70000 + '"}'
    expect(lib, opaque, big, AC_ERR_OOM, "a sidecar over 64 KiB is refused", "larger than")

    # --- the sidecar is checked before the file; a bad file with a good sidecar still fails as a file
    junk = b"this is not a webm file at all" * 4
    st, info, err = open_meta(lib, junk, '{"schema":1,"alpha_mode":"opaque"}')
    check(st == AC_ERR_FORMAT and "sidecar" not in err, "good sidecar + garbage file: the container error is reported", err)
    st, info, err = open_meta(lib, junk, '{"schema":1')
    check(st == AC_ERR_FORMAT and "sidecar" in err, "bad sidecar + garbage file: the sidecar error is reported first", err)
    p = C.c_void_p(7)
    check(lib.ac_open_file(os.path.join(os.path.dirname(args.opaque_clip), "does_not_exist.webm").encode(), b'{"schema":2,"alpha_mode":"opaque"}', C.byref(p)) == AC_ERR_UNSUPPORTED and not p.value,
          "ac_open_file checks the sidecar before it touches the file")
    st = lib.ac_open_file(args.opaque_clip.encode(), b'{"schema":1,"alpha_mode":"packed_bottom","content_size":[%d,%d]}' % (W - W % 2, H // 2 - (H // 2) % 2), C.byref(p))
    info = Info()
    check(st == AC_OK and lib.ac_get_info(p, C.byref(info)) == AC_OK and info.alpha_mode == PACKED_BOTTOM, "ac_open_file with a sidecar works like ac_open_memory")
    lib.ac_close(p)

    # --- deterministic mutation fuzz of the sidecar text: no crash, always a documented status, never a half-open player
    seeds = [b'{"schema":1,"alpha_mode":"native_alpha","premultiplied":true,"color_range":"full","matrix":"bt709","loop_hint":true}',
             b'{"schema":1,"alpha_mode":"packed_right","content_size":[%d,%d],"edge":{"shrink":0,"feather":0.0},"x":[1,2,{"y":"\\u00e9"}]}' % (cw, ch),
             b'{"schema":1,"alpha_mode":"opaque"}',
             b'{"schema":1,"alpha_mode":"keyed","matrix":"bt601","color_range":"limited","keyed":{"key_color":[0,254,0],"floor":0.04,"ceil":0.96,"gamma":1.5,"balance":0.25,"despill":0.75,"lut_size":32},"edge":{"shrink":0.5,"feather":1.0,"denoise":0.5}}']
    rng = random.Random(args.seed)
    bad_status = 0
    accepted = 0
    for n in range(args.mutations):
        text = bytearray(rng.choice(seeds))
        for _ in range(rng.randint(1, 4)):
            op = rng.randint(0, 4)
            pos = rng.randrange(len(text) + 1)
            if op == 0 and text:
                text[min(pos, len(text) - 1)] = rng.randrange(1, 256)
            elif op == 1 and text:
                del text[min(pos, len(text) - 1)]
            elif op == 2:
                text.insert(pos, rng.choice(b'{}[]",:\\0123456789-+.eEtfnu '))
            elif op == 3 and text:
                text[min(pos, len(text) - 1):] = b""
            else:
                text[pos:pos] = bytes(rng.randrange(1, 256) for _ in range(rng.randint(1, 8)))
        data = bytes(text).split(b"\x00")[0]  # a C string: an embedded NUL ends it
        buf2 = C.create_string_buffer(opaque, len(opaque))
        p = C.c_void_p(99)
        st = lib.ac_open_memory(buf2, len(opaque), data, C.byref(p))
        if st == AC_OK:
            accepted += 1
            inf = Info()
            sane = (lib.ac_get_info(p, C.byref(inf)) == AC_OK and 0 < inf.content_w <= inf.width and 0 < inf.content_h <= inf.height and
                    inf.alpha_mode in (0, 1, 2, 3, 4) and inf.has_alpha_plane == 0 and inf.lut_size == (32 if inf.alpha_mode == 4 else 0) and
                    0 <= inf.edge_shrink <= 2 and 0 <= inf.edge_feather <= 2 and 0 <= inf.edge_denoise <= 1 and
                    abs(sum(inf.edge_weight) - 1.0) < 1e-5 and min(inf.edge_weight) >= 0)
            if sane and inf.alpha_mode == 4:
                ptr2 = C.POINTER(C.c_ubyte)()
                lw2, lh2 = C.c_int32(), C.c_int32()
                sane = lib.ac_get_lut(p, C.byref(ptr2), C.byref(lw2), C.byref(lh2)) == AC_OK and (lw2.value, lh2.value) == (1024, 32)
                if sane:
                    table = C.string_at(ptr2, 131072)
                    sane = all(max(table[k], table[k + 1], table[k + 2]) <= table[k + 3] for k in range(0, 131072, 4 * 37))
            lib.ac_close(p)
            if not sane:
                bad_status += 1
        elif st not in (AC_ERR_FORMAT, AC_ERR_UNSUPPORTED, AC_ERR_OOM) or p.value:
            bad_status += 1
    check(bad_status == 0, f"{args.mutations} mutated sidecars: no crash, every result a documented status or a sane info ({accepted} accepted)", bad_status)

    print(f"\n{base.checks - base.failures}/{base.checks} checks passed")
    return 1 if base.failures else 0


if __name__ == "__main__":
    sys.exit(main())
