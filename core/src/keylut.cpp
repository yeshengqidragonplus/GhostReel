#include "keylut.h"

#include <algorithm>
#include <cmath>

namespace ac {
namespace {

double Clamp01(double v) { return v < 0 ? 0 : (v > 1 ? 1 : v); }

// What the screen channel is compared with: between the larger (balance 0) and the smaller (balance 1) of the
// other two channels.
double Reference(double a, double b, double balance) {
  return (1.0 - balance) * std::max(a, b) + balance * std::min(a, b);
}

// Integrals from 0 to x of the three "hat" functions that make E(r) linear between r = 0, 1 and 2.
double Hat0(double x) { x = std::min(x, 1.0); return x - 0.5 * x * x; }
double Hat2(double x) { return x <= 1.0 ? 0.0 : 0.5 * (std::min(x, 2.0) - 1.0) * (std::min(x, 2.0) - 1.0); }

}  // namespace

int KeyScreenChannel(const KeyParams& p) {
  int s = 0;
  if (p.key[1] > p.key[s]) s = 1;
  if (p.key[2] > p.key[s]) s = 2;
  return s;
}

double KeyDifference(const KeyParams& p) {
  const int s = KeyScreenChannel(p);
  const double a = p.key[(s + 1) % 3] / 255.0;
  const double b = p.key[(s + 2) % 3] / 255.0;
  return p.key[s] / 255.0 - Reference(a, b, p.balance);
}

double KeyMatte(const KeyParams& p, const double rgb[3]) {
  const int s = KeyScreenChannel(p);
  const int o1 = (s + 1) % 3;
  const int o2 = (s + 2) % 3;
  const double key[3] = {p.key[0] / 255.0, p.key[1] / 255.0, p.key[2] / 255.0};
  const double key_difference = key[s] - Reference(key[o1], key[o2], p.balance);
  const double difference = rgb[s] - Reference(rgb[o1], rgb[o2], p.balance);
  return 1.0 - difference / key_difference;
}

void KeyColor(const KeyParams& p, const double rgb[3], double rgba[4]) {
  const int s = KeyScreenChannel(p);
  const int o1 = (s + 1) % 3;
  const int o2 = (s + 2) % 3;
  const double key[3] = {p.key[0] / 255.0, p.key[1] / 255.0, p.key[2] / 255.0};

  // The matte: 0 where the colour sticks out towards the screen as much as the key colour does, 1 where the
  // screen channel does not stick out at all, more where it lies below the other channels. floor and ceil pick
  // the part of that scale that becomes alpha 0..1.
  const double matte = KeyMatte(p, rgb);
  const double level = Clamp01((matte - p.floor) / (p.ceil - p.floor));
  const double alpha = p.gamma == 1.0 ? level : std::pow(level, p.gamma);

  // observed = alpha * foreground + (1 - alpha) * key, so the premultiplied foreground is what is left after
  // taking the screen's share away.
  double c[3];
  for (int i = 0; i < 3; ++i) c[i] = Clamp01(rgb[i] - (1.0 - alpha) * key[i]);
  // Despill: whatever of the screen channel still sticks out above both other channels is screen light.
  const double excess = c[s] - std::max(c[o1], c[o2]);
  if (excess > 0) c[s] -= p.despill * excess;
  for (int i = 0; i < 3; ++i) rgba[i] = std::min(c[i], alpha);
  rgba[3] = alpha;
}

void BuildKeyLut(const KeyParams& p, uint8_t* out) {
  const double step = 1.0 / (kLutSize - 1);
  for (int g = 0; g < kLutSize; ++g) {
    for (int b = 0; b < kLutSize; ++b) {
      for (int r = 0; r < kLutSize; ++r) {
        const double rgb[3] = {r * step, g * step, b * step};
        double rgba[4];
        KeyColor(p, rgb, rgba);
        uint8_t* texel = out + (static_cast<size_t>(g) * kLutWidth + static_cast<size_t>(b) * kLutSize + r) * 4;
        for (int i = 0; i < 4; ++i) texel[i] = static_cast<uint8_t>(std::floor(rgba[i] * 255.0 + 0.5));
      }
    }
  }
}

void EdgeWeights(double shrink, double feather, float w[3]) {
  shrink = std::min(std::max(shrink, 0.0), kMaxEdgeReach);
  feather = std::min(std::max(feather, 0.0), kMaxEdgeReach - shrink);
  double w0, w2;
  if (feather < 1e-6) {
    w0 = std::max(0.0, 1.0 - shrink);
    w2 = std::max(0.0, shrink - 1.0);
  } else {
    w0 = (Hat0(shrink + feather) - Hat0(shrink)) / feather;
    w2 = (Hat2(shrink + feather) - Hat2(shrink)) / feather;
  }
  w[0] = static_cast<float>(w0);
  w[2] = static_cast<float>(w2);
  w[1] = static_cast<float>(std::max(0.0, 1.0 - w0 - w2));
}

}  // namespace ac
