// `alphaclip key <clip.webm> [options]` (design doc TR-5): works out the "keyed" parameters of a clip that was shot
// against a plain screen (green, blue, ...) and writes them into its sidecar. The clip itself is not touched: it is
// an ordinary opaque VP9 WebM; the sidecar tells the core how to build the colour lookup table that turns the
// picture into colour plus alpha (docs/m7-notes.md has the rule).
//
//   --key-color R,G,B | auto   the screen colour as it comes out of the decoder, 0..255. auto (default): the colour
//                              most of the picture's border has, measured on a few frames (refused when less than
//                              half of the border has one colour)
//   --floor X | auto           matte value that becomes fully transparent. auto (default): above the noise measured on
//                              the screen along the picture's border (1.5 x its 99th percentile + 0.01), at least 0.02
//   --ceil X | auto            matte value that becomes fully opaque, up to 4. auto (default): just below the lowest
//                              matte found deep inside the subject (the part of the picture far from any screen), so
//                              that the subject is opaque and its soft edges are not made harder than necessary
//   --gamma X                  exponent on the matte (default 1)
//   --balance X | auto         0: the screen channel is compared with the LARGER of the other two (yellow and cyan stay
//                              opaque); 1: with the smaller. auto (default): of 0, 0.25, 0.5, 0.75 and 1 the one for
//                              which the subject's matte is most even (its mean closest to that lowest value)
//   --despill X                0..1, how much of the screen colour left in the picture is removed (default 1)
//   --shrink X --feather X --denoise X   the edge pass ("edge" in the sidecar; default 0 = off)
//   --matrix bt601|bt709, --range limited|full   how the clip's YUV becomes RGB. Default: what the existing sidecar
//                              says, else bt601 / limited (what `alphaclip encode` writes). They are written into
//                              the sidecar: the key colour means nothing without them.
//   --meta <json> | --no-meta  the existing sidecar to start from (default: the one next to the clip, if any)
//   --out <json>               where to write (default: <clip>.acmeta.json next to the clip); --force replaces a file
//   --print                    print the sidecar instead of writing it
//   --frames N                 how many frames to measure (default 8, spread over the clip)
//   --dump-lut <file>          also write the lookup table the core builds: 1024 x 32 RGBA, raw bytes
// Exit code 0 on success, 1 on failure, 2 on a usage error.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "alphaclip.h"
#include "commands.h"
#include "common.h"
#include "keylut.h"
#include "meta.h"
#include "util.h"

