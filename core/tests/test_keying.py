"""The keyed mode and the edge pass, measured on the CPU. M7.

Run isolated (needs numpy; nothing is downloaded):
  python -I core/tests/test_keying.py --dll build/core-win64/bin/alphaclip.dll --cli build/core-win64/bin/alphaclip.exe \
      --workdir <empty dir> [--ffmpeg-dir E:/Tools/ffmpeg-9.0.2-full_build/bin]

Everything here goes through the core (the shared library decodes and builds the lookup table) and through
reference.py, the CPU implementation of the two shaders; that the shaders in a browser and in Unity draw what
reference.py computes is test_preview.py's job. What is tested

  E  the edge pass, as arithmetic on known alpha patterns: what shrink, feather and denoise do to a hard edge, a soft
     ramp, specks, thin lines and holes; that alpha is never raised.
  K  `alphaclip key`: the screen colour and the floor it measures on the sample clips, its options, its refusals, and
     that what it writes is what the core reads.
  Q  quality against exact ground truth (design section 10: lay a known RGBA picture over a screen, key it back,
     measure): the alpha and the composite over four backgrounds, Gamma and Linear, for the four sample clips, with
     controls that must fail. The limits were set before the first measurement and are in docs/m7-notes.md.
  P  pictures for a person to look at: <workdir>/compare.
"""
import argparse
import ctypes as C
import json
import os
import subprocess
import sys
import types

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_shared_lib as base  # noqa: E402
from reference import (cpu_first_pass, cpu_output, cpu_rgb, cpu_scene, edge_alpha, read_png, sample_lut,  # noqa: E402
                       truth_composite, write_png)
from test_shared_lib import AC_OK, Frame, Info, load  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
check = base.check
WORK = None

TRUTH_FRAMES = (0, 20, 40)
BACKGROUNDS = [(255, 255, 255), (128, 128, 128), (0, 200, 230), (0, 0, 0)]
KEYED = [("keyed_green_neutral", "neutral"), ("keyed_green_warm", "warm"), ("keyed_green_mixed", "mixed"),
         ("keyed_blue_warm", "warm")]

# The targets for "the key is good", set before anything was measured (docs/m7-notes.md, "质量指标"):
Q_SCREEN_LEFT = 0.001   # Q1: share of the truly transparent pixels that keep an alpha above 2
Q_HOLES = 0.001         # Q2: share of the truly opaque pixels whose alpha falls below 253
Q_ALPHA_ALL = 2.0       # Q3: mean |alpha error| over the picture, in levels ...
Q_ALPHA_SOFT = 8.0      #     ... and over the soft edge (true alpha 5%..95%)
Q_MEAN_ABS = 2.0        # Q4: composite, mean |error| over the picture and the backgrounds ...
Q_EDGE_MEAN = 4.0       #     ... and |signed mean error| on the soft edge, per background


def sample(*parts):
    return os.path.join(ROOT, "samples", *parts)


