# Test runner of the AlphaClip GDExtension. core/tests/test_godot.py starts it and judges what it writes:
#
#   godot --path bindings/godot/project res://tests/m8_runner.tscn -- --jobs <jobs.json> --out <dir>
#
# It needs a real renderer (not --headless: the dummy renderer draws nothing), so a small window appears while it runs.
#
# jobs.json: {"pictures": [job...], "spatial": [job...], "behaviour": {...} | null}
# A picture job is what core/tests/test_preview.py gives the preview page:
#   {name, clip (absolute path), meta (sidecar text or null), at_us, default_matrix, default_full_range, chroma_shift,
#    want_output, want_pre, scene: null | {bg: [r,g,b], blend: "premultiplied"|"straight", zoom, filter}}
# For each job the clip is played by a VideoStreamPlayer inside a SubViewport over a plain background; the picture
# (premultiplied RGBA), the composite and, with an edge pass, the first pass are written as raw RGBA, rows top first:
#   <out>/<name>.output.rgba   <out>/<name>.scene.rgba   <out>/<name>.pre.rgba
# A spatial job {name, clip, meta, at_us, bg, material: "alphaclip"|"standard"} draws the picture on a quad that
# fills an orthogonal 3D camera's view exactly, over a background colour, with
# addons/alphaclip/shaders/alphaclip_spatial.gdshader or (the control) with a StandardMaterial3D that takes the
# texture as an ordinary transparent albedo texture:  <out>/<name>.spatial.rgba
# <out>/report.json says what happened.
extends Node

var _out_dir := ""
var _report := {"errors": [], "pictures": {}, "behaviour": []}