namespace cli {
namespace {

int Fail(const std::string& message) {
  std::fprintf(stderr, "error: %s\n", message.c_str());
  return 1;
}

std::string Num(double v) {
  char buf[40];
  std::snprintf(buf, sizeof(buf), "%.6g", v);
  return buf;
}

struct Player {
  ac_player* p = nullptr;
  ~Player() { ac_close(p); }
};

double Percentile(std::vector<float>* values, double q) {
  if (values->empty()) return 0;
  const size_t at = std::min(values->size() - 1, static_cast<size_t>(q * static_cast<double>(values->size())));
  std::nth_element(values->begin(), values->begin() + static_cast<ptrdiff_t>(at), values->end());
  return (*values)[at];
}

// One measured frame, sampled every few pixels: 8-bit RGB per cell.
struct Grid {
  int w = 0;
  int h = 0;
  std::vector<uint8_t> rgb;
};

// City-block distance, in cells, from every cell to the nearest cell where `screen` is set (two sweeps). Cells of a
// grid without any screen get a large value.
std::vector<int> DistanceToScreen(const std::vector<uint8_t>& screen, int w, int h) {
  const int far = w + h;
  std::vector<int> d(static_cast<size_t>(w) * h);
  for (int y = 0; y < h; ++y) {
    for (int x = 0; x < w; ++x) {
      const size_t i = static_cast<size_t>(y) * w + x;
      int v = screen[i] ? 0 : far;
      if (v != 0 && x > 0) v = std::min(v, d[i - 1] + 1);
      if (v != 0 && y > 0) v = std::min(v, d[i - static_cast<size_t>(w)] + 1);
      d[i] = v;
    }
  }
  for (int y = h - 1; y >= 0; --y) {
    for (int x = w - 1; x >= 0; --x) {
      const size_t i = static_cast<size_t>(y) * w + x;
      if (x + 1 < w) d[i] = std::min(d[i], d[i + 1] + 1);
      if (y + 1 < h) d[i] = std::min(d[i], d[i + static_cast<size_t>(w)] + 1);
    }
  }
  return d;
}

int Median(std::vector<uint8_t>* values) {
  const size_t at = values->size() / 2;
  std::nth_element(values->begin(), values->begin() + static_cast<ptrdiff_t>(at), values->end());
  return (*values)[at];
}

}  // namespace

YuvToRgb::YuvToRgb(bool bt709, bool full_range) {
  offset = full_range ? 0.0 : 16.0 / 255.0;
  luma = full_range ? 1.0 : 255.0 / 219.0;
  chroma = full_range ? 1.0 : 255.0 / 224.0;
  if (bt709) {
    rv = 1.5748, gu = 0.187324, gv = 0.468124, bu = 1.8556;
  } else {
    rv = 1.402, gu = 0.344136, gv = 0.714136, bu = 1.772;
  }
}

void YuvToRgb::Pixel(const ac_frame& f, int x, int y, double rgb[3]) const {
  const double yy = (f.plane[0][static_cast<ptrdiff_t>(y) * f.stride[0] + x] / 255.0 - offset) * luma;
  const ptrdiff_t c = static_cast<ptrdiff_t>(y / 2) * f.stride[1] + x / 2;
  const double u = (f.plane[1][c] / 255.0 - 128.0 / 255.0) * chroma;
  const double v = (f.plane[2][static_cast<ptrdiff_t>(y / 2) * f.stride[2] + x / 2] / 255.0 - 128.0 / 255.0) * chroma;
  const double r = yy + rv * v;
  const double g = yy - gu * u - gv * v;
  const double b = yy + bu * u;
  rgb[0] = r < 0 ? 0 : (r > 1 ? 1 : r);
  rgb[1] = g < 0 ? 0 : (g > 1 ? 1 : g);
  rgb[2] = b < 0 ? 0 : (b > 1 ? 1 : b);
}

double LutAlpha(const uint8_t* lut, const double rgb[3]) {
  const int n = ac::kLutSize;
  double p[3];
  int i0[3];
  double f[3];
  for (int k = 0; k < 3; ++k) {
    p[k] = rgb[k] * (n - 1);
    i0[k] = std::min(n - 2, static_cast<int>(p[k]));
    f[k] = p[k] - i0[k];
  }
  double a = 0;
  for (int db = 0; db < 2; ++db) {
    for (int dg = 0; dg < 2; ++dg) {
      for (int dr = 0; dr < 2; ++dr) {
        const size_t x = static_cast<size_t>(i0[2] + db) * n + static_cast<size_t>(i0[0] + dr);
        const size_t y = static_cast<size_t>(i0[1] + dg);
        const double w = (dr ? f[0] : 1 - f[0]) * (dg ? f[1] : 1 - f[1]) * (db ? f[2] : 1 - f[2]);
        a += w * lut[(y * ac::kLutWidth + x) * 4 + 3];
      }
    }
  }
  return a / 255.0;
}

bool ParseKeyColor(const char* text, int key[3]) {
  int n = 0;
  const char* p = text;
  while (n < 3) {
    char* end = nullptr;
    const long v = std::strtol(p, &end, 10);
    if (end == p || v < 0 || v > 255) return false;
    key[n++] = static_cast<int>(v);
    p = end;
    if (n < 3) {
      if (*p != ',') return false;
      ++p;
    }
  }
  return *p == '\0';
}

bool MakeKeyedMeta(const std::vector<uint8_t>& clip, const KeyOptions& o, const char* generator, KeyResult* out,
                   std::string* error) {
  if (clip.empty()) {
    *error = "the clip is empty";
    return false;
  }
  // As an ordinary clip first: its size, and whether it has an alpha stream of its own.
  Player player;
  if (ac_open_memory(clip.data(), clip.size(), nullptr, &player.p) != AC_OK) {
    *error = ac_last_error(nullptr);
    return false;
  }
  ac_info info;
  std::memset(&info, 0, sizeof(info));
  if (ac_get_info(player.p, &info) != AC_OK) {
    *error = ac_last_error(player.p);
    return false;
  }
  if (info.alpha_mode == AC_ALPHA_NATIVE) {
    *error = "the clip carries its own alpha stream (native_alpha): there is nothing to key";
    return false;
  }

  const YuvToRgb convert(o.matrix == "bt709", o.range == "full");
  const int w = info.width;
  const int h = info.height;
  const int border = std::max(2, std::min(w, h) / 16);
  const int frames = std::max(1, std::min(o.frames, 64));
  const int step = std::max(1, static_cast<int>(std::sqrt(static_cast<double>(w) * h / 250000.0)));  // <= ~250k per frame

  std::vector<Grid> grids;        // the measured frames
  std::vector<uint8_t> edge[3];   // their border pixels
  for (int n = 0; n < frames; ++n) {
    const int64_t t = info.duration_us > 0 ? info.duration_us * n / frames : 0;
    ac_frame f;
    if (ac_seek(player.p, t) != AC_OK || ac_decode_next(player.p, &f) != AC_OK) break;
    Grid g;
    g.w = (w + step - 1) / step;
    g.h = (h + step - 1) / step;
    g.rgb.reserve(static_cast<size_t>(g.w) * g.h * 3);
    for (int y = 0; y < h; y += step) {
      for (int x = 0; x < w; x += step) {
        double rgb[3];
        convert.Pixel(f, x, y, rgb);
        const bool on_border = x < border || y < border || x >= w - border || y >= h - border;
        for (int k = 0; k < 3; ++k) {
          const uint8_t v = static_cast<uint8_t>(std::floor(rgb[k] * 255.0 + 0.5));
          g.rgb.push_back(v);
          if (on_border) edge[k].push_back(v);
        }
      }
    }
    grids.push_back(std::move(g));
    if (info.duration_us <= 0) break;
  }
  if (grids.empty() || edge[0].empty()) {
    *error = std::string("no frame could be decoded: ") + ac_last_error(player.p);
    return false;
  }

  ac::KeyParams key;
  key.gamma = o.gamma;
  key.despill = o.despill;

  // The screen colour: the border's median, then the mean of the border pixels close to it.
  const size_t edge_count = edge[0].size();
  int median[3];
  for (int k = 0; k < 3; ++k) {
    std::vector<uint8_t> copy = edge[k];
    median[k] = Median(&copy);
  }
  constexpr int kNear = 24;
  double sum[3] = {0, 0, 0};
  size_t near = 0;
  for (size_t i = 0; i < edge_count; ++i) {
    if (std::abs(edge[0][i] - median[0]) > kNear || std::abs(edge[1][i] - median[1]) > kNear ||
        std::abs(edge[2][i] - median[2]) > kNear) {
      continue;
    }
    for (int k = 0; k < 3; ++k) sum[k] += edge[k][i];
    ++near;
  }
  out->border_share = static_cast<double>(near) / static_cast<double>(edge_count);
  for (int k = 0; k < 3; ++k) {
    const int measured = near != 0 ? static_cast<int>(std::floor(sum[k] / static_cast<double>(near) + 0.5)) : median[k];
    key.key[k] = o.key_auto ? measured : o.key[k];
  }
  key.balance = 0;
  if (ac::KeyDifference(key) < ac::kMinKeyDifference) {
    char text[200];
    std::snprintf(text, sizeof(text),
                  "%s key colour %d,%d,%d is too close to grey to key on (one channel must stand clear of the other "
                  "two)%s",
                  o.key_auto ? "the measured" : "the", key.key[0], key.key[1], key.key[2],
                  o.key_auto ? ": the border of the picture does not look like a screen; give --key-color R,G,B" : "");
    *error = text;
    return false;
  }
  if (o.key_auto && out->border_share < 0.5) {
    // A colour that does not even cover half of the border is a guess, not a measurement.
    char text[240];
    std::snprintf(text, sizeof(text),
                  "no screen colour could be measured: only %.0f%% of the picture's border has the most common colour "
                  "there (%d,%d,%d). If the clip was shot against a plain screen, give its colour with --key-color R,G,B",
                  out->border_share * 100.0, key.key[0], key.key[1], key.key[2]);
    *error = text;
    return false;
  }
  auto near_key = [&](const uint8_t* c) {
    return std::abs(c[0] - key.key[0]) <= kNear && std::abs(c[1] - key.key[1]) <= kNear &&
           std::abs(c[2] - key.key[2]) <= kNear;
  };

  // The subject, seen from far enough inside that its soft edges are out of the way: the cells that are at least
  // half as far from the nearest screen cell as the deepest ones are (the deepest 5% set the scale).
  std::vector<std::vector<int>> distance;
  std::vector<int> depths;
  size_t cells = 0, screen_cells = 0;
  for (const Grid& g : grids) {
    std::vector<uint8_t> screen(static_cast<size_t>(g.w) * g.h);
    for (size_t i = 0; i < screen.size(); ++i) screen[i] = near_key(&g.rgb[i * 3]) ? 1 : 0;
    distance.push_back(DistanceToScreen(screen, g.w, g.h));
    for (size_t i = 0; i < screen.size(); ++i) {
      if (screen[i]) ++screen_cells;
      else if (distance.back()[i] < g.w + g.h) depths.push_back(distance.back()[i]);
    }
    cells += screen.size();
  }
  out->screen_share = static_cast<double>(screen_cells) / static_cast<double>(cells);
  std::vector<uint8_t> deep;  // RGB triples
  if (!depths.empty()) {
    const size_t at = std::min(depths.size() - 1, static_cast<size_t>(0.95 * static_cast<double>(depths.size())));
    std::nth_element(depths.begin(), depths.begin() + static_cast<ptrdiff_t>(at), depths.end());
    const int deep_from = std::max(2, depths[at] / 2);
    for (size_t n = 0; n < grids.size(); ++n) {
      const Grid& g = grids[n];
      for (size_t i = 0; i < distance[n].size(); ++i) {
        if (distance[n][i] >= deep_from && distance[n][i] < g.w + g.h) deep.insert(deep.end(), &g.rgb[i * 3], &g.rgb[i * 3] + 3);
      }
    }
  }
  out->subject_share = static_cast<double>(deep.size() / 3) / static_cast<double>(cells);

  // floor, ceil and how uneven the subject's matte is, for one balance.
  struct Choice {
    double balance, floor, ceil, noise, spread;
  };
  auto evaluate = [&](double balance, Choice* c) {
    ac::KeyParams k = key;
    k.balance = balance;
    if (ac::KeyDifference(k) < ac::kMinKeyDifference) return false;
    // floor: above what the screen itself reaches in the matte (noise, uneven light). That is measured on the
    // BORDER, where there is normally nothing but screen: inside the picture the pixels close to the key colour
    // include the subject's soft edges, whose matte is not noise.
    std::vector<float> noise;
    for (size_t i = 0; i < edge_count; ++i) {
      const uint8_t c8[3] = {edge[0][i], edge[1][i], edge[2][i]};
      if (!near_key(c8)) continue;
      const double rgb[3] = {c8[0] / 255.0, c8[1] / 255.0, c8[2] / 255.0};
      noise.push_back(static_cast<float>(std::max(0.0, ac::KeyMatte(k, rgb))));
    }
    c->balance = balance;
    c->noise = Percentile(&noise, 0.99);
    c->floor = o.floor;
    if (o.floor_auto) {
      c->floor = std::ceil((1.5 * c->noise + 0.01) / 0.005 - 1e-9) * 0.005;
      c->floor = std::min(0.3, std::max(0.02, c->floor));
    }
    // ceil: just below the lowest matte of the subject (2 in 1000 of its cells may lie lower: noise), so that the
    // subject is opaque. How far the subject's MEAN matte lies above that is how much too opaque its soft edges
    // come out on average: a per-pixel key cannot know which of the subject's colours an edge pixel belongs to.
    std::vector<float> matte;
    double mean = 0;
    for (size_t i = 0; i + 2 < deep.size(); i += 3) {
      const double rgb[3] = {deep[i] / 255.0, deep[i + 1] / 255.0, deep[i + 2] / 255.0};
      const double m = std::min(ac::kMaxKeyCeil, std::max(0.0, ac::KeyMatte(k, rgb)));
      matte.push_back(static_cast<float>(m));
      mean += m;
    }
    const double lowest = o.ceil_auto ? c->floor + 0.05 : 0.0;
    if (matte.empty()) {
      c->ceil = o.ceil_auto ? std::max(lowest, 1.0 - c->floor) : o.ceil;
      c->spread = 1.0;
      return true;
    }
    mean /= static_cast<double>(matte.size());
    if (o.ceil_auto) {
      c->ceil = std::floor((Percentile(&matte, 0.002) - 0.02) / 0.005 + 1e-9) * 0.005;
      c->ceil = std::min(ac::kMaxKeyCeil, std::max(std::max(lowest, 0.5), c->ceil));
    } else {
      c->ceil = o.ceil;
    }
    c->spread = std::max(1.0, mean / c->ceil);
    return true;
  };
  Choice best = {};
  bool have = false;
  const double candidates[] = {0.0, 0.25, 0.5, 0.75, 1.0};
  for (const double balance : candidates) {
    Choice c = {};
    if (!o.balance_auto || !evaluate(balance, &c)) continue;
    if (!have || c.spread < best.spread - 0.02) best = c;
    have = true;
  }
  if (!o.balance_auto) have = evaluate(o.balance, &best);
  if (!have) {
    *error = "with this --balance the key colour is too close to grey to key on";
    return false;
  }
  key.balance = best.balance;
  key.floor = best.floor;
  key.ceil = best.ceil;
  out->screen_noise = best.noise;
  out->spread = best.spread;
  if (key.ceil - key.floor < 0.01) {
    *error = "--ceil must be at least 0.01 above --floor";
    return false;
  }
  if (near == 0) out->warnings.push_back("no pixel on the border of the measured frames is close to the key colour");
  if (deep.empty()) {
    out->warnings.push_back("no subject was found away from the screen: ceil could not be measured");
  } else if (best.spread > 1.25) {
    char text[300];
    std::snprintf(text, sizeof(text),
                  "the subject's colours differ a lot in how far they are from the screen colour: its soft edges come "
                  "out about %.0f%% too opaque on average (a key that looks at one pixel at a time cannot tell a "
                  "half-transparent vivid colour from an opaque duller one)",
                  (best.spread - 1.0) * 100.0);
    out->warnings.push_back(text);
  }

  std::string s = "{\n";
  s += "  \"schema\": 1,\n";
  s += "  \"alpha_mode\": \"keyed\",\n";
  s += "  \"color_range\": \"" + o.range + "\",\n";
  s += "  \"matrix\": \"" + o.matrix + "\",\n";
  s += "  \"content_size\": [" + std::to_string(w) + ", " + std::to_string(h) + "],\n";
  s += std::string("  \"loop_hint\": ") + (o.loop ? "true" : "false") + ",\n";
  s += "  \"keyed\": {\n";
  s += "    \"key_color\": [" + std::to_string(key.key[0]) + ", " + std::to_string(key.key[1]) + ", " +
       std::to_string(key.key[2]) + "],\n";
  s += "    \"floor\": " + Num(key.floor) + ",\n";
  s += "    \"ceil\": " + Num(key.ceil) + ",\n";
  s += "    \"gamma\": " + Num(key.gamma) + ",\n";
  s += "    \"balance\": " + Num(key.balance) + ",\n";
  s += "    \"despill\": " + Num(key.despill) + "\n";
  s += "  },\n";
  s += "  \"edge\": { \"shrink\": " + Num(o.shrink) + ", \"feather\": " + Num(o.feather) + ", \"denoise\": " +
       Num(o.denoise) + " },\n";
  s += std::string("  \"generator\": \"") + generator + ", core " + ac_version() + "\"\n";
  s += "}\n";

  // The core has the last word; with its table: how much of the picture ends up transparent and opaque.
  Player keyed;
  if (ac_open_memory(clip.data(), clip.size(), s.c_str(), &keyed.p) != AC_OK) {
    *error = ac_last_error(nullptr);
    return false;
  }
  const uint8_t* lut = nullptr;
  int32_t lw = 0, lh = 0;
  if (ac_get_lut(keyed.p, &lut, &lw, &lh) != AC_OK) {
    *error = ac_last_error(keyed.p);
    return false;
  }
  size_t transparent = 0, opaque = 0;
  for (const Grid& g : grids) {
    for (size_t i = 0; i + 2 < g.rgb.size(); i += 3) {
      const double rgb[3] = {g.rgb[i] / 255.0, g.rgb[i + 1] / 255.0, g.rgb[i + 2] / 255.0};
      const double a = LutAlpha(lut, rgb);
      if (a <= 2.0 / 255.0) ++transparent;
      else if (a >= 253.0 / 255.0) ++opaque;
    }
  }
  out->transparent = static_cast<double>(transparent) / static_cast<double>(cells);
  out->opaque = static_cast<double>(opaque) / static_cast<double>(cells);
  if (out->transparent < 0.01) out->warnings.push_back("under 1% of the picture becomes transparent");
  if (out->opaque < 0.001) out->warnings.push_back("almost nothing of the picture stays opaque");
  for (int k = 0; k < 3; ++k) out->key[k] = key.key[k];
  out->floor = key.floor;
  out->ceil = key.ceil;
  out->balance = key.balance;
  out->frames = static_cast<int>(grids.size());
  out->lut.assign(lut, lut + ac::kLutBytes);
  out->meta_text = s;
  return true;
}

int CmdKey(int argc, char** argv) {
  const std::string clip_path = argv[2];
  KeyOptions o;
  std::string out_path, meta_path, dump_lut;
  bool no_meta = false, force = false, print = false, matrix_given = false, range_given = false;
  auto number = [&](int* i, double lo, double hi, double* value) {
    return *i + 1 < argc && ParseDouble(argv[++*i], value) && *value >= lo && *value <= hi;
  };
  for (int i = 3; i < argc; ++i) {
    const char* a = argv[i];
    int64_t v = 0;
    if (std::strcmp(a, "--key-color") == 0 && i + 1 < argc) {
      ++i;
      o.key_auto = std::strcmp(argv[i], "auto") == 0;
      if (!o.key_auto && !ParseKeyColor(argv[i], o.key)) return Usage();
    } else if (std::strcmp(a, "--floor") == 0 && i + 1 < argc && std::strcmp(argv[i + 1], "auto") == 0) {
      ++i;
      o.floor_auto = true;
    } else if (std::strcmp(a, "--floor") == 0) {
      if (!number(&i, 0, 1, &o.floor)) return Usage();
      o.floor_auto = false;
    } else if (std::strcmp(a, "--ceil") == 0 && i + 1 < argc && std::strcmp(argv[i + 1], "auto") == 0) {
      ++i;
      o.ceil_auto = true;
    } else if (std::strcmp(a, "--ceil") == 0) {
      if (!number(&i, 0, 4, &o.ceil)) return Usage();
      o.ceil_auto = false;
    } else if (std::strcmp(a, "--gamma") == 0) {
      if (!number(&i, 0.1, 10, &o.gamma)) return Usage();
    } else if (std::strcmp(a, "--balance") == 0 && i + 1 < argc && std::strcmp(argv[i + 1], "auto") == 0) {
      ++i;
      o.balance_auto = true;
    } else if (std::strcmp(a, "--balance") == 0) {
      if (!number(&i, 0, 1, &o.balance)) return Usage();
      o.balance_auto = false;
    } else if (std::strcmp(a, "--despill") == 0) {
      if (!number(&i, 0, 1, &o.despill)) return Usage();
    } else if (std::strcmp(a, "--shrink") == 0) {
      if (!number(&i, 0, 2, &o.shrink)) return Usage();
    } else if (std::strcmp(a, "--feather") == 0) {
      if (!number(&i, 0, 2, &o.feather)) return Usage();
    } else if (std::strcmp(a, "--denoise") == 0) {
      if (!number(&i, 0, 1, &o.denoise)) return Usage();
    } else if (std::strcmp(a, "--matrix") == 0 && i + 1 < argc) {
      o.matrix = argv[++i];
      matrix_given = true;
    } else if (std::strcmp(a, "--range") == 0 && i + 1 < argc) {
      o.range = argv[++i];
      range_given = true;
    } else if (std::strcmp(a, "--meta") == 0 && i + 1 < argc) meta_path = argv[++i];
    else if (std::strcmp(a, "--no-meta") == 0) no_meta = true;
    else if (std::strcmp(a, "--out") == 0 && i + 1 < argc) out_path = argv[++i];
    else if (std::strcmp(a, "--force") == 0) force = true;
    else if (std::strcmp(a, "--print") == 0) print = true;
    else if (std::strcmp(a, "--dump-lut") == 0 && i + 1 < argc) dump_lut = argv[++i];
    else if (std::strcmp(a, "--frames") == 0 && i + 1 < argc) {
      if (!ParseInt64(argv[++i], &v) || v < 1 || v > 64) return Usage();
      o.frames = static_cast<int>(v);
    } else return Usage();
  }
  if (no_meta && !meta_path.empty()) return Usage();
  if (o.matrix != "bt601" && o.matrix != "bt709") return Fail("--matrix must be bt601 or bt709");
  if (o.range != "limited" && o.range != "full") return Fail("--range must be limited or full");
  if (o.shrink + o.feather > 2.0) return Fail("--shrink plus --feather may not exceed 2 pixels");

  std::vector<uint8_t> clip;
  std::string error;
  if (!ReadFile(clip_path, &clip, &error)) return Fail(error);

  // What an existing sidecar already says about the colours and the loop is kept.
  if (out_path.empty()) out_path = SidecarPathFor(clip_path);
  if (!no_meta) {
    const std::string existing = !meta_path.empty() ? meta_path : SidecarPathFor(clip_path);
    if (!meta_path.empty() || FileExists(existing)) {
      std::string text;
      if (!ReadTextFile(existing, &text, &error)) return Fail(error);
      try {
        const ac::Meta m = ac::ParseMeta(text.c_str());
        if (!matrix_given && m.matrix != AC_MATRIX_UNSPECIFIED) o.matrix = m.matrix == AC_MATRIX_BT709 ? "bt709" : "bt601";
        if (!range_given && m.color_range != AC_RANGE_UNSPECIFIED) o.range = m.color_range == AC_RANGE_FULL ? "full" : "limited";
        o.loop = m.loop_hint;
      } catch (const ac::Failure& e) {
        return Fail("the existing sidecar '" + existing + "' cannot be read (" + e.what() + "); use --no-meta to start afresh");
      }
    }
  }
  if (!print && !force && FileExists(out_path)) {
    return Fail("'" + out_path + "' already exists (use --force to replace it, or --print to only show the result)");
  }

  KeyResult r;
  if (!MakeKeyedMeta(clip, o, "alphaclip key", &r, &error)) return Fail(error);

  std::FILE* log = print ? stderr : stdout;
  std::fprintf(log, "key colour: %d,%d,%d (%s; %.1f%% of the border has it, %.1f%% of the picture)\n", r.key[0], r.key[1],
               r.key[2], o.key_auto ? "measured" : "given", r.border_share * 100.0, r.screen_share * 100.0);
  std::fprintf(log, "screen noise in the matte: %.4f (99%% of the border's screen pixels are below it)\n", r.screen_noise);
  std::fprintf(log, "floor %s (%s), ceil %s (%s), balance %s (%s), gamma %s, despill %s\n", Num(r.floor).c_str(),
               o.floor_auto ? "from the noise" : "given", Num(r.ceil).c_str(),
               o.ceil_auto ? "from the subject" : "given", Num(r.balance).c_str(), o.balance_auto ? "chosen" : "given",
               Num(o.gamma).c_str(), Num(o.despill).c_str());
  std::fprintf(log, "the subject (%.1f%% of the picture is well inside it): its matte is on average %.2f x the ceil\n",
               r.subject_share * 100.0, r.spread);
  std::fprintf(log, "with these: %.1f%% of the picture transparent, %.1f%% opaque, %.1f%% in between (%d frames measured, %s %s)\n",
               r.transparent * 100.0, r.opaque * 100.0, (1.0 - r.transparent - r.opaque) * 100.0, r.frames,
               o.matrix.c_str(), o.range.c_str());
  for (const std::string& warning : r.warnings) std::fprintf(log, "warning: %s\n", warning.c_str());

  if (!dump_lut.empty()) {
    std::FILE* f = OpenFile(dump_lut, "wb");
    if (f == nullptr) return Fail("cannot write '" + dump_lut + "'");
    const bool ok = std::fwrite(r.lut.data(), 1, r.lut.size(), f) == r.lut.size();
    if (std::fclose(f) != 0 || !ok) return Fail("cannot write '" + dump_lut + "'");
    std::fprintf(log, "wrote the lookup table (1024 x 32 RGBA) to %s\n", dump_lut.c_str());
  }
  if (print) {
    std::fwrite(r.meta_text.data(), 1, r.meta_text.size(), stdout);
    return 0;
  }
  if (!EnsureParentDirectory(out_path, &error)) return Fail(error);
  if (!WriteTextFile(out_path, r.meta_text, &error)) return Fail(error);
  std::printf("wrote %s\n", out_path.c_str());
  return 0;
}

}  // namespace cli
