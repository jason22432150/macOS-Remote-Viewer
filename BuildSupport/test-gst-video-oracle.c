#include "gst-video-oracle.h"
#include <assert.h>
#include <stdio.h>
int main(void) {
    assert(mrv_rgb_sample(253, 0, 0, 0, 1920, true, false));
    assert(mrv_rgb_sample(0, 0, 253, 960, 1920, true, false));
    assert(!mrv_rgb_sample(158, 40, 152, 959, 1920, true, false));
    assert(mrv_rgb_sample(158, 40, 152, 959, 1920, true, true));
    assert(mrv_rgb_sample(156, 36, 148, 959, 1920, true, true));
    assert(!mrv_rgb_sample(158, 40, 152, 958, 1920, true, true));
    assert(!mrv_rgb_sample(158, 40, 152, 960, 1920, true, true));
    assert(!mrv_rgb_sample(158, 40, 152, 959, 1920, false, true));
    assert(!mrv_rgb_sample(0, 0, 0, 959, 1920, true, true));
    assert(!mrv_rgb_sample(158, 71, 152, 959, 1920, true, true));
    assert(!mrv_rgb_sample(158, 40, 196, 959, 1920, true, true));
    assert(mrv_yuv_sample(81, 81));
    assert(mrv_yuv_sample(93, 81));
    assert(!mrv_yuv_sample(94, 81));
    assert(!mrv_yuv_sample(240, 90));
    unsigned r, g, b;
    mrv_bt601_rgb(81, 90, 240, &r, &g, &b);
    assert(r == 255 && g == 0 && b == 0);
    mrv_bt601_rgb(41, 240, 110, &r, &g, &b);
    assert(r == 0 && g == 0 && b == 255);
    mrv_bt601_rgb(16, 128, 128, &r, &g, &b);
    assert(r == 0 && g == 0 && b == 0);
    mrv_bt601_rgb(235, 128, 128, &r, &g, &b);
    assert(r == 255 && g == 255 && b == 255);
    puts("MRV_VIDEO_ORACLE_TEST_OK");
}
