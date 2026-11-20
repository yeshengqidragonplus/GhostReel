"""CPU references shared by the tests (numpy): the shaders in shaders/ written again from their description, the
blend an engine does with their output, the comparison with exact ground truth, and small PNG helpers.

Nothing here is used by the product. A frame is any object with numpy uint8 arrays y, u, v (and a for native_alpha),
tightly packed, rows top first; `info` is the clip's ac_info as a dict with the names the C header uses.
"""
import struct
import zlib

import numpy as np

COEFF = {"bt601": (1.402, 0.344136, 0.714136, 1.772), "bt709": (1.5748, 0.187324, 0.468124, 1.8556)}
LUT_N = 32


def srgb_to_linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c):
    c = np.maximum(c, 0.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def to_bytes(x):
    return np.rint(np.clip(x, 0.0, 1.0) * 255.0).astype(np.uint8)


def edge_active(info):
    """The edge pass runs: ac_info.edge_weight[0] < 1 or ac_info.edge_denoise > 0, never for an opaque clip."""
    w = info.get("edge_weight") or (1.0, 0.0, 0.0)
    return info["alpha_mode"] != 0 and (w[0] < 1 or info.get("edge_denoise", 0) > 0)


def sample_lut(lut, rgb):
    """The keyed lookup (SampleLut in the shader): `lut` is the 1024 x 32 RGBA table of ac_get_lut as bytes or an
    array, texel (x = blue * 32 + red, y = green); `rgb` is (..., 3) in 0..1. Returns (..., 4) in 0..1: the hardware's
    bilinear filter over red and green inside a slice, then the mix of the two neighbouring blue slices."""
    table = np.frombuffer(bytes(lut), dtype=np.uint8).reshape(LUT_N, LUT_N, LUT_N, 4).astype(np.float64) / 255  # [g][b][r]
    p = np.clip(rgb, 0.0, 1.0) * (LUT_N - 1)
    r0 = np.minimum(np.floor(p[..., 0]).astype(int), LUT_N - 2)
    g0 = np.minimum(np.floor(p[..., 1]).astype(int), LUT_N - 2)
    b0 = np.minimum(np.floor(p[..., 2]).astype(int), LUT_N - 2)
    fr = (p[..., 0] - r0)[..., None]
    fg = (p[..., 1] - g0)[..., None]
    fb = (p[..., 2] - b0)[..., None]

    def slice_at(b):
        top = table[g0, b, r0] * (1 - fr) + table[g0, b, r0 + 1] * fr
        bottom = table[g0 + 1, b, r0] * (1 - fr) + table[g0 + 1, b, r0 + 1] * fr
        return top * (1 - fg) + bottom * fg

    return slice_at(b0) * (1 - fb) + slice_at(b0 + 1) * fb


def cpu_rgb(frame, info, matrix, full, shift):
    """The picture's colour before anything is done about alpha: (ph, pw, 3) in 0..1 (the first half of the shader)."""
    w, h = info["width"], info["height"]
    cw, ch = (w + 1) // 2, (h + 1) // 2
    pw, ph = info["content_w"], info["content_h"]
    pcw, pch = (pw + 1) // 2, (ph + 1) // 2
    off, luma_scale, chroma_scale = (0.0, 1.0, 1.0) if full else (16 / 255, 255 / 219, 255 / 224)
    Y = frame.y.astype(np.float64) / 255
    U = frame.u.astype(np.float64) / 255
    V = frame.v.astype(np.float64) / 255
    y = (Y[:ph, :pw] - off) * luma_scale
    # the chroma lookup: bilinear, shifted, clamped to the picture's own chroma samples
    cx = np.clip((np.arange(pw) + 0.5) / w + shift / cw, 0.5 / cw, (pcw - 0.5) / cw) * cw - 0.5
    cy = np.clip((np.arange(ph) + 0.5) / h, 0.5 / ch, (pch - 0.5) / ch) * ch - 0.5
    x0 = np.clip(np.floor(cx).astype(int), 0, cw - 1)
    y0 = np.clip(np.floor(cy).astype(int), 0, ch - 1)
    fx = np.clip(cx - x0, 0, 1)[None, :]
    fy = np.clip(cy - y0, 0, 1)[:, None]
    x1 = np.minimum(x0 + 1, cw - 1)
    y1 = np.minimum(y0 + 1, ch - 1)

    def bilinear(P):
        top = P[y0][:, x0] * (1 - fx) + P[y0][:, x1] * fx
        bottom = P[y1][:, x0] * (1 - fx) + P[y1][:, x1] * fx
        return top * (1 - fy) + bottom * fy

    u = (bilinear(U) - 128 / 255) * chroma_scale
    v = (bilinear(V) - 128 / 255) * chroma_scale
    k = COEFF[matrix]
    return np.clip(np.stack([y + k[0] * v, y - k[1] * u - k[2] * v, y + k[3] * u], axis=-1), 0, 1)


def cpu_first_pass(frame, info, matrix, full, shift, linear, lut=None, source=False):
    """shaders/alphaclip_yuv_to_rgba.frag.glsl on the CPU: the bytes of its target, rows top first. `lut`: the table
    of a keyed clip. `source`: the picture as it is in the file (alpha mode forced to opaque)."""
    pw, ph = info["content_w"], info["content_h"]
    off, luma_scale = (0.0, 1.0) if full else (16 / 255, 255 / 219)
    rgb = cpu_rgb(frame, info, matrix, full, shift)
    mode, premultiplied = (0 if source else info["alpha_mode"]), info["premultiplied"]
    if mode == 4:
        keyed = sample_lut(lut, rgb)
        rgb, a = keyed[..., :3], keyed[..., 3]
    elif mode == 3:
        a = frame.a.astype(np.float64)[:ph, :pw] / 255
    elif mode in (1, 2):
        ax, ay = info["alpha_x"], info["alpha_y"]
        a = np.clip((frame.y.astype(np.float64)[ay:ay + ph, ax:ax + pw] / 255 - off) * luma_scale, 0, 1)
    else:
        a = np.ones((ph, pw))
    a3 = a[..., None]
    if mode != 0:
        if linear:
            straight = np.clip(rgb / np.maximum(a3, 1e-4), 0, 1) if premultiplied else rgb
            rgb = srgb_to_linear(straight) * a3
        else:
            rgb = np.minimum(rgb, a3) if premultiplied else rgb * a3
    elif linear:
        rgb = srgb_to_linear(rgb)
    stored = linear_to_srgb(rgb) if linear else rgb
    return to_bytes(np.concatenate([stored, a3], axis=-1))


def edge_alpha(alpha, weights, denoise):
    """The alpha of shaders/alphaclip_edge.frag.glsl: `alpha` is (h, w) in 0..1."""
    h, w = alpha.shape
    pad = np.pad(alpha, 2, mode="edge")

    def at(dx, dy):
        return pad[2 + dy:2 + dy + h, 2 + dx:2 + dx + w]

    c = alpha
    l1, r1, u1, d1 = at(-1, 0), at(1, 0), at(0, -1), at(0, 1)
    l2, r2, u2, d2 = at(-2, 0), at(2, 0), at(0, -2), at(0, 2)
    ul, ur, dl, dr = at(-1, -1), at(1, -1), at(-1, 1), at(1, 1)
    e_c = np.minimum.reduce([c, l1, r1, u1, d1])
    e_l = np.minimum.reduce([l1, l2, c, ul, dl])
    e_r = np.minimum.reduce([r1, r2, c, ur, dr])
    e_u = np.minimum.reduce([u1, u2, c, ul, ur])
    e_d = np.minimum.reduce([d1, d2, c, dl, dr])
    e2 = np.minimum.reduce([e_c, e_l, e_r, e_u, e_d])
    opened = np.maximum.reduce([e_c, e_l, e_r, e_u, e_d])
    e0 = c * (1 - denoise) + opened * denoise
    return weights[0] * e0 + weights[1] * e_c + weights[2] * e2


def cpu_edge(pre, weights, denoise, linear):
    """shaders/alphaclip_edge.frag.glsl on the CPU. `pre`: the bytes the first pass drew with uLinearOutput = 0."""
    p = pre.astype(np.float64) / 255
    c_a = p[..., 3]
    a = edge_alpha(c_a, weights, denoise)[..., None]
    straight = np.clip(p[..., :3] / np.maximum(c_a[..., None], 1e-4), 0, 1)
    if linear:
        straight = srgb_to_linear(straight)
    rgb = straight * a
    stored = linear_to_srgb(rgb) if linear else rgb
    return to_bytes(np.concatenate([stored, a], axis=-1))


def cpu_output(frame, info, matrix, full, shift, linear, lut=None, source=False):
    """What an engine binding ends up with (AlphaClipPlayer.Output): the first pass, and the edge pass when the clip
    asks for it."""
    if source or not edge_active(info):
        return cpu_first_pass(frame, info, matrix, full, shift, linear, lut, source)
    pre = cpu_first_pass(frame, info, matrix, full, shift, False, lut)
    return cpu_edge(pre, info["edge_weight"], info["edge_denoise"], linear)


def cpu_scene(output, background, linear, blend="premultiplied"):
    """The output bytes drawn over a background colour: what the blend stage stores (RGB only)."""
    src = output.astype(np.float64) / 255
    a = src[..., 3:4]
    bg = np.array(background, dtype=np.float64) / 255
    c = src[..., :3]
    if linear:
        c, bg = srgb_to_linear(c), srgb_to_linear(bg)
    result = c * (a if blend == "straight" else 1.0) + bg * (1 - a)
    return to_bytes(linear_to_srgb(result) if linear else result)


def truth_composite(truth_frame, background, linear):
    """truth.rgb * a + background * (1 - a) as bytes (in linear light for a Linear project)."""
    t = truth_frame.astype(np.float64) / 255
    a = t[..., 3:4]
    bg = np.array(background, dtype=np.float64) / 255
    if linear:
        expected = linear_to_srgb(srgb_to_linear(t[..., :3]) * a + srgb_to_linear(bg) * (1 - a))
    else:
        expected = t[..., :3] * a + bg * (1 - a)
    return np.rint(expected * 255).astype(np.int64)


def truth_stats(rendered, truth_frame, background, linear):
    """AlphaClipTruth.Measure: the composite against truth.rgb * a + background * (1 - a)."""
    err = rendered[..., :3].astype(np.int64) - truth_composite(truth_frame, background, linear)
    edge = (truth_frame[..., 3] >= 13) & (truth_frame[..., 3] <= 242)
    return {"count": err.size, "sum_abs": float(np.abs(err).sum()), "max": int(np.abs(err).max()),
            "edge_count": int(edge.sum()) * 3, "edge_sum": float(err[edge].sum())}


def add_stats(total, s):
    if total is None:
        return dict(s)
    out = {k: total[k] + s[k] for k in ("count", "sum_abs", "edge_count", "edge_sum")}
    out["max"] = max(total["max"], s["max"])
    return out


def diff(a, b):
    d = np.abs(a.astype(np.int64) - b.astype(np.int64))
    return int(d.max()), float(d.mean())


def write_png(path, pixels):
    """An (h, w, 3) or (h, w, 4) uint8 array as an 8-bit RGB / RGBA PNG."""
    h, w, channels = pixels.shape
    rows = b"".join(b"\x00" + pixels[r].tobytes() for r in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2 if channels == 3 else 6, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def read_png(path):
    """An 8-bit RGB or RGBA PNG without interlacing (what ffmpeg and write_png produce) as an (h, w, channels) array."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(path + ": not a PNG")
    at, idat, header = 8, b"", None
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        at += 12 + length
    w, h, depth, colour, _, _, interlace = header
    if depth != 8 or colour not in (2, 6) or interlace != 0:
        raise ValueError(path + ": only 8-bit RGB / RGBA without interlacing is read")
    n = 3 if colour == 2 else 4
    raw = np.frombuffer(zlib.decompress(idat), dtype=np.uint8).reshape(h, 1 + w * n)
    out = np.zeros((h, w * n), dtype=np.uint8)
    zero = np.zeros(w * n, dtype=np.int64)
    for row in range(h):
        kind = int(raw[row, 0])
        line = raw[row, 1:].astype(np.int64)
        up = out[row - 1].astype(np.int64) if row else zero
        if kind == 0:
            cur = line
        elif kind == 2:
            cur = line + up
        else:  # 1, 3 and 4 depend on the pixel to the left: one pixel at a time
            cur = np.zeros(w * n, dtype=np.int64)
            for i in range(w * n):
                left = cur[i - n] if i >= n else 0
                if kind == 1:
                    pred = left
                elif kind == 3:
                    pred = (left + up[i]) // 2
                else:
                    upleft = up[i - n] if i >= n else 0
                    pa, pb, pc = abs(up[i] - upleft), abs(left - upleft), abs(left + up[i] - 2 * upleft)
                    pred = left if (pa <= pb and pa <= pc) else (up[i] if pb <= pc else upleft)
                cur[i] = (line[i] + pred) & 255
        out[row] = cur & 255
    return out.reshape(h, w, n)
