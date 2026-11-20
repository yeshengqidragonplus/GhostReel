"""Experiment (not part of the product; the numbers are quoted in docs/m7-notes.md and docs/m7-conclusion.md as the
"upper bound"): how good can ANY per-colour table be on the M7 sample clips? For each clip the table is fitted to the
truth itself (the mean alpha / premultiplied colour of the pixels that fall into each cell) and the numbers
test_keying.py prints are printed for it. "Fitted and judged on all three" frames is the optimistic bound that is
quoted; "fitted on f0+f40, judged on f20" has empty cells and is not meaningful as it stands.

  python -I core/spikes/m7_keying/oracle_table.py <repository root> [nodes per axis, default 32]
  (needs numpy and the built build/core-win64/bin/alphaclip.dll)
"""
import os
import sys

import numpy as np

ROOT = sys.argv[1]
sys.path.insert(0, os.path.join(ROOT, "core", "tests"))
import test_keying as tk  # noqa: E402
from reference import cpu_rgb, cpu_scene, read_png, truth_composite  # noqa: E402
from test_shared_lib import load  # noqa: E402

lib = load(os.path.join(ROOT, "build", "core-win64", "bin", "alphaclip.dll"))
N = int(sys.argv[2]) if len(sys.argv) > 2 else 32


def fit(rgbs, truths, n):
    """Mean alpha and premultiplied colour per cell, splatted trilinearly; empty cells get the nearest filled value later."""
    acc = np.zeros((n, n, n, 5))
    for rgb, truth in zip(rgbs, truths):
        p = rgb.reshape(-1, 3) * (n - 1)
        i0 = np.minimum(np.floor(p).astype(int), n - 2)
        f = p - i0
        t = truth.reshape(-1, 4).astype(np.float64) / 255
        val = np.concatenate([t[:, :3] * t[:, 3:4], t[:, 3:4], np.ones((len(t), 1))], axis=1)
        for dr in (0, 1):
            for dg in (0, 1):
                for db in (0, 1):
                    w = (f[:, 0] if dr else 1 - f[:, 0]) * (f[:, 1] if dg else 1 - f[:, 1]) * (f[:, 2] if db else 1 - f[:, 2])
                    np.add.at(acc, (i0[:, 0] + dr, i0[:, 1] + dg, i0[:, 2] + db), val * w[:, None])
    return acc


def lookup(acc, rgb, n):
    p = rgb * (n - 1)
    i0 = np.minimum(np.floor(p).astype(int), n - 2)
    f = p - i0
    out = np.zeros(rgb.shape[:-1] + (5,))
    for dr in (0, 1):
        for dg in (0, 1):
            for db in (0, 1):
                w = (f[..., 0] if dr else 1 - f[..., 0]) * (f[..., 1] if dg else 1 - f[..., 1]) * (f[..., 2] if db else 1 - f[..., 2])
                out += acc[i0[..., 0] + dr, i0[..., 1] + dg, i0[..., 2] + db] * w[..., None]
    return out[..., :4] / np.maximum(out[..., 4:5], 1e-9)


for clip_name, truth_name in tk.KEYED:
    data = tk.read(tk.sample("m7", clip_name + ".webm"))
    meta = tk.read(tk.sample("m7", clip_name + ".acmeta.json"), "r")
    clip = tk.Clip(lib, data, meta)
    truths = [read_png(tk.sample("m7", f"truth_{truth_name}_f{n:02d}.png")) for n in tk.TRUTH_FRAMES]
    rgbs = [cpu_rgb(clip.frame(n), clip.info, "bt601", False, 0.25) for n in tk.TRUTH_FRAMES]
    clip.close()
    for label, train, test in (("fitted on f0+f40, judged on f20", (0, 2), (1,)), ("fitted and judged on all three", (0, 1, 2), (0, 1, 2))):
        acc = fit([rgbs[i] for i in train], [truths[i] for i in train], N)
        stats = {"soft_abs": 0.0, "soft_n": 0, "all": 0.0, "n": 0, "screen": 0, "left": 0, "solid": 0, "holes": 0, "comp": 0.0, "comp_n": 0, "edge": {}}
        for i in test:
            got = np.rint(np.clip(lookup(acc, rgbs[i], N), 0, 1) * 255).astype(np.uint8)
            ta = truths[i][..., 3].astype(np.int64)
            ka = got[..., 3].astype(np.int64)
            soft = (ta >= 13) & (ta <= 242)
            stats["soft_abs"] += float(np.abs(ka - ta)[soft].sum())
            stats["soft_n"] += int(soft.sum())
            stats["all"] += float(np.abs(ka - ta).sum())
            stats["n"] += ta.size
            stats["screen"] += int((ta == 0).sum())
            stats["left"] += int((ka[ta == 0] > 2).sum())
            stats["solid"] += int((ta == 255).sum())
            stats["holes"] += int((ka[ta == 255] < 253).sum())
            for bg in tk.BACKGROUNDS:
                err = cpu_scene(got, bg, False).astype(np.int64) - truth_composite(truths[i], bg, False)
                stats["comp"] += float(np.abs(err).sum())
                stats["comp_n"] += err.size
                e = stats["edge"].setdefault(bg, [0.0, 0])
                e[0] += float(err[soft].sum())
                e[1] += int(soft.sum()) * 3
        edges = " ".join("%+.1f" % (v[0] / v[1]) for v in stats["edge"].values())
        print(f"{clip_name} oracle {N}^3, {label}: screen left {100 * stats['left'] / stats['screen']:.3f}%  holes {100 * stats['holes'] / stats['solid']:.3f}%  "
              f"alpha |err| all {stats['all'] / stats['n']:.2f} soft {stats['soft_abs'] / stats['soft_n']:.2f}  composite |err| {stats['comp'] / stats['comp_n']:.2f}  edge {edges}")
