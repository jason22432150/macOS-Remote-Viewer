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
    puts("MRV_VIDEO_ORACLE_TEST_OK");
}
