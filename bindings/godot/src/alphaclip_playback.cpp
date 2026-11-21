#include "alphaclip_playback.h"

#include <atomic>
#include <cmath>

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

using namespace godot;

namespace alphaclip_godot {

namespace {
std::atomic<int64_t> g_live{0};
std::atomic<int64_t> g_players{0};
}  // namespace

AlphaClipStreamPlayback::AlphaClipStreamPlayback() { g_live.fetch_add(1); }

AlphaClipStreamPlayback::~AlphaClipStreamPlayback() {
  close();
  g_live.fetch_sub(1);
}

int64_t AlphaClipStreamPlayback::live_count() { return g_live.load(); }
int64_t AlphaClipStreamPlayback::open_player_count() { return g_players.load(); }

void AlphaClipStreamPlayback::close() {
  if (player_ != nullptr) {
    ac_close(player_);  // stops and joins the decode thread
    player_ = nullptr;
    g_players.fetch_sub(1);
  }
  started_ = playing_ = paused_ = rewind_ = failed_ = false;
  time_ = 0.0;
}

String AlphaClipStreamPlayback::open(const PackedByteArray& data, const String& meta_json, bool loop,
                                     const ColorDefaults& defaults) {
  close();
  texture_.unref();
  data_ = data;  // shares the stream's buffer (copy on write), and keeps it alive for the core
  if (data_.size() == 0) {
    return "the clip is empty";
  }
  const CharString meta = meta_json.utf8();
  ac_player* player = nullptr;
  ac_status st = ac_open_memory(data_.ptr(), static_cast<size_t>(data_.size()),
                                meta_json.is_empty() ? nullptr : meta.get_data(), &player);
  if (st != AC_OK) {
    data_ = PackedByteArray();
    return String::utf8(ac_last_error(nullptr));
  }
  player_ = player;
  g_players.fetch_add(1);
  st = ac_get_info(player_, &info_);
  const uint8_t* lut = nullptr;
  int32_t lut_w = 0, lut_h = 0;
  if (st == AC_OK && info_.alpha_mode == AC_ALPHA_KEYED) {
    st = ac_get_lut(player_, &lut, &lut_w, &lut_h);
  }
  if (st != AC_OK) {
    const String text = String::utf8(ac_last_error(player_));
    close();
    data_ = PackedByteArray();
    return text;
  }
  loop_ = loop;
  ac_set_loop(player_, loop ? 1 : 0);
  texture_.instantiate();
  texture_->setup(info_, lut, lut_w, lut_h, defaults);
  return String();
}

void AlphaClipStreamPlayback::_play() {
  if (player_ == nullptr) {
    return;
  }
  if (!playing_) {
    // Playing continues at the current position: 0 after a stop or after the end of the clip, or where the last
    // seek went.
    if (rewind_ || failed_) {
      time_ = 0.0;
      ac_seek(player_, 0);  // also clears a decode failure
      rewind_ = failed_ = false;
    }
    if (!started_) {
      // The decode thread is started by the first play, so a clip that is only assigned (an editor scene, a
      // player that never plays) costs no thread and no decoded frames.
      if (ac_start(player_) != AC_OK) {
        UtilityFunctions::push_error("AlphaClip: ", String::utf8(ac_last_error(player_)));
        failed_ = true;
        return;
      }
      started_ = true;
    }
  }
  playing_ = true;
  paused_ = false;
}

void AlphaClipStreamPlayback::_stop() {
  // Like the engine's own video playback: stopping goes back to the start. The last picture stays in the texture;
  // the core is repositioned by the next play (or by a seek before it).
  if (playing_ || time_ > 0.0) {
    rewind_ = true;
  }
  playing_ = false;
  paused_ = false;
  time_ = 0.0;
}

bool AlphaClipStreamPlayback::_is_playing() const { return playing_; }
void AlphaClipStreamPlayback::_set_paused(bool p_paused) { paused_ = p_paused; }
bool AlphaClipStreamPlayback::_is_paused() const { return paused_; }

double AlphaClipStreamPlayback::_get_length() const { return static_cast<double>(info_.duration_us) / 1e6; }

double AlphaClipStreamPlayback::_get_playback_position() const {
  if (loop_ && info_.loop_period_us > 0) {
    return std::fmod(time_, static_cast<double>(info_.loop_period_us) / 1e6);
  }
  return time_;
}

void AlphaClipStreamPlayback::_seek(double p_time) {
  if (player_ == nullptr) {
    return;
  }
  const double length = _get_length();
  time_ = p_time < 0.0 ? 0.0 : (length > 0.0 && p_time > length ? length : p_time);
  ac_seek(player_, static_cast<int64_t>(std::llround(time_ * 1e6)));
  failed_ = false;
  rewind_ = false;
}

void AlphaClipStreamPlayback::_set_audio_track(int32_t p_idx) {}
Ref<Texture2D> AlphaClipStreamPlayback::_get_texture() const { return texture_; }
int32_t AlphaClipStreamPlayback::_get_channels() const { return 0; }  // no audio
int32_t AlphaClipStreamPlayback::_get_mix_rate() const { return 0; }

void AlphaClipStreamPlayback::_update(double p_delta) {
  if (player_ == nullptr || !playing_ || paused_) {
    return;
  }
  time_ += p_delta;
  const int64_t clock_us = static_cast<int64_t>(std::llround(time_ * 1e6));
  ac_frame frame;
  const ac_status st = ac_acquire_frame(player_, clock_us, &frame);
  if (st == AC_OK) {
    texture_->upload(frame);
    ac_release_frame(player_, &frame);
  } else if (st == AC_END) {
    // Every frame has been shown; the last one stays up for its own duration.
    if (clock_us >= info_.loop_period_us) {
      playing_ = false;
      rewind_ = true;
      time_ = 0.0;
    }
  } else if (st != AC_AGAIN) {
    UtilityFunctions::push_error("AlphaClip: playback stopped: ", String::utf8(ac_last_error(player_)));
    playing_ = false;
    failed_ = true;
  }
}

void AlphaClipStreamPlayback::_bind_methods() {}

}  // namespace alphaclip_godot