def work(*parts):
    p = os.path.join(WORK, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def read(path, mode="rb"):
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()


def run(args):
    r = subprocess.run([str(a) for a in args], capture_output=True)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


class Clip:
    """A clip opened through the shared library: info as a dict, the lookup table, frames as numpy planes."""

    def __init__(self, lib, data, meta):
        self.lib = lib
        self.buf = C.create_string_buffer(data, len(data))
        self.p = C.c_void_p()
        st = lib.ac_open_memory(self.buf, len(data), None if meta is None else meta.encode("utf-8"), C.byref(self.p))
        if st != AC_OK:
            raise RuntimeError("open: " + (lib.ac_last_error(None) or b"").decode("utf-8", "replace"))
        i = Info()
        assert lib.ac_get_info(self.p, C.byref(i)) == AC_OK
        self.info = {k: getattr(i, k) for k, _ in Info._fields_ if k != "edge_weight"}
        self.info["edge_weight"] = tuple(i.edge_weight)
        self.fps = i.fps
        self.lut = None
        if i.lut_size:
            ptr = C.POINTER(C.c_ubyte)()
            w, h = C.c_int32(), C.c_int32()
            assert lib.ac_get_lut(self.p, C.byref(ptr), C.byref(w), C.byref(h)) == AC_OK
            self.lut = C.string_at(ptr, w.value * h.value * 4)

    def frame(self, n):
        lib = self.lib
        assert lib.ac_seek(self.p, int(round(n * 1e6 / self.fps)) + 500) == AC_OK
        f = Frame()
        assert lib.ac_decode_next(self.p, C.byref(f)) == AC_OK
        w, h = f.width, f.height
        cw, ch = (w + 1) // 2, (h + 1) // 2

        def plane(k, pw, ph):
            if not f.plane[k]:
                return None
            rows = [C.string_at(f.plane[k] + y * f.stride[k], pw) for y in range(ph)]
            return np.frombuffer(b"".join(rows), dtype=np.uint8).reshape(ph, pw)

        return types.SimpleNamespace(y=plane(0, w, h), u=plane(1, cw, ch), v=plane(2, cw, ch), a=plane(3, w, h), pts=f.pts_us)

    def close(self):
        self.lib.ac_close(self.p)
        self.p = None


def settings(info):
    return ("bt709" if info["matrix"] == 2 else "bt601"), info["color_range"] == 2, 0.25


def output_of(clip, frame, linear):
    matrix, full, shift = settings(clip.info)
    return cpu_output(frame, clip.info, matrix, full, shift, linear, clip.lut)


# ---- E: the edge pass as arithmetic ----------------------------------------------------------------------------------

def part_e(lib, opaque):
    print("== E: the edge pass on known patterns")

    def weights(shrink, feather):
        c = Clip(lib, opaque, '{"schema":1,"alpha_mode":"packed_right","edge":{"shrink":%g,"feather":%g}}' % (shrink, feather))
        w = c.info["edge_weight"]
        c.close()
        return w

    rng = np.random.default_rng(7)
    noise = rng.random((40, 60))
    check(np.array_equal(edge_alpha(noise, (1.0, 0.0, 0.0), 0.0), noise), "edge: weights 1,0,0 and no denoise leave the alpha as it is")
    worst = 0.0
    for shrink, feather, denoise in ((0.3, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 2.0, 1.0), (2.0, 0.0, 0.5), (0.7, 0.9, 0.3), (0.0, 0.0, 1.0)):
        worst = max(worst, float((edge_alpha(noise, weights(shrink, feather), denoise) - noise).max()))
    check(worst <= 1e-6, "edge: the pass never raises alpha (random picture, six settings; the weights are 32-bit floats)", worst)

    hard = np.zeros((20, 40))
    hard[:, 10:] = 1.0   # a hard vertical edge: column 10 is the first opaque one
    row = lambda a: [round(float(v), 4) for v in a[10, 8:15]]
    check(row(edge_alpha(hard, weights(1, 0), 0)) == [0, 0, 0, 1, 1, 1, 1], "edge: shrink 1 moves a hard edge in by one pixel", row(edge_alpha(hard, weights(1, 0), 0)))
    check(row(edge_alpha(hard, weights(2, 0), 0)) == [0, 0, 0, 0, 1, 1, 1], "edge: shrink 2 moves it in by two pixels", row(edge_alpha(hard, weights(2, 0), 0)))
    check(row(edge_alpha(hard, weights(0.5, 0), 0)) == [0, 0, 0.5, 1, 1, 1, 1], "edge: shrink 0.5 halves the edge pixel", row(edge_alpha(hard, weights(0.5, 0), 0)))
    check(row(edge_alpha(hard, weights(1.5, 0), 0)) == [0, 0, 0, 0.5, 1, 1, 1], "edge: shrink 1.5 removes one pixel and halves the next")
    check(row(edge_alpha(hard, weights(0, 1), 0)) == [0, 0, 0.5, 1, 1, 1, 1], "edge: feather 1 spreads a hard edge over one more pixel, inwards", row(edge_alpha(hard, weights(0, 1), 0)))
    check(row(edge_alpha(hard, weights(0, 2), 0)) == [0, 0, 0.25, 0.75, 1, 1, 1], "edge: feather 2 spreads it over two more pixels", row(edge_alpha(hard, weights(0, 2), 0)))
    check(row(edge_alpha(hard, weights(1, 1), 0)) == [0, 0, 0, 0.5, 1, 1, 1], "edge: shrink 1 + feather 1: one pixel removed, the next one softened", row(edge_alpha(hard, weights(1, 1), 0)))
    check(np.array_equal(edge_alpha(hard.T.copy(), weights(1, 0), 0), edge_alpha(hard, weights(1, 0), 0).T), "edge: a horizontal edge behaves like a vertical one")

    ramp = np.tile(np.clip((np.arange(60) - 20) / 16.0, 0, 1), (20, 1))   # 16 pixels wide
    moved = edge_alpha(ramp, weights(1, 0), 0)
    check(np.allclose(moved[10, 2:], ramp[10, 1:-1]), "edge: shrink 1 moves a soft ramp by one pixel and keeps its shape")
    half = edge_alpha(ramp, weights(0.5, 0), 0)
    check(np.allclose(half[10, 2:], 0.5 * (ramp[10, 2:] + ramp[10, 1:-1])), "edge: shrink 0.5 moves a soft ramp by half a pixel")
    check(np.allclose(edge_alpha(ramp, (1.0, 0.0, 0.0), 1.0), ramp), "edge: denoise leaves a soft ramp alone")

    diagonal = (np.add.outer(np.arange(30), np.arange(30)) >= 30).astype(np.float64)
    check(np.array_equal(edge_alpha(diagonal, (1.0, 0.0, 0.0), 1.0), diagonal), "edge: denoise leaves a diagonal hard edge alone")
    d1 = edge_alpha(diagonal, weights(1, 0), 0)
    check(np.array_equal(d1, (np.add.outer(np.arange(30), np.arange(30)) >= 31).astype(np.float64)),
          "edge: shrink 1 moves a diagonal edge by one step along the axes (0.7 pixel across: the erosion is city-block)")

    spots = np.zeros((40, 60))
    spots[5, 5] = 1                     # 1 x 1
    spots[5:7, 12:14] = 1               # 2 x 2
    spots[4:7, 20:23] = 1               # 3 x 3
    spots[3:8, 30:35] = 1               # 5 x 5
    spots[15, 5:40] = 1                 # a line 1 thick
    spots[20:22, 5:40] = 1              # 2 thick
    spots[26:29, 5:40] = 1              # 3 thick
    spots[32:38, 45:58] = 1             # a block
    clean = edge_alpha(spots, (1.0, 0.0, 0.0), 1.0)
    check(clean[5, 5] == 0 and clean[5:7, 12:14].max() == 0, "edge: denoise 1 removes 1 x 1 and 2 x 2 specks")
    check(clean[15, 5:40].max() == 0 and clean[20:22, 5:40].max() == 0, "edge: denoise 1 removes lines 1 and 2 pixels thick")
    plus = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.float64)
    check(np.array_equal(clean[4:7, 20:23], plus), "edge: of a 3 x 3 speck denoise keeps the plus shape (it rounds square corners)", clean[4:7, 20:23].tolist())
    kept = clean[3:8, 30:35]
    check(kept.sum() == 21 and kept[0, 0] == 0 and kept[2, 2] == 1, "edge: a 5 x 5 block loses only its four corner pixels")
    check(np.array_equal(clean[26:29, 6:39], spots[26:29, 6:39]), "edge: a line 3 pixels thick stays (but for its ends)")
    check(clean[32:38, 45:58].sum() == spots[32:38, 45:58].sum() - 4, "edge: a block stays, but for its four corner pixels")
    halfway = edge_alpha(spots, (1.0, 0.0, 0.0), 0.5)
    check(halfway[5, 5] == 0.5 and halfway[34, 50] == 1.0, "edge: denoise 0.5 halves a speck and leaves a block alone")

    holes = np.ones((20, 20))
    holes[10, 10] = 0
    eroded = edge_alpha(holes, weights(1, 0), 0)
    check(eroded[10, 9] == 0 and eroded[9, 10] == 0 and eroded[9, 9] == 1 and np.array_equal(edge_alpha(holes, (1.0, 0.0, 0.0), 1.0), holes),
          "edge: a pinhole grows with shrink (its four neighbours go) and denoise does not fill it: the pass never adds alpha")
    edges = np.ones((6, 6))
    check(np.array_equal(edge_alpha(edges, weights(2, 0), 1.0), edges), "edge: a picture that is opaque up to its border is not eroded from the border")


