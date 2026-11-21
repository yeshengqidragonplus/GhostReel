#version 300 es
// AlphaClip master shader (GLSL ES 3.0), the optional EDGE pass: it moves the edge of the picture inwards, softens
// it and removes isolated specks (sidecar "edge": shrink, feather, denoise). It only ever lowers alpha, and scales the
// colour of the same pixel with it; it never invents colour.
//
// Like alphaclip_yuv_to_rgba.frag.glsl this is the "one source" of design section 8.3: the WebGL preview uses the
// file as it is, the Godot variant is generated from it by shaders/generate.py, the Unity variant
// (.../Resources/AlphaClip/Edge.shader) is written by hand and must be kept equal line for line;
// core/tests/test_preview.py compares what the preview and Unity draw.
//
// When the pass is on (ac_info.edge_weight[0] < 1 or ac_info.edge_denoise > 0, never for an opaque clip) the first
// pass is drawn with uLinearOutput = 0 into a plain RGBA8 target (NOT sRGB), and this pass reads that target and
// writes the final picture, converting to linear itself when the final target is sRGB-encoded.
//
// Texture:
//   uTex  what the first pass drew: premultiplied RGBA, encoded (not linear) values, RGBA8, never sRGB, NEAREST,
//         clamp to edge, the size of the picture
// Uniforms:
//   uTexel        1 / size of uTex
//   uEdgeWeights  ac_info.edge_weight: how the three erosions of alpha are mixed (see below)
//   uEdgeDenoise  ac_info.edge_denoise, 0..1
//   uLinearOutput as in the first pass: 1 when the render target is sRGB-encoded by the hardware
// Input:  vUv, picture coordinates, the centre of the pixel being drawn.
// Output: PREMULTIPLIED RGBA (blend One OneMinusSrcAlpha).
//
// The arithmetic. With A the alpha of the first pass and "cross" a pixel plus its four direct neighbours:
//   e1(q) = the smallest A in the cross around q              (alpha eroded by one pixel)
//   e2    = the smallest e1 in the cross around the pixel     (eroded by two pixels: 13 texels in all)
//   open  = the largest e1 in the cross around the pixel      (eroded, then grown back: a speck that holds no
//                                                              whole cross is gone, an edge is where it was)
//   e0    = mix(A, open, uEdgeDenoise)
//   alpha = w0 * e0 + w1 * e1 + w2 * e2
// The weights come from the core: they are the average of "erode by r pixels" for r from shrink to shrink +
// feather, so shrink moves the edge inwards and feather spreads the moved edge over that many further pixels.
precision highp float;
precision highp sampler2D;

uniform sampler2D uTex;  // filter: nearest
uniform vec2 uTexel;
uniform vec3 uEdgeWeights;
uniform float uEdgeDenoise;
uniform float uLinearOutput;

in vec2 vUv;
out vec4 oColor;

vec3 SrgbToLinear(vec3 c) {
  vec3 lo = c / 12.92;
  vec3 hi = pow((c + 0.055) / 1.055, vec3(2.4));
  return mix(hi, lo, step(c, vec3(0.04045)));
}

// A helper takes the coordinate as a parameter: Godot shows the built-in ones only to the entry point.
float Alpha(vec2 uv, float dx, float dy) {
  return textureLod(uTex, uv + vec2(dx, dy) * uTexel, 0.0).a;
}

void main() {
  vec4 c = textureLod(uTex, vUv, 0.0);
  float l1 = Alpha(vUv, -1.0, 0.0);
  float r1 = Alpha(vUv, 1.0, 0.0);
  float u1 = Alpha(vUv, 0.0, -1.0);
  float d1 = Alpha(vUv, 0.0, 1.0);
  float l2 = Alpha(vUv, -2.0, 0.0);
  float r2 = Alpha(vUv, 2.0, 0.0);
  float u2 = Alpha(vUv, 0.0, -2.0);
  float d2 = Alpha(vUv, 0.0, 2.0);
  float ul = Alpha(vUv, -1.0, -1.0);
  float ur = Alpha(vUv, 1.0, -1.0);
  float dl = Alpha(vUv, -1.0, 1.0);
  float dr = Alpha(vUv, 1.0, 1.0);

  float eC = min(c.a, min(min(l1, r1), min(u1, d1)));
  float eL = min(l1, min(min(l2, c.a), min(ul, dl)));
  float eR = min(r1, min(min(r2, c.a), min(ur, dr)));
  float eU = min(u1, min(min(u2, c.a), min(ul, ur)));
  float eD = min(d1, min(min(d2, c.a), min(dl, dr)));
  float e2 = min(eC, min(min(eL, eR), min(eU, eD)));
  float open = max(eC, max(max(eL, eR), max(eU, eD)));
  float e0 = mix(c.a, open, uEdgeDenoise);
  float a = dot(uEdgeWeights, vec3(e0, eC, e2));

  // The colour keeps its straight value: only its share (alpha) changes.
  vec3 straight = clamp(c.rgb / max(c.a, 1e-4), 0.0, 1.0);
  if (uLinearOutput > 0.5) {
    straight = SrgbToLinear(straight);
  }
  oColor = vec4(straight * a, a);
}
