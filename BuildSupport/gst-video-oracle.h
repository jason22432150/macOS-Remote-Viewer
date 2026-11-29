/* Test-only oracle for the aligned red/blue 8-bit 4:2:0 synthetic fixture. */
#ifndef MRV_VIDEO_ORACLE_H
#define MRV_VIDEO_ORACLE_H
#include <stdbool.h>
#include <stdlib.h>

/* Limited-range BT.601 source fixture, with a bounded lossy-codec tolerance. */
static inline bool mrv_yuv_sample(unsigned sample, unsigned expected) {
    return abs((int)sample - (int)expected) <= 12;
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
