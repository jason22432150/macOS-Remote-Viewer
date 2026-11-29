/* Test-only oracle for the aligned red/blue 8-bit 4:2:0 synthetic fixture. */
#ifndef MRV_VIDEO_ORACLE_H
#define MRV_VIDEO_ORACLE_H
#include <stdbool.h>
#include <stdlib.h>

/* Limited-range BT.601 source fixture, with a bounded lossy-codec tolerance. */
static inline bool mrv_yuv_sample(unsigned sample, unsigned expected) {
    return abs((int)sample - (int)expected) <= 12;
}

/* Independent limited-range BT.601 nearest-chroma reference conversion.
 * Inputs are already verified 8-bit NV12 samples. This is not the app renderer. */
static inline unsigned mrv_clip_rgb(int value) {
    return value < 0 ? 0u : value > 255 ? 255u : (unsigned)value;
}
static inline void mrv_bt601_rgb(unsigned y, unsigned u, unsigned v,
                                 unsigned *r, unsigned *g, unsigned *b) {
    int c = (int)y - 16, d = (int)u - 128, e = (int)v - 128;
    *r = mrv_clip_rgb((298*c + 409*e + 128) / 256);
    *g = mrv_clip_rgb((298*c - 100*d - 208*e + 128) / 256);
    *b = mrv_clip_rgb((298*c + 516*d + 128) / 256);
}

/* Ten macroblock-aligned bars: nine bits plus parity, unique frame ID
 * for the bounded sequence experiment. */
static inline bool mrv_sequence_blue(unsigned id, int x, int width) {
    unsigned bar = (unsigned)(x / (width / 10));
    if (bar < 9) return (id >> bar) & 1u;
    unsigned parity = 0;
    for (unsigned bit = 0; bit < 9; ++bit) parity ^= (id >> bit) & 1u;
    return parity != 0;
}
static inline bool mrv_rgb_sample(unsigned r, unsigned g, unsigned b,
                                  int x, int width, bool split, bool edge_model) {
    bool blue = split && x >= width / 2;
    if ((blue ? b : r) >= 180 && g <= 70 && (blue ? r : b) <= 70)
        return true;
    /* The measured NV12-to-RGB interpolation is one red-side column,
       not a free exclusion strip. Require a bounded red/blue mixture.
       This oracle is used only alongside an independent full NV12 check. */
    return edge_model && split && x == width / 2 - 1 &&
           r >= 120 && r <= 195 && b >= 120 && b <= 195 && g <= 70;
}
#endif
