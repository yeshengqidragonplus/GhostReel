// The authoring commands of the command-line tool: inspect, verify, encode (M5), preview (M6) and key (M7).
#pragma once

#include <cstdint>
#include <string>
#include <vector>

#include "alphaclip.h"

namespace cli {

// Prints the usage text to stderr and returns 2.
int Usage();

// argv[0] = program, argv[1] = the command, argv[2..] = its arguments.
int CmdInspect(int argc, char** argv);
int CmdVerify(int argc, char** argv);
int CmdEncode(int argc, char** argv);
int CmdPreview(int argc, char** argv);
int CmdKey(int argc, char** argv);

// ---- keyed clips (key.cpp) ---------------------------------------------------------------------------------------

// YUV -> RGB the way the shader does it (without its chroma filtering: the nearest chroma sample is used).
struct YuvToRgb {
  YuvToRgb(bool bt709, bool full_range);
  void Pixel(const ac_frame& frame, int x, int y, double rgb[3]) const;  // rgb in 0..1
  double offset, luma, chroma, rv, gu, gv, bu;
};

// The alpha a colour (0..1) gets from a lookup table of ac_get_lut, interpolated between its nodes like the shader.
double LutAlpha(const uint8_t* lut, const double rgb[3]);

bool ParseKeyColor(const char* text, int key[3]);  // "R,G,B", each 0..255

struct KeyOptions {
  bool key_auto = true;    // measure the screen colour on the picture's border
  int key[3] = {0, 255, 0};
  bool floor_auto = true;  // above the noise measured on the screen
  double floor = 0;
  bool ceil_auto = true;   // just below the lowest matte deep inside the subject
  double ceil = 1;
  bool balance_auto = true;  // the balance for which the subject's matte is most even
  double balance = 0;
  double gamma = 1, despill = 1;
  double shrink = 0, feather = 0, denoise = 0;
  std::string matrix = "bt601";
  std::string range = "limited";
  bool loop = false;
  int frames = 8;          // how many frames are measured
};

struct KeyResult {
  std::string meta_text;   // the sidecar
  int key[3] = {0, 0, 0};
  double floor = 0, ceil = 1, balance = 0;
  double border_share = 0;  // share of the border pixels that have the measured key colour
  double screen_share = 0;  // share of the picture close to the key colour
  double subject_share = 0; // share of the picture well inside the subject (where ceil and balance are measured)
  double spread = 1;        // the subject's mean matte / ceil: how much too opaque its soft edges come out on average
  double screen_noise = 0;  // 99th percentile of the matte over the border pixels close to the key colour
  double transparent = 0;   // share of the picture the table makes transparent / opaque
  double opaque = 0;
  int frames = 0;
  std::vector<uint8_t> lut;  // the table the core built from the sidecar
  std::vector<std::string> warnings;
};

// Measures a clip shot against a plain screen and writes the "keyed" sidecar for it (checked by the core).
// `generator` goes into the sidecar's "generator" field.
bool MakeKeyedMeta(const std::vector<uint8_t>& clip, const KeyOptions& options, const char* generator, KeyResult* out,
                   std::string* error);

// The `inspect` report ("key: value" lines) of a clip held in memory. `file_label` is printed as the file,
// `meta_text` is the sidecar ("" for none) and `meta_desc` says where it came from. False when the bytes cannot be
// read as WebM; `out` then holds the reason.
bool InspectReport(const std::vector<uint8_t>& data, const std::string& file_label, const std::string& meta_text,
                   const std::string& meta_desc, std::string* out);

struct VerifyOptions {
  std::string clip_path;
  // Sidecar: by default `<clip>.acmeta.json` next to the clip when it exists. Exactly one of these overrides that.
  std::string meta_path;            // --meta
  bool no_meta = false;             // --no-meta: open without a sidecar ("auto" mode)
  bool has_meta_text = false;       // the caller already has the text (encode)
  std::string meta_text;
  // The reference decoder. Without --ffmpeg, ALPHACLIP_FFMPEG or an ffmpeg on PATH is used when there is one; when
  // none can be started the comparison is skipped (it fails only when --ffmpeg was given explicitly).
  std::string ffmpeg;
  bool ffmpeg_explicit = false;
  bool no_ffmpeg = false;
};

// Runs every check and prints the report to stdout. Returns 0 when nothing failed (warnings do not fail), 1 otherwise.
int RunVerify(const VerifyOptions& options);

}  // namespace cli
