#include "alphaclip_stream.h"

#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

#include "alphaclip.h"
#include "alphaclip_playback.h"
#include "alphaclip_texture.h"

using namespace godot;

namespace alphaclip_godot {

namespace {
// The core refuses a larger sidecar anyway; do not read an arbitrary file into memory first.
constexpr int64_t kMaxSidecarBytes = 64 * 1024;
}  // namespace

// Always returns a playback object. When the clip cannot be opened it is one that plays nothing and has no texture
// (the player then draws nothing); the reason is logged once and kept in last_error_. Returning null instead would
// only make the engine log a second, generic error for every such stream, including one that has no file yet.
Ref<VideoStreamPlayback> AlphaClipStream::_instantiate_playback() {
  last_error_ = String();
  Ref<AlphaClipStreamPlayback> playback;
  playback.instantiate();
  const String file = get_file();
  if (file.is_empty()) {
    return playback;  // nothing assigned yet: not an error
  }
  if (data_file_ != file || data_.size() == 0) {
    data_ = FileAccess::get_file_as_bytes(file);
    data_file_ = file;
    if (data_.size() == 0) {
      last_error_ = "cannot read " + file;
      UtilityFunctions::push_error("AlphaClip: ", last_error_);
      return playback;
    }
  }
  String meta = sidecar_;
  if (meta.is_empty()) {
    const String sidecar_path = file.get_basename() + ".acmeta.json";
    if (FileAccess::file_exists(sidecar_path)) {
      const PackedByteArray bytes = FileAccess::get_file_as_bytes(sidecar_path);
      if (bytes.size() > kMaxSidecarBytes) {
        last_error_ = sidecar_path + String(" is larger than 64 KiB");
        UtilityFunctions::push_error("AlphaClip: ", last_error_);
        return playback;
      }
      meta = String::utf8(reinterpret_cast<const char*>(bytes.ptr()), bytes.size());
    }
  }
  ColorDefaults defaults;
  defaults.bt709 = default_matrix_ == MATRIX_BT709;
  defaults.full_range = default_full_range_;
  defaults.chroma_left = chroma_siting_ == CHROMA_LEFT;

  const String error = playback->open(data_, meta, loop_, defaults);
  if (!error.is_empty()) {
    last_error_ = error;
    UtilityFunctions::push_error("AlphaClip: cannot open ", file, ": ", error);
  }
  return playback;
}

// A changed setting takes effect in a new playback; "changed" makes a VideoStreamPlayer that uses this stream
// create one.
void AlphaClipStream::set_loop(bool p_loop) {
  if (loop_ != p_loop) {
    loop_ = p_loop;
    emit_changed();
  }
}

void AlphaClipStream::set_sidecar(const String& p_json) {
  if (sidecar_ != p_json) {
    sidecar_ = p_json;
    emit_changed();
  }
}

void AlphaClipStream::set_default_matrix(Matrix p_matrix) {
  if (default_matrix_ != p_matrix) {
    default_matrix_ = p_matrix;
    emit_changed();
  }
}

void AlphaClipStream::set_default_full_range(bool p_full) {
  if (default_full_range_ != p_full) {
    default_full_range_ = p_full;
    emit_changed();
  }
}

void AlphaClipStream::set_chroma_siting(ChromaSiting p_siting) {
  if (chroma_siting_ != p_siting) {
    chroma_siting_ = p_siting;
    emit_changed();
  }
}

String AlphaClipStream::get_core_version() { return String::utf8(ac_version()); }

Dictionary AlphaClipStream::get_live_counts() {
  Dictionary d;
  d["playbacks"] = AlphaClipStreamPlayback::live_count();
  d["core_players"] = AlphaClipStreamPlayback::open_player_count();
  d["textures"] = AlphaClipTexture::live_count();
  return d;
}

void AlphaClipStream::_bind_methods() {
  ClassDB::bind_method(D_METHOD("set_loop", "loop"), &AlphaClipStream::set_loop);
  ClassDB::bind_method(D_METHOD("get_loop"), &AlphaClipStream::get_loop);
  ClassDB::bind_method(D_METHOD("set_sidecar", "json"), &AlphaClipStream::set_sidecar);
  ClassDB::bind_method(D_METHOD("get_sidecar"), &AlphaClipStream::get_sidecar);
  ClassDB::bind_method(D_METHOD("set_default_matrix", "matrix"), &AlphaClipStream::set_default_matrix);
  ClassDB::bind_method(D_METHOD("get_default_matrix"), &AlphaClipStream::get_default_matrix);
  ClassDB::bind_method(D_METHOD("set_default_full_range", "full_range"), &AlphaClipStream::set_default_full_range);
  ClassDB::bind_method(D_METHOD("get_default_full_range"), &AlphaClipStream::get_default_full_range);
  ClassDB::bind_method(D_METHOD("set_chroma_siting", "siting"), &AlphaClipStream::set_chroma_siting);
  ClassDB::bind_method(D_METHOD("get_chroma_siting"), &AlphaClipStream::get_chroma_siting);
  ClassDB::bind_method(D_METHOD("get_last_error"), &AlphaClipStream::get_last_error);
  ClassDB::bind_static_method("AlphaClipStream", D_METHOD("get_core_version"), &AlphaClipStream::get_core_version);
  ClassDB::bind_static_method("AlphaClipStream", D_METHOD("get_live_counts"), &AlphaClipStream::get_live_counts);

  ADD_PROPERTY(PropertyInfo(Variant::BOOL, "loop"), "set_loop", "get_loop");
  ADD_PROPERTY(PropertyInfo(Variant::STRING, "sidecar", PROPERTY_HINT_MULTILINE_TEXT), "set_sidecar", "get_sidecar");
  ADD_PROPERTY(PropertyInfo(Variant::INT, "default_matrix", PROPERTY_HINT_ENUM, "BT.601,BT.709"), "set_default_matrix",
               "get_default_matrix");
  ADD_PROPERTY(PropertyInfo(Variant::BOOL, "default_full_range"), "set_default_full_range", "get_default_full_range");
  ADD_PROPERTY(PropertyInfo(Variant::INT, "chroma_siting", PROPERTY_HINT_ENUM, "Left,Center"), "set_chroma_siting",
               "get_chroma_siting");

  BIND_ENUM_CONSTANT(MATRIX_BT601);
  BIND_ENUM_CONSTANT(MATRIX_BT709);
  BIND_ENUM_CONSTANT(CHROMA_LEFT);
  BIND_ENUM_CONSTANT(CHROMA_CENTER);
}

PackedStringArray AlphaClipStreamLoader::_get_recognized_extensions() const {
  PackedStringArray extensions;
  extensions.push_back("webm");
  return extensions;
}

bool AlphaClipStreamLoader::_handles_type(const StringName& p_type) const {
  return p_type == StringName("VideoStream") || p_type == StringName("AlphaClipStream");
}

String AlphaClipStreamLoader::_get_resource_type(const String& p_path) const {
  return p_path.get_extension().to_lower() == "webm" ? String("AlphaClipStream") : String();
}

Variant AlphaClipStreamLoader::_load(const String& p_path, const String& p_original_path, bool p_use_sub_threads,
                                     int32_t p_cache_mode) const {
  if (!FileAccess::file_exists(p_path)) {
    return ERR_FILE_NOT_FOUND;
  }
  // Like the engine's own video loader: the resource only remembers the file; the bytes are read and the clip is
  // checked when a player asks for a playback.
  Ref<AlphaClipStream> stream;
  stream.instantiate();
  stream->set_file(p_path);
  return stream;
}

}  // namespace alphaclip_godot