# ---- K: alphaclip key ------------------------------------------------------------------------------------------------

def part_k(lib, cli, args):
    print("== K: alphaclip key")
    expected = {"keyed_green_neutral": (20, 220, 50), "keyed_green_warm": (20, 220, 50), "keyed_green_mixed": (20, 220, 50),
                "keyed_blue_warm": (30, 50, 230)}
    for name, colour in expected.items():
        path = sample("m7", name + ".webm")
        code, out, err = run([cli, "key", path, "--no-meta", "--print"])
        try:
            meta = json.loads(out)
        except ValueError:
            meta = None
        ok = code == 0 and meta is not None and meta.get("alpha_mode") == "keyed"
        check(ok, f"{name}: `key --print` prints a keyed sidecar and writes nothing", (code, err[-300:]))
        if not ok:
            continue
        key = meta["keyed"]["key_color"]
        check(max(abs(a - b) for a, b in zip(key, colour)) <= 2, f"{name}: the measured screen colour {key} is the screen {list(colour)} within 2 levels")
        check(0.02 <= meta["keyed"]["floor"] <= 0.06 and 0.9 <= meta["keyed"]["ceil"] <= 2.0,
              f"{name}: floor {meta['keyed']['floor']} sits just above the screen's noise; ceil {meta['keyed']['ceil']} and balance "
              f"{meta['keyed']['balance']} come from the subject")
        check(meta["matrix"] == "bt601" and meta["color_range"] == "limited" and meta["content_size"] == [320, 180],
              f"{name}: the sidecar pins matrix, range and size")
        committed = json.loads(read(sample("m7", name + ".acmeta.json"), "r"))
        check(committed == meta, f"{name}: the committed sidecar is what the tool writes today")
        c = Clip(lib, read(path), out)
        check(c.info["alpha_mode"] == 4 and c.lut is not None, f"{name}: the core accepts it and builds the table")
        c.close()

    path = sample("m7", "keyed_green_warm.webm")
    out_json, lut_file = work("k", "explicit.acmeta.json"), work("k", "lut.rgba")
    for old in (out_json, lut_file):
        if os.path.exists(old):
            os.remove(old)
    code, out, err = run([cli, "key", path, "--no-meta", "--out", out_json, "--key-color", "24,210,60", "--floor", "0.1", "--ceil", "0.85",
                          "--gamma", "1.5", "--balance", "0.25", "--despill", "0.5", "--shrink", "0.5", "--feather", "1", "--denoise", "0.25",
                          "--matrix", "bt709", "--range", "full", "--dump-lut", lut_file])
    meta = json.loads(read(out_json, "r")) if code == 0 else {}
    check(code == 0 and meta.get("keyed") == {"key_color": [24, 210, 60], "floor": 0.1, "ceil": 0.85, "gamma": 1.5, "balance": 0.25, "despill": 0.5} and
          meta.get("edge") == {"shrink": 0.5, "feather": 1, "denoise": 0.25} and meta.get("matrix") == "bt709" and meta.get("color_range") == "full",
          "every option of `key` arrives in the sidecar", (code, err[-300:], meta))
    if code == 0:
        c = Clip(lib, read(path), read(out_json, "r"))
        check(read(lut_file) == c.lut, "--dump-lut writes the table the core builds from that sidecar (131072 bytes)", len(read(lut_file)))
        c.close()
    code, out, err = run([cli, "key", path, "--no-meta", "--out", out_json])
    check(code == 1 and "already exists" in err, "`key` does not replace an existing file without --force", (code, err))
    code, out, err = run([cli, "key", path, "--no-meta", "--out", out_json, "--force"])
    check(code == 0 and json.loads(read(out_json, "r"))["keyed"]["key_color"] == [20, 220, 50], "with --force it does")
    # the existing sidecar's matrix, range and loop hint are kept
    with open(out_json, "w", encoding="utf-8") as f:
        f.write('{"schema":1,"alpha_mode":"opaque","matrix":"bt709","color_range":"full","loop_hint":true}')
    code, out, err = run([cli, "key", path, "--meta", out_json, "--print"])
    meta = json.loads(out) if code == 0 else {}
    check(code == 0 and meta.get("matrix") == "bt709" and meta.get("color_range") == "full" and meta.get("loop_hint") is True,
          "an existing sidecar's matrix, range and loop hint are kept", (code, err[-200:]))
    check(code == 0 and meta["keyed"]["key_color"] != [20, 220, 50], "and the key colour is then measured with that matrix (another value)", meta.get("keyed"))

    code, out, err = run([cli, "key", sample("m4", "native_premul.webm"), "--no-meta", "--print"])
    check(code == 1 and "alpha stream" in err, "`key` refuses a clip that has its own alpha stream", (code, err))
    code, out, err = run([cli, "key", path, "--no-meta", "--print", "--key-color", "128,128,128"])
    check(code == 1 and "grey" in err, "`key` refuses a grey key colour", (code, err))
    code, out, err = run([cli, "key", path, "--no-meta", "--print", "--shrink", "1.5", "--feather", "1"])
    check(code == 1 and "2 pixels" in err, "`key` refuses shrink + feather above 2 pixels", (code, err))
    for bad in (["--key-color", "300,0,0"], ["--floor", "2"], ["--gamma", "0"], ["--frames", "0"], ["--bogus"]):
        code, out, err = run([cli, "key", path, "--no-meta", "--print"] + bad)
        check(code == 2, f"`key {' '.join(bad)}` is a usage error", code)
    code, out, err = run([cli, "key", sample("m0", "opaque.webm"), "--no-meta", "--print"])
    check(code == 1 and "no screen colour could be measured" in err and out == "",
          "`key` on a clip without a plain screen is refused: its border has no single colour", (code, err[:200]))
    code, out, err = run([cli, "key", sample("m0", "opaque.webm"), "--no-meta", "--print", "--key-color", "20,220,50"])
    check(code == 0 and "warning: no pixel on the border" in err and json.loads(out)["keyed"]["key_color"] == [20, 220, 50],
          "with a key colour given it is keyed as told, and the tool warns that the border has none of that colour", (code, err[-300:]))

    for name in expected:
        path = sample("m7", name + ".webm")
        code, out, err = run([cli, "inspect", path])
        check(code == 0 and "alpha_mode: keyed" in out and "keyed: key_color " in out and "lookup_table: 32x32x32" in out and "edge: off" in out,
              f"{name}: `inspect` shows the keyed parameters", out[-400:])
    code, out, err = run([cli, "verify", sample("m7", "keyed_green_warm.webm"), "--no-ffmpeg"])
    check(code == 0 and "keyed: the lookup table makes" in out, "`verify` passes a keyed clip and says how much of the picture is keyed out", out[-600:])
    wrong = work("k", "wrong_key.acmeta.json")
    with open(wrong, "w", encoding="utf-8") as f:
        f.write(read(sample("m7", "keyed_green_warm.acmeta.json"), "r").replace("[20, 220, 50]", "[30, 50, 230]"))
    code, out, err = run([cli, "verify", sample("m7", "keyed_green_warm.webm"), "--meta", wrong, "--no-ffmpeg"])
    check("under 1% of the picture becomes transparent" in out, "`verify` warns when the key colour is not the screen's", out[-600:])


