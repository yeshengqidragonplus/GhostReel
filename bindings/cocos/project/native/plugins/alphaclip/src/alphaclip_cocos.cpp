// AlphaClip native plugin for Cocos Creator 3.8 (native platforms): the JavaScript side of the core's C ABI.
//
// It registers one global object, `alphaclipNative`, whose functions are thin wrappers of ac_* (core/include/alphaclip.h).
// Players are addressed by small integer handles, never by JavaScript objects with finalizers: a clip is closed when
// the script calls close(), and whatever is still open is closed when the script engine shuts down (restart, exit).
// The TypeScript component (assets/alphaclip/AlphaClipPlayer.ts) is the only intended caller; alphaclip-native.d.ts next
// to it documents every function.
//
// This file is compiled by the game project's own CMake (see ../<platform>/alphaclip_cocos-config.cmake), with the
// engine's compiler and flags; the core itself is the prebuilt shared library with the C ABI (the same binary the
// Unity package ships), so nothing of the core's C++ has to match the engine's toolchain.
#include <cstdint>
#include <cstring>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

#include "base/Data.h"
#include "bindings/jswrapper/SeApi.h"
#include "platform/FileUtils.h"
#include "plugins/Plugins.h"
#include "plugins/bus/EventBus.h"

#include "alphaclip.h"

