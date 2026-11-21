# Behaviour of an AlphaClipStream in the engine's own VideoStreamPlayer: play, pause, seek, the end of the clip, both
# kinds of looping, stopping, errors, and that nothing is left behind. Run by m8_runner.gd; every check ends up in
# report.json as {ok, label, detail}.
#
# cfg: {clip, clip_frames, clip_seconds, keyed_clip, keyed_edge_meta, missing, truncated, garbage, cycles, soak_seconds}
extends Node

var _results: Array = []


func _check(ok: bool, label: String, detail: Variant = "") -> void:
	_results.append({"ok": ok, "label": label, "detail": str(detail)})


func _frames(n: int) -> void:
	for i in n:
		await get_tree().process_frame


func _wait(seconds: float) -> void:
	var t0 := Time.get_ticks_usec()
	while Time.get_ticks_usec() - t0 < int(seconds * 1e6):
		await get_tree().process_frame


func _player(stream: VideoStream) -> VideoStreamPlayer:
	var p := VideoStreamPlayer.new()
	p.process_mode = Node.PROCESS_MODE_PAUSABLE
	p.stream = stream
	add_child(p)
	return p


# Smallest and largest alpha of a picture.
func _alpha_range(image: Image) -> Vector2i:
	if image == null:
		return Vector2i(-1, -1)
	if image.get_format() != Image.FORMAT_RGBA8:
		image.convert(Image.FORMAT_RGBA8)
	var data := image.get_data()
	var lo := 255
	var hi := 0
	for i in range(3, data.size(), 4):
		lo = mini(lo, data[i])
		hi = maxi(hi, data[i])
	return Vector2i(lo, hi)


func _same_counts(a: Dictionary, b: Dictionary) -> bool:
	return a["playbacks"] == b["playbacks"] and a["core_players"] == b["core_players"] and a["textures"] == b["textures"]


