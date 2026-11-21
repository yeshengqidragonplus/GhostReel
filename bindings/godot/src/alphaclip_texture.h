// AlphaClipTexture: the picture of a playing clip as a Godot texture.
//
// It is what VideoStreamPlayer.get_video_texture() returns for an AlphaClipStream: PREMULTIPLIED RGBA at the
// picture's size (draw it with the blend mode "Premult Alpha"). The object owns everything on the graphics side:
// the Y / U / V [/ A] plane textures the decoded frames are uploaded to, the lookup table of a keyed clip, and one or
// two off-screen viewports in which the generated shaders (shaders/generate.py) turn the planes into the picture:
//
//   planes --[alphaclip_yuv_to_rgba]--> output                                   (no edge pass)
//   planes --[alphaclip_yuv_to_rgba]--> intermediate --[alphaclip_edge]--> output (clip with an edge pass)
//
// The same two steps as the Unity binding and the preview page (docs/m8-notes.md). The viewports are redrawn only
// when a new frame was uploaded. Because the texture owns them, it stays valid (showing the last frame) for as long
// as anything still refers to it, even after the playback that fed it is gone.
#pragma once

#include <godot_cpp/classes/image.hpp>
#include <godot_cpp/classes/texture2d.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/rid.hpp>

#include "alphaclip.h"

namespace alphaclip_godot {

// What the shader needs to know beyond ac_info: the binding's own defaults for what the sidecar leaves open.
struct ColorDefaults {
  bool bt709 = true;        // matrix when the sidecar names none
  bool full_range = false;  // range when the sidecar names none
  bool chroma_left = true;  // chroma samples co-sited with the even luma columns (the video default)
};

class AlphaClipTexture : public godot::Texture2D {
  GDCLASS(AlphaClipTexture, godot::Texture2D)

 public:
  AlphaClipTexture();
  ~AlphaClipTexture() override;

  // Creates the graphics objects for a clip. `lut` is the table of ac_get_lut (keyed clips), or null.
  void setup(const ac_info& info, const uint8_t* lut, int lut_w, int lut_h, const ColorDefaults& defaults);
  // Uploads one decoded frame and asks for the picture to be redrawn.
  void upload(const ac_frame& frame);

  // Texture2D
  int32_t _get_width() const override;
  int32_t _get_height() const override;
  bool _has_alpha() const override;
  godot::RID _get_rid() const override;
  godot::Ref<godot::Image> _get_image() const override;

  // For scripts.
  double get_frame_pts() const { return frame_pts_; }           // seconds; -1 before the first frame
  int64_t get_frames_shown() const { return frames_shown_; }    // frames uploaded so far
  bool has_edge_pass() const { return pre_.viewport.is_valid(); }
  // What the first pass drew, before the edge pass (null without an edge pass). For tests and for looking at it.
  godot::Ref<godot::Image> get_first_pass_image() const;
  godot::Dictionary get_clip_info() const;

  static int64_t live_count();
  // Frees the shaders shared by all textures (called when the extension is unloaded).
  static void free_shared();

 protected:
  static void _bind_methods();

 private:
  struct Pass {
    godot::RID viewport, canvas, item, material;
  };
  struct Plane {
    godot::RID texture;
    int width = 0, height = 0;
  };

  static Pass make_pass(int width, int height, const godot::RID& shader, const godot::RID& rect_texture);
  static void free_pass(Pass& pass);
  static void create_plane(Plane& plane, int width, int height, uint8_t fill);
  static void update_plane(const Plane& plane, const uint8_t* data, int stride);
  void release();

  ac_info info_{};
  Plane y_, u_, v_, a_;
  godot::RID lut_;
  Pass pre_;     // only with an edge pass: the first pass draws here
  Pass out_;     // what _get_rid() shows
  godot::RID out_texture_;
  bool shown_ = false;
  double frame_pts_ = -1.0;
  int64_t frames_shown_ = 0;
};

}  // namespace alphaclip_godot
