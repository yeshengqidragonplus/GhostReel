# Smallest possible check that the extension loads: prints the core's version and opens one clip.
#   godot --headless --path bindings/godot/project -s res://tests/smoke.gd -- <clip.webm>
extends SceneTree


func _init() -> void:
	var ok := ClassDB.class_exists("AlphaClipStream")
	print("class AlphaClipStream registered: ", ok)
	if ok:
		print("core version: ", ClassDB.class_call_static("AlphaClipStream", "get_core_version"))
		var args := OS.get_cmdline_user_args()
		if args.size() > 0:
			var stream: VideoStream = ResourceLoader.load(args[0])
			print("loaded: ", stream, " file=", stream.get_file() if stream else "")
	quit(0 if ok else 1)