func run(cfg: Dictionary) -> Array:
	process_mode = Node.PROCESS_MODE_ALWAYS
	var clip: String = cfg["clip"]
	var seconds: float = cfg["clip_seconds"]
	var frame := seconds / float(cfg["clip_frames"])
	await _frames(3)
	var base := AlphaClipStream.get_live_counts()

	# ---- loading
	var loaded: Resource = ResourceLoader.load(clip)
	_check(loaded is AlphaClipStream and loaded is VideoStream, "ResourceLoader gives an AlphaClipStream (a VideoStream) for a .webm path", loaded)
	_check(ResourceLoader.get_recognized_extensions_for_type("VideoStream").has("webm"), "the engine lists webm as a VideoStream extension")
	var stream := AlphaClipStream.new()
	stream.file = clip

	# ---- a player that has the stream but was never played
	var p := _player(stream)
	var tex := p.get_video_texture() as AlphaClipTexture
	_check(tex != null, "assigning the stream gives the player a texture at once", stream.get_last_error())
	if tex == null:
		return _results
	var info := tex.get_clip_info()
	_check(tex.get_size() == Vector2(info["content_width"], info["content_height"]) and tex.has_alpha() and info["alpha_mode"] == "native_alpha",
			"the texture has the picture's size and says it has alpha", [tex.get_size(), info])
	_check(absf(p.get_stream_length() - seconds) < 0.05, "the player reports the clip's length", p.get_stream_length())
	await _frames(3)
	_check(not p.is_playing() and tex.get_frames_shown() == 0 and _alpha_range(tex.get_image()) == Vector2i(0, 0),
			"before the first play nothing is decoded and the picture is fully transparent", [tex.get_frames_shown(), _alpha_range(tex.get_image())])
	var one := AlphaClipStream.get_live_counts()
	_check(one["playbacks"] == base["playbacks"] + 1 and one["core_players"] == base["core_players"] + 1 and one["textures"] == base["textures"] + 1,
			"one player holds one playback, one core player and one texture", [base, one])

	# ---- playing
	var finished := [0]
	p.finished.connect(func() -> void: finished[0] += 1)
	p.play()
	await _wait(0.5)
	var shown := tex.get_frames_shown()
	var pos := p.stream_position
	_check(p.is_playing() and pos > 0.35 and pos < 0.8, "after half a second of playing the position is about half a second", pos)
	_check(shown >= int(pos / frame) - 3 and shown <= int(pos / frame) + 2, "about one frame per frame time was shown", [shown, pos / frame])
	_check(tex.get_frame_pts() <= pos + 1e-6 and tex.get_frame_pts() > pos - 3.0 * frame, "the frame on screen is the one for the current position", [tex.get_frame_pts(), pos])
	_check(_alpha_range(tex.get_image()) == Vector2i(0, 255), "the picture has transparent and opaque pixels", _alpha_range(tex.get_image()))

	# ---- pause and resume
	p.paused = true
	await _frames(3)
	shown = tex.get_frames_shown()
	pos = p.stream_position
	await _wait(0.3)
	_check(tex.get_frames_shown() == shown and p.stream_position == pos and p.is_playing() and p.paused, "paused: no new frame, the position stands still", [tex.get_frames_shown() - shown, p.stream_position - pos])
	p.paused = false
	await _wait(0.3)
	_check(tex.get_frames_shown() > shown + 4 and p.stream_position > pos + 0.2, "resumed: frames and position move again", [tex.get_frames_shown() - shown, p.stream_position - pos])

	# ---- pausing the scene tree pauses the player
	shown = tex.get_frames_shown()
	get_tree().paused = true
	await _frames(3)
	shown = tex.get_frames_shown()
	await _wait(0.25)
	var stood := tex.get_frames_shown() == shown
	get_tree().paused = false
	await _wait(0.2)
	_check(stood and tex.get_frames_shown() > shown, "pausing the scene tree stops the frames, unpausing brings them back", [stood, tex.get_frames_shown() - shown])

	# ---- seek while playing
	var target := seconds * 0.75
	p.stream_position = target
	await _wait(0.2)
	_check(tex.get_frame_pts() >= target - frame and tex.get_frame_pts() < target + 0.4, "after a seek the frames come from the new position", [tex.get_frame_pts(), target])

	# ---- the end of the clip
	finished[0] = 0
	await _wait(seconds * 0.25 + 0.5)
	_check(finished[0] == 1 and not p.is_playing(), "at the end the player emits finished once and stops", [finished[0], p.is_playing()])
	_check(tex.get_frame_pts() > seconds - 1.5 * frame, "the last frame of the clip was shown", [tex.get_frame_pts(), seconds])
	_check(p.stream_position == 0.0, "after the end the position is back at 0 (as with the engine's own video playback)", p.stream_position)
	_check(_alpha_range(tex.get_image()) == Vector2i(0, 255), "the last picture stays in the texture")
	shown = tex.get_frames_shown()
	p.play()
	await _wait(0.25)
	_check(p.is_playing() and tex.get_frames_shown() > shown and tex.get_frame_pts() < 0.5, "playing again starts at the first frames", [tex.get_frames_shown() - shown, tex.get_frame_pts()])

	# ---- stop
	p.stop()
	_check(not p.is_playing() and p.stream_position == 0.0, "stop: not playing, position 0")
	shown = tex.get_frames_shown()
	await _wait(0.2)
	_check(tex.get_frames_shown() == shown, "stopped: no new frame")
	p.play()
	await _wait(0.2)
	_check(tex.get_frames_shown() > shown and tex.get_frame_pts() < 0.45, "play after stop starts at the beginning", tex.get_frame_pts())

	# ---- VideoStreamPlayer.loop: the player restarts the clip after its end
	p.stop()
	p.loop = true
	p.speed_scale = 4.0
	finished[0] = 0
	shown = tex.get_frames_shown()
	p.play()
	await _wait(seconds * 2.5 / 4.0)
	_check(p.is_playing() and finished[0] == 0 and tex.get_frames_shown() - shown > int(cfg["clip_frames"]) * 0.6,
			"the player's own loop setting keeps the clip playing past its end (4x speed, 2.5 passes)", [p.is_playing(), finished[0], tex.get_frames_shown() - shown])
	p.loop = false
	p.speed_scale = 1.0
	p.stop()

	# ---- the stream's loop setting: seamless, inside the core
	var looped := AlphaClipStream.new()
	looped.file = clip
	looped.loop = true
	var p2 := _player(looped)
	var tex2 := p2.get_video_texture() as AlphaClipTexture
	var finished2 := [0]
	p2.finished.connect(func() -> void: finished2[0] += 1)
	p2.speed_scale = 4.0
	p2.play()
	await _wait(seconds * 2.6 / 4.0)
	_check(p2.is_playing() and finished2[0] == 0, "stream.loop: the clip never ends", [p2.is_playing(), finished2[0]])
	_check(tex2.get_frame_pts() > seconds * 2.0 and p2.stream_position >= 0.0 and p2.stream_position < seconds + frame,
			"stream.loop: the frames' time keeps growing over the passes while the position stays inside one pass", [tex2.get_frame_pts(), p2.stream_position])
	p2.queue_free()

	# ---- changing a stream setting gives the player a new playback; the old texture stays valid
	var before := p.get_video_texture()
	stream.default_full_range = true
	var after := p.get_video_texture()
	_check(after != null and after != before, "changing a setting of the stream makes the player take a new playback")
	_check(_alpha_range(before.get_image()) == Vector2i(0, 255), "the texture of the old playback still holds its last picture")
	stream.default_full_range = false
	before = null
	after = null
	tex = p.get_video_texture() as AlphaClipTexture

	# ---- two players, one stream
	var p3 := _player(stream)
	var tex3 := p3.get_video_texture() as AlphaClipTexture
	p.play()
	p3.play()
	p3.stream_position = seconds * 0.5
	await _wait(0.3)
	_check(tex3 != tex and tex.get_frames_shown() > 3 and tex3.get_frames_shown() > 3 and tex3.get_frame_pts() > tex.get_frame_pts() + seconds * 0.3,
			"two players that share one stream play independently", [tex.get_frame_pts(), tex3.get_frame_pts()])
	p3.queue_free()

	# ---- a texture that outlives its player
	var kept: Texture2D = p.get_video_texture()
	tex = null
	tex2 = null
	tex3 = null
	p.free()
	await _frames(4)
	var now := AlphaClipStream.get_live_counts()
	_check(now["playbacks"] == base["playbacks"] and now["core_players"] == base["core_players"] and now["textures"] == base["textures"] + 1,
			"freeing the players closes their core players; a texture somebody still holds stays", now)
	_check(_alpha_range(kept.get_image()) == Vector2i(0, 255), "that texture still shows the last picture")
	kept = null
	await _frames(2)
	_check(_same_counts(AlphaClipStream.get_live_counts(), base), "letting go of it frees the rest", AlphaClipStream.get_live_counts())

	# ---- a keyed clip with an edge pass
	var keyed := AlphaClipStream.new()
	keyed.file = cfg["keyed_clip"]
	keyed.sidecar = cfg["keyed_edge_meta"]
	var p4 := _player(keyed)
	var tex4 := p4.get_video_texture() as AlphaClipTexture
	_check(tex4 != null and tex4.has_edge_pass() and tex4.get_clip_info()["alpha_mode"] == "keyed", "a keyed clip whose sidecar asks for the edge pass gets both", keyed.get_last_error())
	if tex4 != null:
		p4.play()
		await _wait(0.4)
		_check(tex4.get_frames_shown() > 5 and _alpha_range(tex4.get_image()) == Vector2i(0, 255) and tex4.get_first_pass_image() != null,
				"it plays, and the keyed picture has transparent and opaque pixels", [tex4.get_frames_shown(), _alpha_range(tex4.get_image())])
	tex4 = null
	p4.free()

	# ---- things that must fail cleanly
	var bad := [
		["a file that does not exist", cfg["missing"], ""],
		["a file that is not WebM", cfg["garbage"], ""],
		["a sidecar that is not JSON", clip, "{"],
		["a sidecar of an unknown schema", clip, "{\"schema\": 2, \"alpha_mode\": \"opaque\"}"],
		["a sidecar that contradicts the file (packed_right on a clip with an alpha stream)", clip, "{\"schema\": 1, \"alpha_mode\": \"packed_right\", \"content_size\": [160, 180]}"],
	]
	for case: Array in bad:
		var s := AlphaClipStream.new()
		s.file = case[1]
		if case[2] != "":
			s.sidecar = case[2]
		var q := _player(s)
		q.play()
		await _frames(2)
		_check(q.get_video_texture() == null and not q.is_playing() and s.get_last_error() != "", "%s: nothing plays, an error text, no crash" % case[0], s.get_last_error())
		q.free()
	# A clip cut off in the middle: either it is refused, or it plays what is there and stops.
	var cut := AlphaClipStream.new()
	cut.file = cfg["truncated"]
	var pc := _player(cut)
	var texc := pc.get_video_texture() as AlphaClipTexture
	if texc != null:
		pc.speed_scale = 4.0
		pc.play()
		await _wait(seconds / 4.0 + 0.6)
		_check(not pc.is_playing(), "a clip cut off in the middle: plays what is there (%d frames) and stops" % texc.get_frames_shown(), texc.get_frames_shown())
	else:
		_check(cut.get_last_error() != "", "a clip cut off in the middle is refused with an error text", cut.get_last_error())
	texc = null
	pc.free()
	var empty := AlphaClipStream.new()
	var pe := _player(empty)
	pe.play()
	_check(pe.get_video_texture() == null and not pe.is_playing() and empty.get_last_error() == "", "a stream without a file: plays nothing, and that is not an error")
	pe.free()
	await _frames(3)
	_check(_same_counts(AlphaClipStream.get_live_counts(), base), "the failed opens left nothing behind", AlphaClipStream.get_live_counts())

	# ---- create and destroy, many times
	var cycles := int(cfg.get("cycles", 300))
	await _frames(5)
	var mem0 := RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TEXTURE_MEM_USED)
	for i in cycles:
		var q := _player(keyed if i % 5 == 4 else stream)
		q.play()
		if i % 4 == 0:
			await get_tree().process_frame   # some are destroyed while their decode thread is busy, some right away
		q.free()
	await _frames(6)
	var mem1 := RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TEXTURE_MEM_USED)
	_check(_same_counts(AlphaClipStream.get_live_counts(), base), "%d players created, played and destroyed: every playback, core player and texture is gone" % cycles, AlphaClipStream.get_live_counts())
	_check(absi(mem1 - mem0) <= 64 * 1024, "the renderer's texture memory is back where it was (%d -> %d bytes)" % [mem0, mem1], mem1 - mem0)

	# ---- a long loop: frames keep coming at the right rate and nothing grows
	var soak := float(cfg.get("soak_seconds", 0.0))
	if soak > 0.0:
		var speed := 4.0
		var ls := AlphaClipStream.new()
		ls.file = clip
		ls.loop = true
		var pl := _player(ls)
		var tl := pl.get_video_texture() as AlphaClipTexture
		pl.speed_scale = speed
		pl.play()
		await _wait(1.0)
		var static0 := OS.get_static_memory_usage()
		var texture0 := RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TEXTURE_MEM_USED)
		var shown0 := tl.get_frames_shown()
		var pts0 := tl.get_frame_pts()
		var t0 := Time.get_ticks_usec()
		await _wait(soak)
		var elapsed := float(Time.get_ticks_usec() - t0) / 1e6
		var frames := tl.get_frames_shown() - shown0
		var expected := (tl.get_frame_pts() - pts0) / frame
		var static1 := OS.get_static_memory_usage()
		var texture1 := RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TEXTURE_MEM_USED)
		_check(pl.is_playing() and absf((tl.get_frame_pts() - pts0) - elapsed * speed) < 0.5,
				"looping for %.0f s at %.0fx: the clip's clock follows the engine's (%.1f s of clip in %.1f s)" % [soak, speed, tl.get_frame_pts() - pts0, elapsed],
				[tl.get_frame_pts() - pts0, elapsed * speed])
		_check(frames >= int(expected * 0.98) and frames <= int(expected) + 1,
				"looping: %d of %d frames were shown (at least 98%%)" % [frames, int(expected)], [frames, expected])
		_check(texture1 == texture0 and absi(static1 - static0) <= 256 * 1024,
				"looping: texture memory unchanged, the engine's own memory steady (%+d bytes)" % (static1 - static0), [texture1 - texture0, static1 - static0])
		tl = null
		pl.free()
		await _frames(3)
		_check(_same_counts(AlphaClipStream.get_live_counts(), base), "after the loop everything is released")
	return _results