func _ready() -> void:
	# Stay out of the way: no focus, no vertical sync (the run takes a few seconds instead of half a minute).
	get_window().set_flag(Window.FLAG_NO_FOCUS, true)
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	var args := OS.get_cmdline_user_args()
	var jobs_path := ""
	var i := 0
	while i < args.size():
		if args[i] == "--jobs" and i + 1 < args.size():
			jobs_path = args[i + 1]
			i += 1
		elif args[i] == "--out" and i + 1 < args.size():
			_out_dir = args[i + 1]
			i += 1
		i += 1
	if jobs_path == "" or _out_dir == "":
		push_error("usage: -- --jobs <jobs.json> --out <dir>")
		get_tree().quit(2)
		return
	DirAccess.make_dir_recursive_absolute(_out_dir)
	var jobs: Variant = JSON.parse_string(FileAccess.get_file_as_string(jobs_path))
	if typeof(jobs) != TYPE_DICTIONARY:
		push_error("cannot read " + jobs_path)
		get_tree().quit(2)
		return
	_report["engine"] = Engine.get_version_info()["string"]
	_report["rendering_method"] = RenderingServer.get_current_rendering_method()
	_report["rendering_driver"] = RenderingServer.get_current_rendering_driver_name()
	_report["adapter"] = RenderingServer.get_video_adapter_name()
	_report["core"] = AlphaClipStream.get_core_version()
	_report["counts_start"] = AlphaClipStream.get_live_counts()
	await get_tree().process_frame
	for job: Dictionary in jobs.get("pictures", []):
		await _picture(job)
	for job: Dictionary in jobs.get("spatial", []):
		await _spatial(job)
	var behaviour: Variant = jobs.get("behaviour")
	if typeof(behaviour) == TYPE_DICTIONARY:
		var b := preload("res://tests/m8_behaviour.gd").new()
		add_child(b)
		_report["behaviour"] = await b.run(behaviour)
		b.queue_free()
	for n in 4:
		await get_tree().process_frame
	_report["counts_end"] = AlphaClipStream.get_live_counts()
	_report["finished"] = true
	var f := FileAccess.open(_out_dir.path_join("report.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(_report, " "))
	f.close()
	get_tree().quit(0)


func _fail(text: String) -> void:
	(_report["errors"] as Array).append(text)
	push_warning(text)


func _save(image: Image, path: String) -> Vector2i:
	if image == null:
		return Vector2i.ZERO
	if image.get_format() != Image.FORMAT_RGBA8:
		image.convert(Image.FORMAT_RGBA8)
	var f := FileAccess.open(path, FileAccess.WRITE)
	f.store_buffer(image.get_data())
	f.close()
	return image.get_size()


static func make_stream(job: Dictionary) -> AlphaClipStream:
	var stream := AlphaClipStream.new()
	stream.file = job["clip"]
	if job.get("meta") != null:
		stream.sidecar = job["meta"]
	stream.default_matrix = AlphaClipStream.MATRIX_BT601 if job.get("default_matrix", "bt709") == "bt601" else AlphaClipStream.MATRIX_BT709
	stream.default_full_range = job.get("default_full_range", false)
	stream.chroma_siting = AlphaClipStream.CHROMA_CENTER if float(job.get("chroma_shift", 0.25)) == 0.0 else AlphaClipStream.CHROMA_LEFT
	return stream


func _picture(job: Dictionary) -> void:
	var name: String = job["name"]
	var stream := make_stream(job)
	var player := VideoStreamPlayer.new()
	player.stream = stream
	var tex := player.get_video_texture() as AlphaClipTexture
	if tex == null:
		_fail("%s: no playback: %s" % [name, stream.get_last_error()])
		player.free()
		return
	var scene: Variant = job.get("scene")
	var zoom := 1
	var bg := Color.BLACK
	if typeof(scene) == TYPE_DICTIONARY:
		zoom = int(scene.get("zoom", 1))
		var c: Array = scene["bg"]
		bg = Color8(int(c[0]), int(c[1]), int(c[2]))
		if scene.get("blend", "premultiplied") == "premultiplied":
			# The picture is premultiplied: this is the one setting a user has to make on the player.
			var material := CanvasItemMaterial.new()
			material.blend_mode = CanvasItemMaterial.BLEND_MODE_PREMULT_ALPHA
			player.material = material
		player.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST if scene.get("filter", "linear") == "nearest" else CanvasItem.TEXTURE_FILTER_LINEAR
	var size := tex.get_size() * zoom
	var viewport := SubViewport.new()
	viewport.size = Vector2i(size)
	viewport.disable_3d = true
	viewport.transparent_bg = false
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	add_child(viewport)
	var back := ColorRect.new()
	back.color = bg
	back.size = size
	viewport.add_child(back)
	player.expand = true
	player.size = size
	viewport.add_child(player)

	# A stopped clock at the wanted time: the core delivers exactly the frame that is shown then.
	player.speed_scale = 0.0
	player.play()
	player.stream_position = float(job["at_us"]) / 1e6
	var deadline := Time.get_ticks_msec() + 15000
	while tex.get_frames_shown() < 1 and Time.get_ticks_msec() < deadline:
		await get_tree().process_frame
	if tex.get_frames_shown() < 1:
		_fail("%s: no frame arrived" % name)
	else:
		# The frame was uploaded during this frame's processing; it is on the graphics card after the next draw.
		await RenderingServer.frame_post_draw
		await RenderingServer.frame_post_draw
		var entry := {"pts_us": int(round(tex.get_frame_pts() * 1e6)), "frames_shown": tex.get_frames_shown(),
				"edge_pass": tex.has_edge_pass(), "width": tex.get_width(), "height": tex.get_height()}
		if job.get("want_output", true):
			_save(tex.get_image(), _out_dir.path_join(name + ".output.rgba"))
		if job.get("want_pre", false) and tex.has_edge_pass():
			_save(tex.get_first_pass_image(), _out_dir.path_join(name + ".pre.rgba"))
		if typeof(scene) == TYPE_DICTIONARY:
			var s := _save(viewport.get_texture().get_image(), _out_dir.path_join(name + ".scene.rgba"))
			entry["scene_width"] = s.x
			entry["scene_height"] = s.y
		(_report["pictures"] as Dictionary)[name] = entry
	viewport.queue_free()
	# queue_free takes effect at the end of a frame's processing, and this code runs after that (it was resumed by
	# the renderer's signal): two frames later the player and its playback are really gone.
	await get_tree().process_frame
	await get_tree().process_frame


func _spatial(job: Dictionary) -> void:
	var name: String = job["name"]
	var player := VideoStreamPlayer.new()
	player.stream = make_stream(job)
	player.visible = false   # only its texture is used
	add_child(player)
	var tex := player.get_video_texture() as AlphaClipTexture
	if tex == null:
		_fail("%s: no playback" % name)
		player.queue_free()
		return
	var size := Vector2i(tex.get_size())
	var viewport := SubViewport.new()
	viewport.size = size
	viewport.own_world_3d = true
	viewport.transparent_bg = false
	viewport.msaa_3d = Viewport.MSAA_DISABLED
	viewport.screen_space_aa = Viewport.SCREEN_SPACE_AA_DISABLED
	viewport.use_taa = false
	viewport.use_debanding = false
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	add_child(viewport)
	var c: Array = job["bg"]
	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color8(int(c[0]), int(c[1]), int(c[2]))
	environment.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	# One unit of height is the whole picture: the quad fills the view, one texel per pixel.
	var camera := Camera3D.new()
	camera.environment = environment
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	camera.size = 1.0
	camera.near = 0.05
	camera.far = 10.0
	camera.position = Vector3(0, 0, 1)
	viewport.add_child(camera)
	var quad := MeshInstance3D.new()
	var mesh := QuadMesh.new()
	mesh.size = Vector2(float(size.x) / float(size.y), 1.0)
	quad.mesh = mesh
	if job.get("material", "alphaclip") == "alphaclip":
		var material := ShaderMaterial.new()
		material.shader = load("res://addons/alphaclip/shaders/alphaclip_spatial.gdshader")
		material.set_shader_parameter("clip_texture", tex)
		quad.material_override = material
	else:
		var standard := StandardMaterial3D.new()
		standard.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		standard.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		standard.albedo_texture = tex
		quad.material_override = standard
	viewport.add_child(quad)

	player.speed_scale = 0.0
	player.play()
	player.stream_position = float(job["at_us"]) / 1e6
	var deadline := Time.get_ticks_msec() + 15000
	while tex.get_frames_shown() < 1 and Time.get_ticks_msec() < deadline:
		await get_tree().process_frame
	if tex.get_frames_shown() < 1:
		_fail("%s: no frame arrived" % name)
	else:
		for n in 3:
			await RenderingServer.frame_post_draw
		var s := _save(viewport.get_texture().get_image(), _out_dir.path_join(name + ".spatial.rgba"))
		(_report["pictures"] as Dictionary)[name] = {"pts_us": int(round(tex.get_frame_pts() * 1e6)), "width": tex.get_width(), "height": tex.get_height(),
				"spatial_width": s.x, "spatial_height": s.y}
	viewport.queue_free()
	player.queue_free()
	await get_tree().process_frame
	await get_tree().process_frame
