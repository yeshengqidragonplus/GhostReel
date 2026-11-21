// AlphaClipStream: a VP9 / WebM clip (with or without transparency) as a Godot VideoStream, so the engine's own
// VideoStreamPlayer node plays it. AlphaClipStreamLoader makes the ResourceLoader hand out one for a `.webm` path.
#pragma once

#include <godot_cpp/classes/resource_format_loader.hpp>
#include <godot_cpp/classes/video_stream.hpp>
#include <godot_cpp/classes/video_stream_playback.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/string_name.hpp>
#include <godot_cpp/variant/variant.hpp>

namespace alphaclip_godot {

class AlphaClipStream : public godot::VideoStream {
  GDCLASS(AlphaClipStream, godot::VideoStream)

 public:
  enum Matrix { MATRIX_BT601 = 0, MATRIX_BT709 = 1 };
  enum ChromaSiting { CHROMA_LEFT = 0, CHROMA_CENTER = 1 };

  godot::Ref<godot::VideoStreamPlayback> _instantiate_playback() override;

  // Seamless looping inside the core (the clock never jumps back and the stream never ends). VideoStreamPlayer's
  // own `loop` works too: it restarts the clip after it ended, which shows the last frame a moment longer.
  void set_loop(bool p_loop);
  bool get_loop() const { return loop_; }
  // The sidecar metadata as text. Empty: the file next to the clip (clip.webm -> clip.acmeta.json), if there is one.
  void set_sidecar(const godot::String& p_json);
  godot::String get_sidecar() const { return sidecar_; }
  // What applies when the sidecar names no matrix / range (a sidecar's own values always win).
  void set_default_matrix(Matrix p_matrix);
  Matrix get_default_matrix() const { return default_matrix_; }
  void set_default_full_range(bool p_full);
  bool get_default_full_range() const { return default_full_range_; }
  void set_chroma_siting(ChromaSiting p_siting);
  ChromaSiting get_chroma_siting() const { return chroma_siting_; }

  // Why the last playback a player asked for plays nothing ("" when the clip was opened, or when no file is set).
  godot::String get_last_error() const { return last_error_; }

  static godot::String get_core_version();
  // Counters for tests: objects alive right now.
  static godot::Dictionary get_live_counts();

 protected:
  static void _bind_methods();

 private:
  bool loop_ = false;
  godot::String sidecar_;
  Matrix default_matrix_ = MATRIX_BT709;
  bool default_full_range_ = false;
  ChromaSiting chroma_siting_ = CHROMA_LEFT;
  godot::String last_error_;
  // The clip's bytes, read once per file and shared by every playback of this stream.
  godot::PackedByteArray data_;
  godot::String data_file_;
};

class AlphaClipStreamLoader : public godot::ResourceFormatLoader {
  GDCLASS(AlphaClipStreamLoader, godot::ResourceFormatLoader)

 public:
  godot::PackedStringArray _get_recognized_extensions() const override;
  bool _handles_type(const godot::StringName& p_type) const override;
  godot::String _get_resource_type(const godot::String& p_path) const override;
  godot::Variant _load(const godot::String& p_path, const godot::String& p_original_path, bool p_use_sub_threads,
                       int32_t p_cache_mode) const override;

 protected:
  static void _bind_methods() {}
};

}  // namespace alphaclip_godot

VARIANT_ENUM_CAST(alphaclip_godot::AlphaClipStream::Matrix);
VARIANT_ENUM_CAST(alphaclip_godot::AlphaClipStream::ChromaSiting);
