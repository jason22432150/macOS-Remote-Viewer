/* Decode a bounded deterministic fixture using the actual bundled plugins. */
#include <gst/gst.h>
#include <gst/app/gstappsrc.h>
#include <gst/app/gstappsink.h>
#include <gst/video/video.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "gst-video-oracle.h"

#define MAX_INPUT (32 * 1024 * 1024)

static gint bounded_int(const char *s, gint max) {
    char *end = NULL;
    long value = strtol(s, &end, 10);
    return (end && end != s && !*end && value > 0 && value <= max) ? (gint)value : 0;
}
static long long cpu_us(struct timeval t) {
    return (long long)t.tv_sec * 1000000 + t.tv_usec;
}

static guint32 le32(const guint8 *p) {
    return (guint32)p[0] | ((guint32)p[1]<<8) | ((guint32)p[2]<<16) | ((guint32)p[3]<<24);
}
static gboolean push(GstAppSrc *src, const guint8 *data, gsize size, guint index, gboolean timed) {
    GstBuffer *buf = gst_buffer_new_allocate(NULL, size, NULL);
    if (!buf || gst_buffer_fill(buf, 0, data, size) != size) {
        if (buf) gst_buffer_unref(buf);
        return FALSE;
    }
    if (timed) {
        GST_BUFFER_PTS(buf) = index * GST_SECOND / 10;
        GST_BUFFER_DURATION(buf) = GST_SECOND / 10;
    }
    return gst_app_src_push_buffer(src, buf) == GST_FLOW_OK;
}
static void log_caps(GstElement *element, const char *pad_name, const char *label) {
    if (!element) return;
    GstPad *pad = gst_element_get_static_pad(element, pad_name);
    if (!pad) return;
    GstCaps *caps = gst_pad_get_current_caps(pad);
    if (caps) {
        gchar *text = gst_caps_to_string(caps);
        fprintf(stderr, "MRV_DECODE_DIAG caps_%s=%.512s\n", label, text);
        g_free(text);
        gst_caps_unref(caps);
    }
    gst_object_unref(pad);
}

