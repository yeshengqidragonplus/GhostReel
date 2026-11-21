#include "alphaclip_texture.h"

#include <atomic>
#include <cstring>

#include <godot_cpp/classes/engine.hpp>
#include <godot_cpp/classes/main_loop.hpp>
#include <godot_cpp/classes/rendering_server.hpp>
#include <godot_cpp/classes/scene_tree.hpp>
#include <godot_cpp/classes/window.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/rect2.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
#include <godot_cpp/variant/vector2.hpp>
#include <godot_cpp/variant/vector3.hpp>
#include <godot_cpp/variant/vector4.hpp>

#include "alphaclip_godot_shaders.gen.h"

using namespace godot;

namespace alphaclip_godot {

namespace {

std::atomic<int64_t> g_live{0};
// The two shaders, shared by every texture and compiled on first use. They are kept as plain ids: an object of a
// Godot type (RID, String, ...) must not exist at file level, because its constructor calls into the engine and
// would run while the library is being loaded, before the engine has handed over its interface.
int64_t g_yuv_shader = 0;
int64_t g_edge_shader = 0;

RID shared_shader(int64_t& slot, const char* code) {
  if (slot == 0) {
    RenderingServer* rs = RenderingServer::get_singleton();
    const RID shader = rs->shader_create();
    rs->shader_set_code(shader, String::utf8(code));
    slot = shader.get_id();
  }
  return UtilityFunctions::rid_from_int64(slot);
}

// The viewport everything on screen ends up in. Our viewports are made its children, so that they are drawn before
// it in the same frame; without it (no scene tree) they are drawn after it and the picture is one frame late.
RID root_viewport() {
  SceneTree* tree = Object::cast_to<SceneTree>(Engine::get_singleton()->get_main_loop());
  if (tree == nullptr) {
    return RID();
  }
  Window* root = tree->get_root();
  return root != nullptr ? root->get_viewport_rid() : RID();
}

}  // namespace

AlphaClipTexture::AlphaClipTexture() { g_live.fetch_add(1); }

AlphaClipTexture::~AlphaClipTexture() {
  release();
  g_live.fetch_sub(1);
}

int64_t AlphaClipTexture::live_count() { return g_live.load(); }

void AlphaClipTexture::free_shared() {
  RenderingServer* rs = RenderingServer::get_singleton();
  if (rs == nullptr) {
    return;
  }
  for (int64_t* slot : {&g_yuv_shader, &g_edge_shader}) {
    if (*slot != 0) {
      rs->free_rid(UtilityFunctions::rid_from_int64(*slot));
      *slot = 0;
    }
  }
}

AlphaClipTexture::Pass AlphaClipTexture::make_pass(int width, int height, const RID& shader, const RID& rect_texture) {
  RenderingServer* rs = RenderingServer::get_singleton();
  Pass pass;
  pass.material = rs->material_create();
  rs->material_set_shader(pass.material, shader);

  // A 2D-only viewport of exactly the picture's size, with plain 8-bit RGBA (not HDR): the shader's values are
  // stored as they are. It is drawn on request only (VIEWPORT_UPDATE_ONCE after each new frame).
  pass.viewport = rs->viewport_create();
  rs->viewport_set_size(pass.viewport, width, height);
  rs->viewport_set_disable_3d(pass.viewport, true);
  rs->viewport_set_use_hdr_2d(pass.viewport, false);
  rs->viewport_set_transparent_background(pass.viewport, true);
  rs->viewport_set_clear_mode(pass.viewport, RenderingServer::VIEWPORT_CLEAR_ALWAYS);
  rs->viewport_set_update_mode(pass.viewport, RenderingServer::VIEWPORT_UPDATE_DISABLED);

  // One rectangle that covers it: UV runs from (0,0) at the top-left corner to (1,1) at the bottom-right one.
  pass.canvas = rs->canvas_create();
  rs->viewport_attach_canvas(pass.viewport, pass.canvas);
  pass.item = rs->canvas_item_create();
  rs->canvas_item_set_parent(pass.item, pass.canvas);
  rs->canvas_item_add_texture_rect(pass.item, Rect2(0, 0, width, height), rect_texture);
  rs->canvas_item_set_material(pass.item, pass.material);
  rs->canvas_item_set_visible(pass.item, false);  // nothing to show before the first frame
  rs->viewport_set_active(pass.viewport, true);
  return pass;
}

void AlphaClipTexture::free_pass(Pass& pass) {
  RenderingServer* rs = RenderingServer::get_singleton();
  if (rs != nullptr) {
    for (RID* rid : {&pass.item, &pass.canvas, &pass.viewport, &pass.material}) {
      if (rid->is_valid()) {
        rs->free_rid(*rid);
      }
    }
  }
  pass = Pass();
}

void AlphaClipTexture::create_plane(Plane& plane, int width, int height, uint8_t fill) {
  PackedByteArray bytes;
  bytes.resize(static_cast<int64_t>(width) * height);
  std::memset(bytes.ptrw(), fill, static_cast<size_t>(bytes.size()));
  plane.width = width;
  plane.height = height;
  plane.texture =
      RenderingServer::get_singleton()->texture_2d_create(Image::create_from_data(width, height, false, Image::FORMAT_R8, bytes));
}

void AlphaClipTexture::update_plane(const Plane& plane, const uint8_t* data, int stride) {
  if (!plane.texture.is_valid() || data == nullptr) {
    return;
  }
  // The engine wants tightly packed rows in an array of its own: one copy per plane and frame.
  PackedByteArray bytes;
  bytes.resize(static_cast<int64_t>(plane.width) * plane.height);
  uint8_t* dst = bytes.ptrw();
  if (stride == plane.width) {
    std::memcpy(dst, data, static_cast<size_t>(plane.width) * plane.height);
  } else {
    for (int row = 0; row < plane.height; ++row) {
      std::memcpy(dst + static_cast<size_t>(row) * plane.width, data + static_cast<size_t>(row) * stride,
                  static_cast<size_t>(plane.width));
    }
  }
  RenderingServer::get_singleton()->texture_2d_update(
      plane.texture, Image::create_from_data(plane.width, plane.height, false, Image::FORMAT_R8, bytes), 0);
}

void AlphaClipTexture::release() {
  free_pass(out_);
  free_pass(pre_);
  RenderingServer* rs = RenderingServer::get_singleton();
  if (rs != nullptr) {
    for (RID* rid : {&y_.texture, &u_.texture, &v_.texture, &a_.texture, &lut_}) {
      if (rid->is_valid()) {
        rs->free_rid(*rid);
      }
      *rid = RID();
    }
  }
  out_texture_ = RID();
  shown_ = false;
}

void AlphaClipTexture::setup(const ac_info& info, const uint8_t* lut, int lut_w, int lut_h, const ColorDefaults& defaults) {
  release();
  info_ = info;
  frame_pts_ = -1.0;
  frames_shown_ = 0;
  RenderingServer* rs = RenderingServer::get_singleton();

  const int w = info.width, h = info.height, cw = (w + 1) / 2, ch = (h + 1) / 2;
  const int pw = info.content_w, ph = info.content_h, pcw = (pw + 1) / 2, pch = (ph + 1) / 2;
  create_plane(y_, w, h, 0);
  create_plane(u_, cw, ch, 128);
  create_plane(v_, cw, ch, 128);
  if (info.has_alpha_plane != 0) {
    create_plane(a_, w, h, 0);
  }
  if (info.alpha_mode == AC_ALPHA_KEYED && lut != nullptr) {
    PackedByteArray bytes;
    bytes.resize(static_cast<int64_t>(lut_w) * lut_h * 4);
    std::memcpy(bytes.ptrw(), lut, static_cast<size_t>(bytes.size()));
    lut_ = rs->texture_2d_create(Image::create_from_data(lut_w, lut_h, false, Image::FORMAT_RGBA8, bytes));
  }

  // The first pass. The uniforms are the master shader's (shaders/alphaclip_yuv_to_rgba.frag.glsl says what they
  // mean); the values are computed like tools/preview/www/renderer.js and the Unity binding compute them.
  Pass first = make_pass(pw, ph, shared_shader(g_yuv_shader, kYuvToRgbaShader), y_.texture);
  const bool full = info.color_range == AC_RANGE_FULL || (info.color_range != AC_RANGE_LIMITED && defaults.full_range);
  const bool bt709 = info.matrix == AC_MATRIX_BT709 || (info.matrix != AC_MATRIX_BT601 && defaults.bt709);
  rs->material_set_param(first.material, "uTexY", y_.texture);
  rs->material_set_param(first.material, "uTexU", u_.texture);
  rs->material_set_param(first.material, "uTexV", v_.texture);
  if (a_.texture.is_valid()) {
    rs->material_set_param(first.material, "uTexA", a_.texture);
  }
  if (lut_.is_valid()) {
    rs->material_set_param(first.material, "uTexLut", lut_);
  }
  rs->material_set_param(first.material, "uYuvRange",
                         full ? Vector4(0.0, 1.0, 1.0, 0.0) : Vector4(16.0 / 255.0, 255.0 / 219.0, 255.0 / 224.0, 0.0));
  rs->material_set_param(first.material, "uYuvCoeff",
                         bt709 ? Vector4(1.5748, 0.187324, 0.468124, 1.8556) : Vector4(1.402, 0.344136, 0.714136, 1.772));
  rs->material_set_param(first.material, "uChromaShift", defaults.chroma_left ? 0.25 : 0.0);
  rs->material_set_param(first.material, "uChromaTexel", Vector2(1.0 / cw, 1.0 / ch));
  rs->material_set_param(first.material, "uContentRect",
                         Vector4(static_cast<double>(pw) / w, static_cast<double>(ph) / h,
                                 static_cast<double>(info.alpha_x) / w, static_cast<double>(info.alpha_y) / h));
  rs->material_set_param(first.material, "uChromaClamp",
                         Vector4(0.5 / cw, 0.5 / ch, (pcw - 0.5) / cw, (pch - 0.5) / ch));
  rs->material_set_param(first.material, "uAlphaMode", static_cast<double>(info.alpha_mode));
  rs->material_set_param(first.material, "uPremultiplied", info.premultiplied != 0 ? 1.0 : 0.0);
  // Godot's 2D pipeline works on the encoded (sRGB) values, like a Unity Gamma project: no conversion to linear.
  rs->material_set_param(first.material, "uLinearOutput", 0.0);

  // The same rule as every binding: the edge pass runs iff the clip is not opaque and asks for it.
  const bool edge = info.alpha_mode != AC_ALPHA_OPAQUE && (info.edge_weight[0] < 1.0f || info.edge_denoise > 0.0f);
  if (edge) {
    pre_ = first;
    out_ = make_pass(pw, ph, shared_shader(g_edge_shader, kEdgeShader), rs->viewport_get_texture(pre_.viewport));
    rs->material_set_param(out_.material, "uTex", rs->viewport_get_texture(pre_.viewport));
    rs->material_set_param(out_.material, "uTexel", Vector2(1.0 / pw, 1.0 / ph));
    rs->material_set_param(out_.material, "uEdgeWeights",
                           Vector3(info.edge_weight[0], info.edge_weight[1], info.edge_weight[2]));
    rs->material_set_param(out_.material, "uEdgeDenoise", static_cast<double>(info.edge_denoise));
    rs->material_set_param(out_.material, "uLinearOutput", 0.0);
    rs->viewport_set_parent_viewport(pre_.viewport, out_.viewport);  // children are drawn before their parent
  } else {
    out_ = first;
  }
  const RID root = root_viewport();
  if (root.is_valid()) {
    rs->viewport_set_parent_viewport(out_.viewport, root);
  }
  out_texture_ = rs->viewport_get_texture(out_.viewport);

  // Draw once with nothing in it: the picture is transparent until the first frame arrives.
  if (pre_.viewport.is_valid()) {
    rs->viewport_set_update_mode(pre_.viewport, RenderingServer::VIEWPORT_UPDATE_ONCE);
  }
  rs->viewport_set_update_mode(out_.viewport, RenderingServer::VIEWPORT_UPDATE_ONCE);
}

void AlphaClipTexture::upload(const ac_frame& frame) {
  if (!out_.viewport.is_valid() || frame.width != info_.width || frame.height != info_.height) {
    return;
  }
  RenderingServer* rs = RenderingServer::get_singleton();
  update_plane(y_, frame.plane[0], frame.stride[0]);
  update_plane(u_, frame.plane[1], frame.stride[1]);
  update_plane(v_, frame.plane[2], frame.stride[2]);
  update_plane(a_, frame.plane[3], frame.stride[3]);
  if (!shown_) {
    shown_ = true;
    if (pre_.item.is_valid()) {
      rs->canvas_item_set_visible(pre_.item, true);
    }
    rs->canvas_item_set_visible(out_.item, true);
  }
  if (pre_.viewport.is_valid()) {
    rs->viewport_set_update_mode(pre_.viewport, RenderingServer::VIEWPORT_UPDATE_ONCE);
  }
  rs->viewport_set_update_mode(out_.viewport, RenderingServer::VIEWPORT_UPDATE_ONCE);
  frame_pts_ = static_cast<double>(frame.pts_us) / 1e6;
  ++frames_shown_;
}

int32_t AlphaClipTexture::_get_width() const { return info_.content_w; }
int32_t AlphaClipTexture::_get_height() const { return info_.content_h; }
bool AlphaClipTexture::_has_alpha() const { return info_.alpha_mode != AC_ALPHA_OPAQUE; }
RID AlphaClipTexture::_get_rid() const { return out_texture_; }

Ref<Image> AlphaClipTexture::_get_image() const {
  if (!out_texture_.is_valid()) {
    return Ref<Image>();
  }
  return RenderingServer::get_singleton()->texture_2d_get(out_texture_);
}

Ref<Image> AlphaClipTexture::get_first_pass_image() const {
  if (!pre_.viewport.is_valid()) {
    return Ref<Image>();
  }
  RenderingServer* rs = RenderingServer::get_singleton();
  return rs->texture_2d_get(rs->viewport_get_texture(pre_.viewport));
}

Dictionary AlphaClipTexture::get_clip_info() const {
  static const char* const kModes[] = {"opaque", "packed_right", "packed_bottom", "native_alpha", "keyed"};
  Dictionary d;
  d["width"] = info_.width;
  d["height"] = info_.height;
  d["content_width"] = info_.content_w;
  d["content_height"] = info_.content_h;
  d["duration"] = static_cast<double>(info_.duration_us) / 1e6;
  d["fps"] = static_cast<double>(info_.fps);
  d["alpha_mode"] = info_.alpha_mode >= 0 && info_.alpha_mode <= 4 ? String(kModes[info_.alpha_mode]) : String("unknown");
  d["premultiplied_source"] = info_.premultiplied != 0;
  d["color_range"] = info_.color_range;
  d["matrix"] = info_.matrix;
  d["loop_hint"] = info_.loop_hint != 0;
  d["edge_shrink"] = static_cast<double>(info_.edge_shrink);
  d["edge_feather"] = static_cast<double>(info_.edge_feather);
  d["edge_denoise"] = static_cast<double>(info_.edge_denoise);
  d["edge_pass"] = has_edge_pass();
  return d;
}

void AlphaClipTexture::_bind_methods() {
  ClassDB::bind_method(D_METHOD("get_frame_pts"), &AlphaClipTexture::get_frame_pts);
  ClassDB::bind_method(D_METHOD("get_frames_shown"), &AlphaClipTexture::get_frames_shown);
  ClassDB::bind_method(D_METHOD("has_edge_pass"), &AlphaClipTexture::has_edge_pass);
  ClassDB::bind_method(D_METHOD("get_first_pass_image"), &AlphaClipTexture::get_first_pass_image);
  ClassDB::bind_method(D_METHOD("get_clip_info"), &AlphaClipTexture::get_clip_info);
}

}  // namespace alphaclip_godot