namespace {

struct Clip {
  // ac_open_memory does not copy: the bytes live here until ac_close.
  std::vector<uint8_t> owned;  // copied from a JavaScript buffer
  cc::Data file;               // or read by the engine's FileUtils (works inside an APK, where there is no file path)
  ac_player* player = nullptr;
  double frame_pts_us = -1.0;  // pts of the frame the last successful acquire / decodeNext copied out
};

std::unordered_map<int32_t, std::unique_ptr<Clip>> g_clips;
int32_t g_next_handle = 1;
// The outcome of the last open(): the reason is needed when there is no handle to ask.
int32_t g_open_status = AC_OK;
std::string g_open_error;

void close_all() {
  for (auto& entry : g_clips) {
    ac_close(entry.second->player);
  }
  g_clips.clear();
}

Clip* find_clip(const se::Value& v) {
  if (!v.isNumber()) {
    return nullptr;
  }
  const auto it = g_clips.find(v.toInt32());
  return it == g_clips.end() ? nullptr : it->second.get();
}

// The bytes of a Uint8Array / any typed array / an ArrayBuffer; false for anything else.
bool js_bytes(const se::Value& v, uint8_t** ptr, size_t* len) {
  if (!v.isObject()) {
    return false;
  }
  se::Object* o = v.toObject();
  if (o->isTypedArray()) {
    return o->getTypedArrayData(ptr, len);
  }
  if (o->isArrayBuffer()) {
    return o->getArrayBufferData(ptr, len);
  }
  return false;
}

// Copies one plane as tightly packed rows (the engine's texture upload wants no row padding).
bool copy_plane(const uint8_t* src, int32_t stride, int32_t w, int32_t h, const se::Value& dst) {
  uint8_t* out = nullptr;
  size_t len = 0;
  if (src == nullptr || !js_bytes(dst, &out, &len) || len < static_cast<size_t>(w) * static_cast<size_t>(h)) {
    return false;
  }
  if (stride == w) {
    std::memcpy(out, src, static_cast<size_t>(w) * h);
  } else {
    for (int32_t row = 0; row < h; ++row) {
      std::memcpy(out + static_cast<size_t>(row) * w, src + static_cast<size_t>(row) * stride, static_cast<size_t>(w));
    }
  }
  return true;
}

// args[first..first+3] are the Y, U, V and A buffers. A missing A buffer is an error only when the frame has alpha.
ac_status copy_frame(Clip* clip, const ac_frame& frame, const se::ValueArray& args, size_t first) {
  const int32_t w = frame.width, h = frame.height, cw = (w + 1) / 2, ch = (h + 1) / 2;
  if (args.size() < first + 3 || !copy_plane(frame.plane[0], frame.stride[0], w, h, args[first]) ||
      !copy_plane(frame.plane[1], frame.stride[1], cw, ch, args[first + 1]) ||
      !copy_plane(frame.plane[2], frame.stride[2], cw, ch, args[first + 2])) {
    return AC_ERR_ARG;
  }
  if (frame.plane[3] != nullptr &&
      (args.size() < first + 4 || !copy_plane(frame.plane[3], frame.stride[3], w, h, args[first + 3]))) {
    return AC_ERR_ARG;
  }
  clip->frame_pts_us = static_cast<double>(frame.pts_us);
  return AC_OK;
}

void set_number(se::Object* o, const char* name, double v) { o->setProperty(name, se::Value(v)); }

// ---- the functions of alphaclipNative ---------------------------------------------------------------------------

bool js_version(se::State& s) {
  s.rval().setString(ac_version());
  return true;
}
SE_BIND_FUNC(js_version)

// open(source: string | ArrayBuffer | ArrayBufferView, meta: string | null): number   (handle > 0, or 0)
bool js_open(se::State& s) {
  const auto& args = s.args();
  s.rval().setInt32(0);
  g_open_status = AC_ERR_ARG;
  g_open_error.clear();
  if (args.empty()) {
    g_open_error = "open: no source";
    return true;
  }
  auto clip = std::make_unique<Clip>();
  const uint8_t* data = nullptr;
  size_t len = 0;
  if (args[0].isString()) {
    const std::string path = args[0].toString();
    cc::FileUtils* fu = cc::FileUtils::getInstance();
    if (path.empty() || !fu->isFileExist(path)) {
      g_open_status = AC_ERR_IO;
      g_open_error = "cannot open the file: " + path;
      return true;
    }
    clip->file = fu->getDataFromFile(path);
    data = clip->file.getBytes();
    len = clip->file.getSize();
    if (data == nullptr || len == 0) {
      g_open_status = AC_ERR_IO;
      g_open_error = "cannot read the file: " + path;
      return true;
    }
  } else {
    uint8_t* ptr = nullptr;
    if (!js_bytes(args[0], &ptr, &len) || ptr == nullptr || len == 0) {
      g_open_error = "open: the source is neither a path nor a non-empty buffer";
      return true;
    }
    clip->owned.assign(ptr, ptr + len);
    data = clip->owned.data();
  }
  std::string meta;
  const bool has_meta = args.size() > 1 && args[1].isString();
  if (has_meta) {
    meta = args[1].toString();
  }
  const ac_status st = ac_open_memory(data, len, has_meta ? meta.c_str() : nullptr, &clip->player);
  g_open_status = st;
  if (st != AC_OK) {
    const char* text = ac_last_error(nullptr);
    g_open_error = text != nullptr ? text : "";
    return true;
  }
  const int32_t handle = g_next_handle++;
  g_clips[handle] = std::move(clip);
  s.rval().setInt32(handle);
  return true;
}
SE_BIND_FUNC(js_open)

bool js_open_status(se::State& s) {
  s.rval().setInt32(g_open_status);
  return true;
}
SE_BIND_FUNC(js_open_status)

// lastError(handle?): the player's last failure, or (without a valid handle) why the last open() failed.
bool js_last_error(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.empty() ? nullptr : find_clip(args[0]);
  if (clip != nullptr) {
    const char* text = ac_last_error(clip->player);
    s.rval().setString(text != nullptr ? text : "");
  } else {
    s.rval().setString(g_open_error);
  }
  return true;
}
SE_BIND_FUNC(js_last_error)

bool js_close(se::State& s) {
  const auto& args = s.args();
  if (!args.empty() && args[0].isNumber()) {
    const auto it = g_clips.find(args[0].toInt32());
    if (it != g_clips.end()) {
      ac_close(it->second->player);
      g_clips.erase(it);
    }
  }
  return true;
}
SE_BIND_FUNC(js_close)

bool js_live_count(se::State& s) {
  s.rval().setInt32(static_cast<int32_t>(g_clips.size()));
  return true;
}
SE_BIND_FUNC(js_live_count)

// info(handle): the fields of ac_info as a plain object, or null.
bool js_info(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.empty() ? nullptr : find_clip(args[0]);
  ac_info info;
  if (clip == nullptr || ac_get_info(clip->player, &info) != AC_OK) {
    s.rval().setNull();
    return true;
  }
  se::HandleObject o(se::Object::createPlainObject());
  set_number(o.get(),"width", info.width);
  set_number(o.get(),"height", info.height);
  set_number(o.get(),"contentW", info.content_w);
  set_number(o.get(),"contentH", info.content_h);
  set_number(o.get(),"durationUs", static_cast<double>(info.duration_us));
  set_number(o.get(),"fps", info.fps);
  set_number(o.get(),"hasAlphaPlane", info.has_alpha_plane);
  set_number(o.get(),"packetCount", static_cast<double>(info.packet_count));
  set_number(o.get(),"loopPeriodUs", static_cast<double>(info.loop_period_us));
  set_number(o.get(),"alphaMode", info.alpha_mode);
  set_number(o.get(),"premultiplied", info.premultiplied);
  set_number(o.get(),"colorRange", info.color_range);
  set_number(o.get(),"matrix", info.matrix);
  set_number(o.get(),"loopHint", info.loop_hint);
  set_number(o.get(),"alphaX", info.alpha_x);
  set_number(o.get(),"alphaY", info.alpha_y);
  set_number(o.get(),"lutSize", info.lut_size);
  set_number(o.get(),"edgeShrink", info.edge_shrink);
  set_number(o.get(),"edgeFeather", info.edge_feather);
  set_number(o.get(),"edgeDenoise", info.edge_denoise);
  set_number(o.get(),"edgeWeight0", info.edge_weight[0]);
  set_number(o.get(),"edgeWeight1", info.edge_weight[1]);
  set_number(o.get(),"edgeWeight2", info.edge_weight[2]);
  s.rval().setObject(o);
  return true;
}
SE_BIND_FUNC(js_info)

// lut(handle): a copy of the keyed clip's lookup table (1024 x 32 RGBA) as a Uint8Array, or null.
bool js_lut(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.empty() ? nullptr : find_clip(args[0]);
  const uint8_t* rgba = nullptr;
  int32_t w = 0, h = 0;
  if (clip == nullptr || ac_get_lut(clip->player, &rgba, &w, &h) != AC_OK || rgba == nullptr) {
    s.rval().setNull();
    return true;
  }
  se::HandleObject o(se::Object::createTypedArray(se::Object::TypedArrayType::UINT8, rgba, static_cast<size_t>(w) * h * 4));
  s.rval().setObject(o);
  return true;
}
SE_BIND_FUNC(js_lut)

bool js_start(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.empty() ? nullptr : find_clip(args[0]);
  s.rval().setInt32(clip != nullptr ? ac_start(clip->player) : AC_ERR_ARG);
  return true;
}
SE_BIND_FUNC(js_start)

bool js_set_loop(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.size() < 2 ? nullptr : find_clip(args[0]);
  s.rval().setInt32(clip != nullptr ? ac_set_loop(clip->player, args[1].toBoolean() ? 1 : 0) : AC_ERR_ARG);
  return true;
}
SE_BIND_FUNC(js_set_loop)

bool js_set_queue_depth(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.size() < 2 ? nullptr : find_clip(args[0]);
  s.rval().setInt32(clip != nullptr && args[1].isNumber() ? ac_set_queue_depth(clip->player, args[1].toInt32()) : AC_ERR_ARG);
  return true;
}
SE_BIND_FUNC(js_set_queue_depth)

// seek(handle, ptsUs)
bool js_seek(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.size() < 2 ? nullptr : find_clip(args[0]);
  s.rval().setInt32(clip != nullptr && args[1].isNumber() ? ac_seek(clip->player, static_cast<int64_t>(args[1].toDouble())) : AC_ERR_ARG);
  return true;
}
SE_BIND_FUNC(js_seek)

// acquire(handle, clockUs, y, u, v, a?): ac_acquire_frame + copy into the given buffers + ac_release_frame.
bool js_acquire(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.size() < 5 ? nullptr : find_clip(args[0]);
  if (clip == nullptr || !args[1].isNumber()) {
    s.rval().setInt32(AC_ERR_ARG);
    return true;
  }
  ac_frame frame;
  ac_status st = ac_acquire_frame(clip->player, static_cast<int64_t>(args[1].toDouble()), &frame);
  if (st == AC_OK) {
    st = copy_frame(clip, frame, args, 2);
    ac_release_frame(clip->player, &frame);
  }
  s.rval().setInt32(st);
  return true;
}
SE_BIND_FUNC(js_acquire)

// decodeNext(handle, y, u, v, a?): ac_decode_next (no thread, no clock; only before start()) + copy.
bool js_decode_next(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.size() < 4 ? nullptr : find_clip(args[0]);
  if (clip == nullptr) {
    s.rval().setInt32(AC_ERR_ARG);
    return true;
  }
  ac_frame frame;
  ac_status st = ac_decode_next(clip->player, &frame);
  if (st == AC_OK) {
    st = copy_frame(clip, frame, args, 1);
  }
  s.rval().setInt32(st);
  return true;
}
SE_BIND_FUNC(js_decode_next)

bool js_frame_pts(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.empty() ? nullptr : find_clip(args[0]);
  s.rval().setDouble(clip != nullptr ? clip->frame_pts_us : -1.0);
  return true;
}
SE_BIND_FUNC(js_frame_pts)

bool js_stats(se::State& s) {
  const auto& args = s.args();
  Clip* clip = args.empty() ? nullptr : find_clip(args[0]);
  ac_stats st;
  if (clip == nullptr || ac_get_stats(clip->player, &st) != AC_OK) {
    s.rval().setNull();
    return true;
  }
  se::HandleObject o(se::Object::createPlainObject());
  set_number(o.get(),"framesDecoded", static_cast<double>(st.frames_decoded));
  set_number(o.get(),"framesAcquired", static_cast<double>(st.frames_acquired));
  set_number(o.get(),"framesDropped", static_cast<double>(st.frames_dropped));
  set_number(o.get(),"decodeTimeUs", static_cast<double>(st.decode_time_us));
  set_number(o.get(),"framesQueued", st.frames_queued);
  set_number(o.get(),"reachedEnd", st.reached_end);
  s.rval().setObject(o);
  return true;
}
SE_BIND_FUNC(js_stats)

bool register_alphaclip(se::Object* global) {
  se::HandleObject ns(se::Object::createPlainObject());
  ns->defineFunction("version", _SE(js_version));
  ns->defineFunction("open", _SE(js_open));
  ns->defineFunction("openStatus", _SE(js_open_status));
  ns->defineFunction("lastError", _SE(js_last_error));
  ns->defineFunction("close", _SE(js_close));
  ns->defineFunction("liveCount", _SE(js_live_count));
  ns->defineFunction("info", _SE(js_info));
  ns->defineFunction("lut", _SE(js_lut));
  ns->defineFunction("start", _SE(js_start));
  ns->defineFunction("setLoop", _SE(js_set_loop));
  ns->defineFunction("setQueueDepth", _SE(js_set_queue_depth));
  ns->defineFunction("seek", _SE(js_seek));
  ns->defineFunction("acquire", _SE(js_acquire));
  ns->defineFunction("decodeNext", _SE(js_decode_next));
  ns->defineFunction("framePts", _SE(js_frame_pts));
  ns->defineFunction("stats", _SE(js_stats));
  global->setProperty("alphaclipNative", se::Value(ns));
  // Decode threads must not outlive the script engine (game restart, exit).
  se::ScriptEngine::getInstance()->addBeforeCleanupHook([]() { close_all(); });
  return true;
}

void alphaclip_plugin_load() {
  using namespace cc::plugin;
  static Listener listener(BusType::SCRIPT_ENGINE);
  listener.receive([](ScriptEngineEvent event) {
    if (event == ScriptEngineEvent::POST_INIT) {
      se::ScriptEngine::getInstance()->addRegisterCallback(register_alphaclip);
    }
  });
}

}  // namespace

CC_PLUGIN_ENTRY(alphaclip_cocos, alphaclip_plugin_load);