# ---- Q: quality against the truth ------------------------------------------------------------------------------------

def measure(clip, truth, linear):
    """All numbers for one clip: alpha against the truth's alpha, and the composite over the backgrounds."""
    m = {"screen": 0, "screen_left": 0, "solid": 0, "holes": 0, "alpha_sum": 0.0, "alpha_n": 0, "soft_abs": 0.0, "soft_signed": 0.0,
         "soft_n": 0, "comp_abs": 0.0, "comp_n": 0, "edge": {}, "edge_abs": {}, "outputs": [], "far": 0, "far_left": 0, "solid_alpha": []}
    for f, n in enumerate(TRUTH_FRAMES):
        out = output_of(clip, clip.frame(n), linear)
        m["outputs"].append(out)
        ta = truth[f][..., 3].astype(np.int64)
        ka = out[..., 3].astype(np.int64)
        screen, solid, soft = ta == 0, ta == 255, (ta >= 13) & (ta <= 242)
        m["screen"] += int(screen.sum())
        m["screen_left"] += int((ka[screen] > 2).sum())
        m["solid"] += int(solid.sum())
        m["holes"] += int((ka[solid] < 253).sum())
        m["solid_alpha"].append(ka[solid])
        # the screen at least 3 pixels away from anything of the subject: chroma is stored at half resolution, so
        # the pixels right next to an edge carry a little of the subject and are an edge matter, not a dirty screen
        pad = np.pad(ta > 0, 3, mode="edge")
        near = np.zeros_like(screen)
        for dy in range(7):
            for dx in range(7):
                near |= pad[dy:dy + ta.shape[0], dx:dx + ta.shape[1]]
        far = ~near
        m["far"] += int(far.sum())
        m["far_left"] += int((ka[far] > 2).sum())
        m["alpha_sum"] += float(np.abs(ka - ta).sum())
        m["alpha_n"] += ta.size
        m["soft_abs"] += float(np.abs(ka - ta)[soft].sum())
        m["soft_signed"] += float((ka - ta)[soft].sum())
        m["soft_n"] += int(soft.sum())
        for bg in BACKGROUNDS:
            err = cpu_scene(out, bg, linear).astype(np.int64) - truth_composite(truth[f], bg, linear)
            m["comp_abs"] += float(np.abs(err).sum())
            m["comp_n"] += err.size
            e = m["edge"].setdefault(bg, [0.0, 0])
            e[0] += float(err[soft].sum())
            e[1] += int(soft.sum()) * 3
            ea = m["edge_abs"].setdefault(bg, [0.0, 0])
            ea[0] += float(np.abs(err[soft]).sum())
            ea[1] += int(soft.sum()) * 3
    solid_alpha = np.concatenate(m["solid_alpha"])
    r = {"q1": m["screen_left"] / m["screen"], "q2": m["holes"] / m["solid"], "alpha_all": m["alpha_sum"] / m["alpha_n"],
         "far_left": m["far_left"] / max(m["far"], 1), "solid_p1": float(np.percentile(solid_alpha, 1)), "solid_min": int(solid_alpha.min()),
         "alpha_soft": m["soft_abs"] / m["soft_n"], "alpha_soft_signed": m["soft_signed"] / m["soft_n"],
         "comp": m["comp_abs"] / m["comp_n"], "edge": {bg: v[0] / v[1] for bg, v in m["edge"].items()},
         "edge_abs": {bg: v[0] / v[1] for bg, v in m["edge_abs"].items()}, "outputs": m["outputs"]}
    r["edge_worst"] = max(abs(v) for v in r["edge"].values())
    r["meets"] = [r["q1"] <= Q_SCREEN_LEFT, r["q2"] <= Q_HOLES, r["alpha_all"] <= Q_ALPHA_ALL and r["alpha_soft"] <= Q_ALPHA_SOFT,
                  r["comp"] <= Q_MEAN_ABS and r["edge_worst"] <= Q_EDGE_MEAN]
    return r


