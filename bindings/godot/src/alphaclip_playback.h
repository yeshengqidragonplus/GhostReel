// AlphaClipStreamPlayback: what a VideoStreamPlayer drives. It owns one core player (ac_player) and the texture the
// frames are shown in. The clock is the one VideoStreamPlayer supplies: the sum of the deltas passed to _update().
#pragma once

#include <godot_cpp/classes/texture2d.hpp>
#include <godot_cpp/classes/video_stream_playback.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/string.hpp>

#include "alphaclip.h"
#include "alphaclip_texture.h"

namespace alphaclip_godot {

class AlphaClipStreamPlayback : public godot::VideoStreamPlayback {
  GDCLASS(AlphaClipStreamPlayback, godot::VideoStreamPlayback)

 public:
  AlphaClipStreamPlayback();
  ~AlphaClipStreamPlayback() override;

  // Opens the clip (`data` is kept alive by this object: the core does not copy it). Returns "" or the error text.
  godot::String open(const godot::PackedByteArray& data, const godot::String& meta_json, bool loop,
                     const ColorDefaults& defaults);

  void _stop() override;
  void _play() override;
  bool _is_playing() const override;
  void _set_paused(bool p_paused) override;
  bool _is_paused() const override;
  double _get_length() const override;
  double _get_playback_position() const override;
  void _seek(double p_time) override;
  void _set_audio_track(int32_t p_idx) override;
  godot::Ref<godot::Texture2D> _get_texture() const override;
  void _update(double p_delta) override;
  int32_t _get_channels() const override;
  int32_t _get_mix_rate() const override;

  static int64_t live_count();
  static int64_t open_player_count();

 protected:
  static void _bind_methods();

 private:
  void close();

  godot::PackedByteArray data_;
  ac_player* player_ = nullptr;
  ac_info info_{};
  godot::Ref<AlphaClipTexture> texture_;
  bool started_ = false;   // the decode thread runs (it is started by the first play)
  bool playing_ = false;
  bool paused_ = false;
  bool loop_ = false;
  bool rewind_ = false;    // the next play starts again at the first frame
  bool failed_ = false;
  double time_ = 0.0;      // seconds on the clip's clock
};

}  // namespace alphaclip_godot
