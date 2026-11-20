// Internal. The "keyed" mode's colour lookup table and the weights of the edge pass. Both are computed here, once,
// from the sidecar's numbers, so that every binding draws from the same table and the same weights instead of
// repeating the arithmetic in its own language. The rules are documented in docs/m7-notes.md.
#pragma once

#include <cstddef>
#include <cstdint>

namespace ac {

constexpr int kLutSize = 32;                                  // nodes per axis
constexpr int kLutWidth = kLutSize * kLutSize;                // 1024: 32 slices of 32 x 32 side by side
constexpr int kLutHeight = kLutSize;                          // 32
constexpr size_t kLutBytes = static_cast<size_t>(kLutWidth) * kLutHeight * 4;  // RGBA8

// The lowest "screen channel minus the other two" a key colour may have (in 0..1): below it the colour is too
// close to grey to key on.
constexpr double kMinKeyDifference = 0.125;

// "ceil" may lie above 1: the matte of a subject whose screen channel lies BELOW the reference is above 1, and a
// ceil up there keeps the soft edges of such a subject from coming out too opaque.
constexpr double kMaxKeyCeil = 4.0;

// Edge pass limits: shrink + feather may reach this many pixels (the pass reads a 13-texel neighbourhood).
constexpr double kMaxEdgeReach = 2.0;

struct KeyParams {
  int key[3] = {0, 255, 0};  // the screen colour as it comes out of the decoder and the YUV -> RGB step, 0..255
  double floor = 0.0;        // matte value that becomes fully transparent
  double ceil = 1.0;         // matte value that becomes fully opaque (floor < ceil <= kMaxKeyCeil)
  double gamma = 1.0;        // exponent applied to the matte after floor / ceil
  double balance = 0.0;      // 0: compare the screen channel with the LARGER of the other two, 1: with the smaller
  double despill = 1.0;      // how much of the screen channel that still sticks out of the colour is removed
};

// 0, 1 or 2: the channel of the key colour that carries the screen (the largest one; the first of equals).
int KeyScreenChannel(const KeyParams& p);

// "Screen channel minus the reference of the other two" of the key colour itself, in 0..1 (may be <= 0).
double KeyDifference(const KeyParams& p);

// The matte of one colour (components 0..1) before floor / ceil / gamma: 0 for the key colour, 1 where the screen
// channel equals the reference of the other two, above 1 where it lies below it, negative where the colour is
// "more screen" than the key colour.
double KeyMatte(const KeyParams& p, const double rgb[3]);

// Fills a kLutWidth x kLutHeight RGBA8 image: texel (x = blue * 32 + red, y = green) holds what the colour
// (red, green, blue) / 31 becomes: PREMULTIPLIED colour in RGB (the screen subtracted, never above alpha) and
// alpha in A. `out` must hold kLutBytes. The parameters must be valid (KeyDifference >= kMinKeyDifference,
// floor < ceil): the sidecar parser checks that.
void BuildKeyLut(const KeyParams& p, uint8_t* out);

// The same function for one colour (components 0..1), without the table: `rgba` gets premultiplied colour and
// alpha in 0..1. BuildKeyLut is this at the 32^3 nodes, rounded to 8 bits.
void KeyColor(const KeyParams& p, const double rgb[3], double rgba[4]);

// The edge pass computes three erosions of the alpha around a pixel (none, 1 pixel, 2 pixels) and mixes them:
// alpha = w[0] * e0 + w[1] * e1 + w[2] * e2. The weights are the average of "erode by r pixels" (linear between
// whole pixels) for r from `shrink` to `shrink + feather`. shrink >= 0, feather >= 0, shrink + feather <= 2.
void EdgeWeights(double shrink, double feather, float w[3]);

}  // namespace ac