def line(r):
    edges = " ".join("%+.1f" % r["edge"][bg] for bg in BACKGROUNDS)
    marks = "".join("Y" if ok else "n" for ok in r["meets"])
    return (f"screen left {100 * r['q1']:.3f}% (away from the subject {100 * r['far_left']:.3f}%)  holes {100 * r['q2']:.3f}% "
            f"(1% of the opaque pixels below {r['solid_p1']:.0f}, lowest {r['solid_min']})  alpha |err| all {r['alpha_all']:.2f} soft {r['alpha_soft']:.2f} "
            f"(signed {r['alpha_soft_signed']:+.2f})  composite |err| {r['comp']:.2f}  soft-edge signed mean over white/grey/cyan/black "
            f"{edges}  [Q1-Q4: {marks}]")


def with_keyed(meta_text, **changes):
    meta = json.loads(meta_text)
    edge = changes.pop("edge", None)
    meta["keyed"].update(changes)
    if edge is not None:
        meta["edge"] = edge
    return json.dumps(meta)


def part_q(lib):
    print("== Q: quality against exact ground truth")
    truths = {name: np.stack([read_png(sample("m7", f"truth_{name}_f{n:02d}.png")) for n in TRUTH_FRAMES]) for name in ("neutral", "warm", "mixed")}
    check(all(t.shape == (3, 180, 320, 4) for t in truths.values()) and np.array_equal(truths["warm"][..., 3], truths["mixed"][..., 3]),
          "the ground truth: three 320 x 180 RGBA frames per colour set, the same alpha in all sets")
    results = {}
    for clip_name, truth_name in KEYED:
        data = read(sample("m7", clip_name + ".webm"))
        meta = read(sample("m7", clip_name + ".acmeta.json"), "r")
        for cs in ("gamma", "linear"):
            clip = Clip(lib, data, meta)
            r = measure(clip, truths[truth_name], cs == "linear")
            clip.close()
            results[(clip_name, cs, "as written")] = r
            print(f"INFO  {clip_name} [{cs}] as `alphaclip key` wrote it: {line(r)}")
        # the other settings a person would try, Gamma
        for label, changes in (("balance 0.5", {"balance": 0.5}), ("balance 1", {"balance": 1.0}), ("ceil 1", {"ceil": 1.0}), ("ceil 0.9", {"ceil": 0.9}),
                               ("floor 0.1 ceil 0.9", {"floor": 0.1, "ceil": 0.9}), ("despill 0", {"despill": 0.0}),
                               ("shrink 1", {"edge": {"shrink": 1}}), ("shrink 1 feather 1", {"edge": {"shrink": 1, "feather": 1}})):
            clip = Clip(lib, data, with_keyed(meta, **changes))
            r = measure(clip, truths[truth_name], False)
            clip.close()
            results[(clip_name, "gamma", label)] = r
            print(f"INFO  {clip_name} [gamma] {label}: {line(r)}")
    target = lambda r: "".join("Y" if ok else "n" for ok in r["meets"])
    print("INFO  targets Q1 screen / Q2 holes / Q3 alpha / Q4 composite, as `alphaclip key` wrote the sidecars: " +
          ", ".join(f"{c} [{cs}] {target(results[(c, cs, 'as written')])}" for c, _ in KEYED for cs in ("gamma", "linear")))

    # What holds today. The four targets together are met by NO clip (the conclusion says so); these checks pin what
    # is met and what is not, so that a change in either direction is noticed.
    for clip_name, _ in KEYED:
        for cs in ("gamma", "linear"):
            r = results[(clip_name, cs, "as written")]
            check(r["far_left"] <= Q_SCREEN_LEFT, f"{clip_name} [{cs}]: the screen is clean away from the subject: of the pixels 3 or more pixels from it, "
                  f"{100 * r['far_left']:.3f}% keep an alpha above 2 (<= {100 * Q_SCREEN_LEFT}%)")
            check(r["q1"] <= 0.01, f"{clip_name} [{cs}]: next to the subject under 1% of the screen pixels keep some alpha ({100 * r['q1']:.2f}%; the target was 0.1%: NOT met)")
            check(r["solid_p1"] >= 240, f"{clip_name} [{cs}]: 99% of the subject's opaque pixels have alpha {r['solid_p1']:.0f} or more (>= 240)", r["solid_p1"])
            check(r["comp"] <= 2.5, f"{clip_name} [{cs}]: composite, mean |error| {r['comp']:.2f} (<= 2.5; target {Q_MEAN_ABS})")
    for clip_name, cs in (("keyed_green_neutral", "gamma"), ("keyed_green_neutral", "linear"), ("keyed_green_warm", "gamma")):
        r = results[(clip_name, cs, "as written")]
        check(r["meets"][3], f"{clip_name} [{cs}]: the composite target is met (mean |error| {r['comp']:.2f} <= {Q_MEAN_ABS}, soft-edge signed mean "
              f"within +-{Q_EDGE_MEAN} over every background: worst {r['edge_worst']:.1f})")
    for clip_name, lo, hi in (("keyed_green_mixed", -25.0, -8.0), ("keyed_blue_warm", -20.0, -6.0)):
        r = results[(clip_name, "gamma", "as written")]
        white = r["edge"][BACKGROUNDS[0]]
        check(lo <= white <= hi and not r["meets"][3],
              f"{clip_name}: KNOWN LIMIT, the soft edge is too opaque and comes out {white:.1f} levels too dark over white (between {lo} and {hi}): "
              f"the composite target is NOT met")
    for clip_name, _ in KEYED:
        r = results[(clip_name, "gamma", "as written")]
        check(r["alpha_soft"] > Q_ALPHA_SOFT, f"{clip_name}: KNOWN LIMIT, mean |alpha error| on the soft edge is {r['alpha_soft']:.1f} levels (target {Q_ALPHA_SOFT}: NOT met)")
    # the tool's choice of ceil is what keeps the warm subject's edge from being far too opaque
    before, after = results[("keyed_green_warm", "gamma", "ceil 1")], results[("keyed_green_warm", "gamma", "as written")]
    check(before["edge"][BACKGROUNDS[0]] < -15 and abs(after["edge"][BACKGROUNDS[0]]) < 3,
          f"keyed_green_warm: with ceil 1 the soft edge is {before['edge'][BACKGROUNDS[0]]:.1f} levels too dark over white, with the measured ceil {after['edge'][BACKGROUNDS[0]]:.1f}")

    # controls: the numbers must see what is wrong
    data = read(sample("m7", "keyed_green_warm.webm"))
    meta = read(sample("m7", "keyed_green_warm.acmeta.json"), "r")
    clip = Clip(lib, data, with_keyed(meta, key_color=[30, 50, 230]))
    r = measure(clip, truths["warm"], False)
    clip.close()
    check(r["q1"] > 0.9 and not r["meets"][0], f"control, the wrong key colour: {100 * r['q1']:.0f}% of the screen stays (the screen target fails)")
    clip = Clip(lib, data, meta)
    edge = 0.0
    count = 0
    for f, n in enumerate(TRUTH_FRAMES):
        out = output_of(clip, clip.frame(n), False)
        soft = (truths["warm"][f][..., 3] >= 13) & (truths["warm"][f][..., 3] <= 242)
        err = cpu_scene(out, BACKGROUNDS[0], False, "straight").astype(np.int64) - truth_composite(truths["warm"][f], BACKGROUNDS[0], False)
        edge += float(err[soft].sum())
        count += int(soft.sum()) * 3
    clip.close()
    check(edge / count < -10, f"control, straight-alpha blending of the keyed picture: a dark rim ({edge / count:.1f} < -10)")
    return truths, results