int main(int argc, char **argv) {
    if (argc != 5 && argc != 9 && argc != 10 && argc != 11) return 2;
    gboolean high_res = argc >= 9;
    gboolean nearest = argc == 10 && !strcmp(argv[9], "nearest");
    gboolean sequence = argc == 11 && !strcmp(argv[8], "sequence");
    gboolean raw_nv12 = (argc == 10 && !strcmp(argv[9], "nv12")) ||
                        (sequence && !strcmp(argv[9], "sequence-nv12"));
    gboolean raw_i420 = sequence && !strcmp(argv[9], "sequence-i420");
    gboolean raw_yuv = raw_nv12 || raw_i420;
    if (argc == 11 && (!sequence || !raw_yuv)) return 2;
    gboolean edge_model = argc == 10 && !strcmp(argv[9], "edge-model");
    if (argc == 10 && !nearest && !raw_nv12 && !edge_model) return 2;
    gint width_expected = high_res ? bounded_int(argv[5], 3840) : 64;
    gint height_expected = high_res ? bounded_int(argv[6], 2160) : 48;
    guint frames_expected = high_res ? bounded_int(argv[7], sequence ? 120 : 60) : 6;
    gint first_id = sequence ? bounded_int(argv[10], 512) - 1 : 0;
    gboolean split = high_res && !strcmp(argv[8], "split");
    gboolean solid = high_res && !strcmp(argv[8], "solid");
    if (!width_expected || !height_expected || !frames_expected ||
        width_expected % 4 || height_expected % 2 || (high_res && !split && !solid && !sequence) ||
        (sequence && (width_expected != 1280 || height_expected != 720 || first_id < 0 ||
                      (guint)first_id + frames_expected > 512))) return 2;
    struct stat input_stat;
    if (stat(argv[1], &input_stat) || !S_ISREG(input_stat.st_mode) ||
        input_stat.st_size <= 0 || input_stat.st_size > MAX_INPUT) return 2;
    gst_init(NULL, NULL);
    gchar *data = NULL;
    gsize len = 0;
    if (!g_file_get_contents(argv[1], &data, &len, NULL) || !len || len > MAX_INPUT) return 2;
    GstElement *pipe = gst_pipeline_new("probe");
    GstElement *src = gst_element_factory_make("appsrc", "src");
    GstElement *parser = strcmp(argv[3], "-") ? gst_element_factory_make(argv[3], "parser") : NULL;
    GstElement *decoder = gst_element_factory_make(argv[4], "decoder");
    GstElement *convert = raw_yuv ? NULL : gst_element_factory_make("videoconvert", "convert");
    GstElement *sink = gst_element_factory_make("appsink", "sink");
    if (!pipe || !src || (strcmp(argv[3], "-") && !parser) || !decoder || (!raw_yuv && !convert) || !sink) return 3;
    /* A hard RGB edge is a valid oracle only when chroma interpolation is
       explicitly controlled. Do not change the production converter. */
    if (nearest) {
        GParamSpec *property = g_object_class_find_property(G_OBJECT_GET_CLASS(convert), "chroma-resampler");
        if (!property || !G_IS_PARAM_SPEC_ENUM(property) ||
            !(property->flags & G_PARAM_WRITABLE) || !(property->flags & G_PARAM_READABLE)) {
            fprintf(stderr, "MRV_DECODE_DIAG nearest property unavailable\n");
            return 3;
        }
        GEnumClass *klass = g_type_class_ref(G_PARAM_SPEC_VALUE_TYPE(property));
        const GEnumValue *value = g_enum_get_value_by_nick(klass, "nearest");
        if (!value) {
            g_type_class_unref(klass);
            fprintf(stderr, "MRV_DECODE_DIAG nearest enum unavailable\n");
            return 3;
        }
        gint requested = value->value, actual = -1;
        g_object_set(convert, "chroma-resampler", requested, NULL);
        g_object_get(convert, "chroma-resampler", &actual, NULL);
        g_type_class_unref(klass);
        if (actual != requested) {
            fprintf(stderr, "MRV_DECODE_DIAG nearest readback mismatch\n");
            return 3;
        }
        printf("MRV_CHROMA_RESAMPLER nearest\n");
    }
    GstCaps *caps = gst_caps_from_string(argv[2]);
    const char *expected_format = raw_nv12 ? "NV12" : raw_i420 ? "I420" : "RGB";
    GstCaps *out = gst_caps_new_simple("video/x-raw", "format", G_TYPE_STRING, expected_format,
                                       "width", G_TYPE_INT, width_expected,
                                       "height", G_TYPE_INT, height_expected, NULL);
    if (!caps || !out) return 3;
    g_object_set(src, "caps", caps, "format", GST_FORMAT_TIME, NULL);
    g_object_set(sink, "caps", out, "sync", FALSE, "max-buffers", 12u, NULL);
    gst_caps_unref(caps);
    gst_caps_unref(out);
    gst_bin_add_many(GST_BIN(pipe), src, decoder, sink, NULL);
    if (convert) gst_bin_add(GST_BIN(pipe), convert);
    if (parser) gst_bin_add(GST_BIN(pipe), parser);
    gboolean linked = parser ? gst_element_link_many(src, parser, decoder, NULL)
                             : gst_element_link(src, decoder);
    linked = linked && (raw_yuv ? gst_element_link(decoder, sink)
                                 : gst_element_link_many(decoder, convert, sink, NULL));
    int code = 4;
    guint count = 0;
    guint64 validated_samples = 0, blended_pixels = 0, reference_pixels = 0;
    const char *stage = "resource-before";
    struct rusage before, after;
    if (getrusage(RUSAGE_SELF, &before)) goto done;
    gint64 total_start = g_get_monotonic_time();
    stage = "link";
    if (!linked) goto done;
    stage = "playing";
    if (gst_element_set_state(pipe, GST_STATE_PLAYING) == GST_STATE_CHANGE_FAILURE) goto done;
    stage = "input";
    if (len >= 32 && !memcmp(data, "DKIF", 4)) {
        gsize off = 32;
        guint index = 0;
        while (off < len) {
            if (len - off < 12 || index >= frames_expected) goto done;
            guint32 n = le32((guint8 *)data + off);
            off += 12;
            if (!n || n > len - off || !push(GST_APP_SRC(src), (guint8 *)data + off, n, index++, TRUE)) goto done;
            off += n;
        }
        if (index != frames_expected) goto done;
    } else if (!push(GST_APP_SRC(src), (guint8 *)data, len, 0, FALSE)) goto done;
    stage = "input-eos";
    if (gst_app_src_end_of_stream(GST_APP_SRC(src)) != GST_FLOW_OK) goto done;
    stage = "pull";
    gint64 start = g_get_monotonic_time();
    for (;;) {
        GstSample *sample = gst_app_sink_try_pull_sample(GST_APP_SINK(sink), GST_SECOND);
        if (!sample) {
            GstBus *bus = gst_element_get_bus(pipe);
            GstMessage *msg = gst_bus_pop_filtered(bus, GST_MESSAGE_ERROR);
            gst_object_unref(bus);
            if (msg) {
                GError *err = NULL;
                gst_message_parse_error(msg, &err, NULL);
                fprintf(stderr, "decoder pipeline error: %s\n", err ? err->message : "unknown");
                if (err) g_error_free(err);
                gst_message_unref(msg);
                stage = "bus-error";
                goto done;
            }
            if (gst_app_sink_is_eos(GST_APP_SINK(sink))) break;
            if (g_get_monotonic_time() - start > 15000000) { stage = "pull-timeout"; goto done; }
            continue;
        }
        stage = "sample-caps-or-map";
        GstStructure *st = gst_caps_get_structure(gst_sample_get_caps(sample), 0);
        gint width = 0, height = 0;
        GstVideoInfo info;
        GstVideoFrame frame;
        GstBuffer *buf = gst_sample_get_buffer(sample);
        gboolean valid = gst_structure_get_int(st, "width", &width) &&
                         gst_structure_get_int(st, "height", &height) &&
                         width == width_expected && height == height_expected &&
                         g_strcmp0(gst_structure_get_string(st, "format"), expected_format) == 0 &&
                         gst_video_info_from_caps(&info, gst_sample_get_caps(sample)) &&
                         gst_video_frame_map(&frame, &info, buf, GST_MAP_READ);
        if (!valid) {
            fprintf(stderr, "MRV_DECODE_DIAG sample frame=%u width=%d height=%d format=%s buffer_bytes=%zu\n",
                    count, width, height, g_strcmp0(gst_structure_get_string(st, "format"), expected_format) == 0 ? expected_format : "other",
                    (size_t)gst_buffer_get_size(buf));
        }
        if (valid && raw_yuv) {
            stage = "nv12-samples";
            const guint8 *y_plane = GST_VIDEO_FRAME_PLANE_DATA(&frame, 0);
            const guint8 *uv_plane = GST_VIDEO_FRAME_PLANE_DATA(&frame, 1);
            gint ys = GST_VIDEO_FRAME_PLANE_STRIDE(&frame, 0);
            gint uvs = GST_VIDEO_FRAME_PLANE_STRIDE(&frame, 1);
            const guint8 *v_plane = raw_i420 ? GST_VIDEO_FRAME_PLANE_DATA(&frame, 2) : NULL;
            gint vs = raw_i420 ? GST_VIDEO_FRAME_PLANE_STRIDE(&frame, 2) : 0;
            valid = y_plane && uv_plane && ys >= width &&
                    (raw_i420 ? (v_plane && uvs >= width/2 && vs >= width/2) : uvs >= width);
            for (gint y = 0; valid && y < height; ++y) {
                for (gint x = 0; x < width; ++x) {
                    guint sample = y_plane[(gsize)y * ys + x];
                    gboolean blue = sequence ? mrv_sequence_blue(first_id + count, x, width) : split && x >= width / 2;
                    guint expected = blue ? 41 : 81;
                    if (!mrv_yuv_sample(sample, expected)) {
                        fprintf(stderr, "MRV_DECODE_DIAG nv12_y frame=%u x=%d y=%d actual=%u expected=%u\n",
                                count, x, y, sample, expected);
                        valid = FALSE;
                        break;
                    }
                    ++validated_samples;
                    const guint8 *uv = uv_plane + (gsize)(y / 2) * uvs + (raw_i420 ? x/2 : (x & ~1));
                    unsigned v = raw_i420 ? v_plane[(gsize)(y/2)*vs + x/2] : uv[1];
                    unsigned r, g, b;
                    mrv_bt601_rgb(sample, uv[0], v, &r, &g, &b);
                    if (!mrv_rgb_sample(r, g, b, blue ? width-1 : 0, width, TRUE, FALSE)) {
                        fprintf(stderr, "MRV_DECODE_DIAG reference_rgb frame=%u x=%d y=%d rgb=%u,%u,%u\n",
                                count, x, y, r, g, b);
                        valid = FALSE;
                        break;
                    }
                    ++reference_pixels;
                }
            }
            for (gint y = 0; valid && y < height / 2; ++y) {
                for (gint x = 0; x < width; x += 2) {
                    const guint8 *p = uv_plane + (gsize)y * uvs + (raw_i420 ? x/2 : x);
                    unsigned actual_v = raw_i420 ? v_plane[(gsize)y*vs + x/2] : p[1];
                    gboolean blue = sequence ? mrv_sequence_blue(first_id + count, x, width) : split && x >= width / 2;
                    guint u = blue ? 240 : 90, v = blue ? 110 : 240;
                    if (!mrv_yuv_sample(p[0], u) || !mrv_yuv_sample(actual_v, v)) {
                        fprintf(stderr, "MRV_DECODE_DIAG nv12_uv frame=%u x=%d y=%d actual=%u,%u expected=%u,%u\n",
                                count, x, y, p[0], actual_v, u, v);
                        valid = FALSE;
                        break;
                    }
                    validated_samples += 2;
                }
            }
            gst_video_frame_unmap(&frame);
        } else if (valid) {
            const guint8 *pixels = GST_VIDEO_FRAME_PLANE_DATA(&frame, 0);
            gint stride = GST_VIDEO_FRAME_PLANE_STRIDE(&frame, 0);
            stage = "stride";
            valid = pixels != NULL && stride >= width * 3;
            if (!valid)
                fprintf(stderr, "MRV_DECODE_DIAG stride frame=%u actual=%d required=%d\n", count, stride, width * 3);
            if (valid) {
                guint64 mismatch = 0, near_boundary = 0;
                stage = "pixel";
                for (gint y = 0; y < height; ++y) {
                    const guint8 *row = pixels + (gsize)y * stride;
                    for (gint x = 0; x < width; ++x) {
                        const guint8 *p = row + 3 * x;
                        gboolean blue = split && x >= width / 2;
                        gboolean strict = mrv_rgb_sample(p[0], p[1], p[2], x, width, split, FALSE);
                        gboolean accepted = mrv_rgb_sample(p[0], p[1], p[2], x, width, split, edge_model);
                        if (!strict && accepted) ++blended_pixels;
                        if (!accepted) {
                            if (!mismatch)
                                fprintf(stderr, "MRV_DECODE_DIAG first_pixel frame=%u x=%d y=%d rgb=%u,%u,%u expected=%s stride=%d\n",
                                        count, x, y, p[0], p[1], p[2], blue ? "blue" : "red", stride);
                            ++mismatch;
                            if (split && abs(x - width / 2) <= 4) ++near_boundary;
                        }
                    }
                }
                if (mismatch)
                    fprintf(stderr, "MRV_DECODE_DIAG pixel_counts mismatches=%llu near_boundary=%llu total=%llu\n",
                            (unsigned long long)mismatch, (unsigned long long)near_boundary,
                            (unsigned long long)width * height);
                valid = mismatch == 0;
            }
            gst_video_frame_unmap(&frame);
        }
        gst_sample_unref(sample);
        if (!valid) goto done;
        stage = "excess-frames";
        if (++count > frames_expected) goto done;
        stage = "pull";
    }
    stage = "frame-count";
    if (count != frames_expected) goto done;
    stage = "resource-after";
    if (getrusage(RUSAGE_SELF, &after)) goto done;
    long long elapsed = g_get_monotonic_time() - total_start;
    if (!split && !sequence)
        printf("MRV_DECODE_OK frames=%u width=%d height=%d red_pixels=%u elapsed_us=%lld\n",
               count, width_expected, height_expected, count * width_expected * height_expected,
               (long long)(g_get_monotonic_time() - start));
    printf("MRV_DECODE_METRICS frames=%u width=%d height=%d validated_pixels=%llu wall_us=%lld cpu_us=%lld peak_rss_bytes=%lld\n",
           count, width_expected, height_expected,
           (unsigned long long)count * width_expected * height_expected, elapsed,
           cpu_us(after.ru_utime) + cpu_us(after.ru_stime) -
           cpu_us(before.ru_utime) - cpu_us(before.ru_stime), (long long)after.ru_maxrss);
    if (raw_yuv) {
        printf("MRV_NV12_ORACLE samples=%llu\n", (unsigned long long)validated_samples);
        printf("MRV_NV12_REFERENCE_RGB pixels=%llu\n", (unsigned long long)reference_pixels);
    }
    if (sequence)
        printf("MRV_SEQUENCE_ORACLE first=%d last=%u frames=%u format=%s\n",
               first_id, first_id + count - 1, count, expected_format);
    if (edge_model)
        printf("MRV_RGB_EDGE_ORACLE blended_pixels=%llu\n", (unsigned long long)blended_pixels);
    code = 0;
done:
    if (code) {
        fprintf(stderr, "MRV_DECODE_DIAG failure stage=%s frames_validated=%u expected=%u\n", stage, count, frames_expected);
        log_caps(parser, "src", "parser");
        log_caps(decoder, "src", "decoder");
        log_caps(convert, "src", "convert");
        GstBus *bus = gst_element_get_bus(pipe);
        GstMessage *msg = gst_bus_pop_filtered(bus, GST_MESSAGE_ERROR);
        if (msg) {
            GError *err = NULL;
            gst_message_parse_error(msg, &err, NULL);
            fprintf(stderr, "decoder pipeline error: %.300s\n", err ? err->message : "unknown");
            if (err) g_error_free(err);
            gst_message_unref(msg);
        }
        gst_object_unref(bus);
    }
    gst_element_set_state(pipe, GST_STATE_NULL);
    gst_object_unref(pipe);
    g_free(data);
    return code;
}
