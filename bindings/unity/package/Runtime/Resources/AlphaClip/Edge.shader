// AlphaClip, the optional EDGE pass: it moves the edge of the picture inwards, softens it and removes isolated specks
// (sidecar "edge": shrink, feather, denoise). It only ever lowers alpha, and scales the colour of the same pixel with
// it. Hand-written Unity variant of shaders/alphaclip_edge.frag.glsl (see there for the arithmetic): keep the two equal
// line for line.
//
// When the pass is on, AlphaClipPlayer draws YuvToRgb with _LinearOutput = 0 into a temporary ARGB32 render texture
// that is NOT sRGB, and this shader reads it and writes Output.
//
// Inputs (set by AlphaClipPlayer):
//   _MainTex       what the first pass drew: premultiplied RGBA, encoded (not linear) values, point sampled, clamped
//   _EdgeWeights   xyz: ac_info.edge_weight, how the three erosions of alpha are mixed
//   _EdgeDenoise   ac_info.edge_denoise, 0..1
//   _LinearOutput  1 in a Linear colour-space project (Output is sRGB-encoded by the hardware)
// Output: PREMULTIPLIED RGBA (blend One OneMinusSrcAlpha).
Shader "Hidden/AlphaClip/Edge"
{
    Properties
    {
        _MainTex ("Picture", 2D) = "black" {}
    }
    SubShader
    {
        Cull Off
        ZWrite Off
        ZTest Always

        Pass
        {
            CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment frag
            #include "UnityCG.cginc"

            sampler2D _MainTex;
            float4 _MainTex_TexelSize;
            float4 _EdgeWeights;
            float _EdgeDenoise;
            float _LinearOutput;

            float3 SrgbToLinear(float3 c)
            {
                float3 lo = c / 12.92;
                float3 hi = pow((c + 0.055) / 1.055, 2.4);
                return lerp(hi, lo, step(c, 0.04045));
            }

            float Alpha(float2 uv, float dx, float dy)
            {
                return tex2Dlod(_MainTex, float4(uv + float2(dx, dy) * _MainTex_TexelSize.xy, 0, 0)).a;
            }

            float4 frag(v2f_img i) : SV_Target
            {
                float2 uv = i.uv;
                float4 c = tex2Dlod(_MainTex, float4(uv, 0, 0));
                float l1 = Alpha(uv, -1.0, 0.0);
                float r1 = Alpha(uv, 1.0, 0.0);
                float u1 = Alpha(uv, 0.0, -1.0);
                float d1 = Alpha(uv, 0.0, 1.0);
                float l2 = Alpha(uv, -2.0, 0.0);
                float r2 = Alpha(uv, 2.0, 0.0);
                float u2 = Alpha(uv, 0.0, -2.0);
                float d2 = Alpha(uv, 0.0, 2.0);
                float ul = Alpha(uv, -1.0, -1.0);
                float ur = Alpha(uv, 1.0, -1.0);
                float dl = Alpha(uv, -1.0, 1.0);
                float dr = Alpha(uv, 1.0, 1.0);

                float eC = min(c.a, min(min(l1, r1), min(u1, d1)));
                float eL = min(l1, min(min(l2, c.a), min(ul, dl)));
                float eR = min(r1, min(min(r2, c.a), min(ur, dr)));
                float eU = min(u1, min(min(u2, c.a), min(ul, ur)));
                float eD = min(d1, min(min(d2, c.a), min(dl, dr)));
                float e2 = min(eC, min(min(eL, eR), min(eU, eD)));
                float open = max(eC, max(max(eL, eR), max(eU, eD)));
                float e0 = lerp(c.a, open, _EdgeDenoise);
                float a = dot(_EdgeWeights.xyz, float3(e0, eC, e2));

                // The colour keeps its straight value: only its share (alpha) changes.
                float3 straight = saturate(c.rgb / max(c.a, 1e-4));
                if (_LinearOutput > 0.5)
                {
                    straight = SrgbToLinear(straight);
                }
                return float4(straight * a, a);
            }
            ENDCG
        }
    }
    Fallback Off
}
