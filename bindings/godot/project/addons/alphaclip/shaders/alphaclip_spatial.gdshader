// AlphaClip in 3D: draws the picture of a playing clip (VideoStreamPlayer.get_video_texture(), an
// AlphaClipTexture) on a mesh, without lighting, blended over what is behind it.
//
// Usage: a ShaderMaterial with this shader on a quad; set `clip_texture` to the player's video texture.
//
// The texture holds PREMULTIPLIED colour as encoded (sRGB) values. That is why `clip_texture` has no source_color
// hint: the engine's own conversion would be applied to the premultiplied value, which darkens every soft edge
// (an ordinary transparent material with the texture as albedo shows exactly that). What ALBEDO has to be depends
// on the renderer:
//   * Forward+ and Mobile take a linear colour and blend in linear light: alpha is divided out, the colour is
//     converted to linear and multiplied by alpha again.
//   * The Compatibility renderer (OUTPUT_IS_SRGB) takes an ENCODED colour: it converts it to linear itself, and
//     encodes the fragment again before blending, so the blend happens on encoded values, as in 2D. The stored value
//     is passed on as it is. (That renderer's two conversions are approximations that do not cancel exactly: dark
//     values come out a few levels darker, for this texture as for any other.)
// This file is written by hand (it is a consumer of the picture, like the blend mode on a 2D node); the two shaders
// that MAKE the picture are generated from shaders/*.frag.glsl and compiled into the extension.
shader_type spatial;
render_mode unshaded, blend_premul_alpha, cull_disabled, shadows_disabled;

uniform sampler2D clip_texture : filter_linear, repeat_disable;

vec3 srgb_to_linear(vec3 c) {
	return mix(pow((c + 0.055) / 1.055, vec3(2.4)), c / 12.92, step(c, vec3(0.04045)));
}

void fragment() {
	vec4 c = texture(clip_texture, UV);
	if (OUTPUT_IS_SRGB) {
		ALBEDO = c.rgb;
	} else {
		ALBEDO = srgb_to_linear(clamp(c.rgb / max(c.a, 1e-4), 0.0, 1.0)) * c.a;
	}
	ALPHA = c.a;
}