# ---- P: pictures -----------------------------------------------------------------------------------------------------

def big(img, k=2):
    return np.repeat(np.repeat(img, k, axis=0), k, axis=1)


def sheet(rows, gap=6, shade=40):
    """Rows of pictures (each an (h, w, 3) array) with a gap between them."""
    lines = []
    for row in rows:
        parts = []
        for i, img in enumerate(row):
            if i:
                parts.append(np.full((img.shape[0], gap, 3), shade, dtype=np.uint8))
            parts.append(img)
        lines.append(np.concatenate(parts, axis=1))
    out = []
    for i, ln in enumerate(lines):
        if i:
            out.append(np.full((gap, ln.shape[1], 3), shade, dtype=np.uint8))
        out.append(ln)
    return np.concatenate(out, axis=0)


def grey3(a):
    return np.repeat(a[..., None], 3, axis=2).astype(np.uint8)


def part_p(lib, truths, results):
    print("== P: pictures to look at")
    n, f = 20, 1
    for clip_name, truth_name in KEYED:
        data = read(sample("m7", clip_name + ".webm"))
        meta = read(sample("m7", clip_name + ".acmeta.json"), "r")
        clip = Clip(lib, data, meta)
        frame = clip.frame(n)
        matrix, full, shift = settings(clip.info)
        source = cpu_first_pass(frame, clip.info, matrix, full, shift, False, clip.lut, source=True)[..., :3]
        out = output_of(clip, frame, False)
        clip.close()
        truth = truths[truth_name][f]
        rows = []
        for bg in ((255, 255, 255), (0, 0, 0), (200, 40, 160)):
            want = truth_composite(truth, bg, False).astype(np.uint8)
            got = cpu_scene(out, bg, False)
            d = np.clip(np.abs(got.astype(np.int64) - want.astype(np.int64)) * 8, 0, 255).astype(np.uint8)
            rows.append([big(source), big(want), big(got), big(d)])
        da = np.clip(np.abs(out[..., 3].astype(np.int64) - truth[..., 3].astype(np.int64)) * 8, 0, 255)
        rows.append([big(source), big(grey3(truth[..., 3])), big(grey3(out[..., 3])), big(grey3(da))])
        path = work("compare", f"{clip_name}_f{n}_source_truth_keyed_diffx8.png")
        write_png(path, sheet(rows))
        print(f"INFO  wrote {path} (columns: the clip's picture | truth | keyed | difference x 8; rows: over white, black, magenta; alpha)")
    # the edge pass on the shapes clip and on a keyed clip
    data = read(sample("m7", "edge_shapes.webm"))
    base_meta = '{"schema":1,"alpha_mode":"native_alpha","matrix":"bt601","color_range":"limited"%s}'
    variants = [("off", ""), ("shrink 1", ',"edge":{"shrink":1}'), ("shrink 1 feather 1", ',"edge":{"shrink":1,"feather":1}'),
                ("feather 2", ',"edge":{"feather":2}'), ("denoise 1", ',"edge":{"denoise":1}'),
                ("shrink 0.5 feather 1 denoise 1", ',"edge":{"shrink":0.5,"feather":1,"denoise":1}')]
    alphas, comps = [], []
    for label, extra in variants:
        clip = Clip(lib, data, base_meta % extra)
        out = output_of(clip, clip.frame(0), False)
        clip.close()
        alphas.append(big(grey3(out[..., 3])))
        comps.append(big(cpu_scene(out, (40, 60, 200), False)))
    path = work("compare", "edge_shapes_alpha.png")
    write_png(path, sheet([alphas[:3], alphas[3:], comps[:3], comps[3:]]))
    print(f"INFO  wrote {path} (alpha, then over blue: " + " | ".join(v[0] for v in variants[:3]) + " / " + " | ".join(v[0] for v in variants[3:]) + ")")
    crop = (slice(20, 90), slice(130, 240))   # the specks and the hard disc, 6x
    path = work("compare", "edge_shapes_detail_x6.png")
    write_png(path, sheet([[big(a[::2, ::2][crop], 6) for a in alphas[:3]], [big(a[::2, ::2][crop], 6) for a in alphas[3:]]]))
    print(f"INFO  wrote {path}")

    data = read(sample("m7", "keyed_green_mixed.webm"))
    meta = read(sample("m7", "keyed_green_mixed.acmeta.json"), "r")
    row = []
    for edge in (None, {"shrink": 1}, {"shrink": 1, "feather": 1}):
        clip = Clip(lib, data, meta if edge is None else with_keyed(meta, edge=edge))
        out = output_of(clip, clip.frame(n), False)
        clip.close()
        row.append(big(cpu_scene(out, (255, 255, 255), False)[40:140, 150:300], 4))
    path = work("compare", "keyed_green_mixed_edge_off_shrink1_shrink1feather1_x4.png")
    write_png(path, sheet([row]))
    print(f"INFO  wrote {path}")
    check(len([p for p in os.listdir(os.path.join(WORK, "compare")) if p.endswith(".png")]) >= 7, "the comparison pictures were written")


def main():
    global WORK
    ap = argparse.ArgumentParser()
    ap.add_argument("--dll", required=True)
    ap.add_argument("--cli", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--ffmpeg-dir", default="")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    WORK = os.path.abspath(args.workdir)
    os.makedirs(WORK, exist_ok=True)
    lib = load(os.path.abspath(args.dll))
    cli = os.path.abspath(args.cli)
    print("core", lib.ac_version().decode())
    only = args.only.upper()
    opaque = read(sample("m0", "opaque.webm"))
    if not only or "E" in only:
        part_e(lib, opaque)
    if not only or "K" in only:
        part_k(lib, cli, args)
    if not only or "Q" in only or "P" in only:
        truths, results = part_q(lib)
        if not only or "P" in only:
            part_p(lib, truths, results)
    print(f"\n{base.checks - base.failures}/{base.checks} checks passed")
    return 1 if base.failures else 0


if __name__ == "__main__":
    sys.exit(main())
