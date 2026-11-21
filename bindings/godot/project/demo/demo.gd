# AlphaClip demo: transparent video in Godot, three ways.
#
#   left          a clip with real transparency (WebM alpha) in a VideoStreamPlayer, over a moving checkerboard
#   top right     a green-screen clip, keyed while it plays (its sidecar holds the key colour)
#   bottom right  the left clip's picture on a quad in 3D (addons/alphaclip/shaders/alphaclip_spatial.gdshader)
#
# What a scene has to do is in _add_player(): load the .webm as a stream, give the player the blend mode
# "Premult Alpha", play. The scene is built in code so that all of it can be read in one place.
#
# For the tests:  godot --path bindings/godot/project -- --screenshot <file.png> [--after <seconds>]
extends Control

const NATIVE_CLIP := "res://demo/clips/native_premul.webm"
const KEYED_CLIP := "res://demo/clips/keyed_green_warm.webm"

const CHECKER_SHADER := """
shader_type canvas_item;
uniform float cell = 24.0;
uniform vec2 offset = vec2(0.0);
void fragment() {
	vec2 p = floor((FRAGCOORD.xy + offset) / cell);
	float odd = mod(p.x + p.y, 2.0);
	COLOR = vec4(mix(vec3(0.82, 0.84, 0.88), vec3(0.42, 0.50, 0.66), odd), 1.0);
}
"""

var _checker: ShaderMaterial
var _quad: MeshInstance3D
var _time := 0.0
var _screenshot := ""
var _screenshot_after := 1.5


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	for i in args.size():
		if args[i] == "--screenshot" and i + 1 < args.size():
			_screenshot = args[i + 1]
		elif args[i] == "--after" and i + 1 < args.size():
			_screenshot_after = float(args[i + 1])
	if _screenshot != "":
		get_window().set_flag(Window.FLAG_NO_FOCUS, true)

	# Something to see through the video: a checkerboard that moves.
	var back := ColorRect.new()
	back.set_anchors_preset(Control.PRESET_FULL_RECT)
	_checker = ShaderMaterial.new()
	var shader := Shader.new()
	shader.code = CHECKER_SHADER
	_checker.shader = shader
	back.material = _checker
	add_child(back)

	var native := _add_player(NATIVE_CLIP, Rect2(24, 96, 560, 315), "native_alpha  --  WebM with an alpha stream, in a VideoStreamPlayer")
	_add_player(KEYED_CLIP, Rect2(616, 40, 320, 180), "keyed  --  a green-screen clip, keyed while it plays")
	_add_3d(native.get_video_texture(), Rect2(616, 300, 320, 200), "3D  --  the left picture on a quad")


func _add_player(clip: String, rect: Rect2, caption: String) -> VideoStreamPlayer:
	# 1. A .webm file loads as an AlphaClipStream; the sidecar next to it (clip.acmeta.json) says how its
	#    transparency is stored.
	var stream := load(clip) as AlphaClipStream
	stream.loop = true   # seamless looping inside the decoder
	# 2. The engine's own player node.
	var player := VideoStreamPlayer.new()
	player.stream = stream
	player.expand = true
	player.position = rect.position
	player.size = rect.size
	# 3. The picture is premultiplied: draw it with the blend mode "Premult Alpha" (in the editor: Material ->
	#    New CanvasItemMaterial -> Blend Mode). Without it soft edges get a dark rim.
	var material := CanvasItemMaterial.new()
	material.blend_mode = CanvasItemMaterial.BLEND_MODE_PREMULT_ALPHA
	player.material = material
	add_child(player)
	player.play()
	_caption(caption, rect.position + Vector2(0, rect.size.y + 4))
	return player


func _add_3d(texture: Texture2D, rect: Rect2, caption: String) -> void:
	var container := SubViewportContainer.new()
	container.position = rect.position
	container.size = rect.size
	container.stretch = true
	add_child(container)
	var viewport := SubViewport.new()
	viewport.own_world_3d = true
	container.add_child(viewport)

	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color(0.10, 0.12, 0.16)
	var camera := Camera3D.new()
	camera.environment = environment
	camera.position = Vector3(0, 0, 1.25)
	viewport.add_child(camera)

	# An opaque box behind the quad, to see that the quad is transparent where the clip is.
	var box := MeshInstance3D.new()
	var box_mesh := BoxMesh.new()
	box_mesh.size = Vector3(0.7, 0.7, 0.7)
	box.mesh = box_mesh
	var box_material := StandardMaterial3D.new()
	box_material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	box_material.albedo_color = Color(0.95, 0.55, 0.15)
	box.material_override = box_material
	box.position = Vector3(0.1, 0, -0.9)
	box.rotation = Vector3(0.5, 0.6, 0.0)
	viewport.add_child(box)

	_quad = MeshInstance3D.new()
	var quad_mesh := QuadMesh.new()
	quad_mesh.size = Vector2(1.92, 1.08)
	_quad.mesh = quad_mesh
	var material := ShaderMaterial.new()
	material.shader = load("res://addons/alphaclip/shaders/alphaclip_spatial.gdshader")
	material.set_shader_parameter("clip_texture", texture)
	_quad.material_override = material
	viewport.add_child(_quad)
	_caption(caption, rect.position + Vector2(0, rect.size.y + 4))


func _caption(text: String, at: Vector2) -> void:
	var label := Label.new()
	label.text = text
	label.position = at
	label.add_theme_font_size_override("font_size", 13)
	label.add_theme_color_override("font_color", Color(0.05, 0.06, 0.08))
	add_child(label)


func _process(delta: float) -> void:
	_time += delta
	_checker.set_shader_parameter("offset", Vector2(_time * 30.0, _time * 12.0))
	if _quad != null:
		_quad.rotation.y = sin(_time * 0.8) * 0.6
	if _screenshot != "" and _time >= _screenshot_after:
		var path := _screenshot
		_screenshot = ""
		await RenderingServer.frame_post_draw
		get_viewport().get_texture().get_image().save_png(path)
		get_tree().quit(0)
