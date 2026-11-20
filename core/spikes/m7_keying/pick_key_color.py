"""Experiment (not part of the product; the numbers are quoted in docs/m7-conclusion.md, "recorded ideas"): if the
encoder has the true RGBA and may CHOOSE the screen colour per clip, how much better does the M7 keying rule get?
Truth-level simulation: the subject (samples/m7/truth_*.png) is laid over a candidate colour on 8-bit values (no
chroma subsampling, no codec, so the numbers are optimistic), keyed with the rule of core/src/keylut.cpp written
again here, and compared with the truth.

  python -I core/spikes/m7_keying/pick_key_color.py <repository root>      (needs numpy; takes a minute)
"""
import os
import sys

import numpy as np

ROOT = sys.argv[1]
sys.path.insert(0, os.path.join(ROOT, "core", "tests"))
from reference import read_png  # noqa: E402

BACKGROUNDS = [(255, 255, 255), (128, 128, 128), (0, 200, 230), (0, 0, 0)]


def keyed(C, K, floor, ceil, balance):
    s = int(np.argmax(K))
    o1, o2 = (s + 1) % 3, (s + 2) % 3
    ref = lambda X: (1 - balance) * np.maximum(X[..., o1], X[..., o2]) + balance * np.minimum(X[..., o1], X[..., o2])
    dk = K[s] - ref(K)
    if dk < 0.125:
        return None
    m = 1 - (C[..., s] - ref(C)) / dk
    a = np.clip((m - floor) / (ceil - floor), 0, 1)
    P = np.clip(C - (1 - a)[..., None] * K, 0, 1)
    ex = np.clip(P[..., s] - np.maximum(P[..., o1], P[..., o2]), 0, None)
    P[..., s] -= ex
    return np.minimum(P, a[..., None]), a, m


def score(truth, K8, balance, ceil=None):
    """truth: (n, 4) float 0..1 straight RGBA. Returns dict of numbers (levels)."""
    K = np.array(K8, dtype=np.float64) / 255
    F, a = truth[:, :3], truth[:, 3]
    C = np.rint((F * a[:, None] + K * (1 - a[:, None])) * 255) / 255
    first = keyed(C, K, 0.02, 1.0, balance)
    if first is None:
        return None
    m = first[2]
    solid = a >= 1.0
    auto = float(np.clip(np.floor((np.quantile(m[solid], 0.002) - 0.02) / 0.005) * 0.005, 0.5, 4.0))
    use = auto if ceil is None else ceil
    P, ka, _ = keyed(C, K, 0.02, use, balance)
    soft = (a >= 13 / 255) & (a <= 242 / 255)
    worst, mae = 0.0, 0.0
    for bg in BACKGROUNDS:
        b = np.array(bg) / 255
        err = (P + (1 - ka)[:, None] * b - (F * a[:, None] + (1 - a)[:, None] * b)) * 255
        worst = max(worst, abs(float(err[soft].mean())))
        mae += float(np.abs(err[soft]).mean()) / len(BACKGROUNDS)
    return {"ceil": use, "auto_ceil": auto, "edge_bias": worst, "edge_mae": mae, "alpha_soft": float(np.abs(ka - a)[soft].mean() * 255),
            "holes": float((ka[solid] < 253 / 255).mean() * 100)}


candidates = []
for s in range(3):
    for top in (255, 225):
        for lo1 in (0, 30, 60, 90):
            for lo2 in (0, 30, 60, 90):
                k = [0, 0, 0]
                k[s], k[(s + 1) % 3], k[(s + 2) % 3] = top, lo1, lo2
                candidates.append(tuple(k))

for name in ("neutral", "warm", "mixed"):
    truth = np.concatenate([read_png(os.path.join(ROOT, "samples", "m7", f"truth_{name}_f{n:02d}.png")).reshape(-1, 4) for n in (0, 20, 40)]).astype(np.float64) / 255
    keep = truth[:, 3] > 0   # the screen itself keys the same for every candidate
    truth = truth[keep][::3]
    base = min((score(truth, (20, 220, 50), b) for b in (0, 0.25, 0.5, 0.75, 1.0)), key=lambda r: r["edge_mae"] if r else 1e9)
    print(f"{name}: green 20,220,50 with the tool's rule: ceil {base['ceil']:.3f}, soft-edge worst signed mean {base['edge_bias']:.1f}, "
          f"soft-edge mean |error| {base['edge_mae']:.1f}, alpha |error| {base['alpha_soft']:.1f}, holes {base['holes']:.2f}%")
    results = []
    for k in candidates:
        for b in (0, 0.25, 0.5, 0.75, 1.0):
            r = score(truth, k, b)
            if r is None:
                continue
            # with the truth at hand the ceil can be tuned as well: a few values around the automatic one
            best = r
            for f in (0.85, 0.92, 1.08, 1.16, 1.25):
                t = score(truth, k, b, ceil=float(np.clip(r["auto_ceil"] * f, 0.5, 4.0)))
                if t["holes"] <= 0.5 and t["edge_mae"] < best["edge_mae"]:
                    best = t
            results.append((best["edge_mae"], k, b, best))
    results.sort(key=lambda x: x[0])
    for mae, k, b, r in results[:3]:
        print(f"   best: key {k}, balance {b}, ceil {r['ceil']:.3f}: soft-edge worst signed mean {r['edge_bias']:.1f}, mean |error| {r['edge_mae']:.1f}, "
              f"alpha |error| {r['alpha_soft']:.1f}, holes {r['holes']:.2f}%")
    by_channel = {}
    for mae, k, b, r in results:
        by_channel.setdefault(int(np.argmax(k)), (mae, k, b, r))
    print("   best per screen channel: " + "; ".join(f"{'RGB'[c]}: key {v[1]} |error| {v[0]:.1f} bias {v[3]['edge_bias']:.1f}" for c, v in sorted(by_channel.items())))
