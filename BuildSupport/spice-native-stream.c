/* Real TLS Display Channel / native primary pixel probe, no AppKit. */
#include <spice-client.h>
#include <spice/protocol.h>
#include <spice/enums.h>
#include <glib.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>

static GMainLoop *loop;
static GByteArray *ca;
static const char *port;
static gboolean failed, closing;
static unsigned main_open, display_open, colors;
static gint64 deadline, completed;
static int result = 1;

static void invalidate(SpiceChannel *channel, gint x, gint y, gint w, gint h, gpointer unused) {
    (void)x; (void)y; (void)w; (void)h; (void)unused;
    SpiceDisplayPrimary p;
    if (!spice_display_channel_get_primary(channel, 0, &p)) return;
    if (p.width != 640 || p.height != 480 || !p.data ||
        p.stride < p.width * 4 || p.format != SPICE_SURFACE_FMT_32_xRGB) {
        failed = TRUE;
        return;
    }
    unsigned color = 0;
    const guint8 *first = p.data;
    if (first[2] >= 180 && first[1] <= 70 && first[0] <= 70) color = 1;
    if (first[1] >= 180 && first[2] <= 70 && first[0] <= 70) color = 2;
    if (first[0] >= 180 && first[1] <= 70 && first[2] <= 70) color = 3;
    if (!color) return; /* initial blank surface is not a frame */
    for (gint row = 0; row < p.height; ++row) {
        const guint8 *pixel = p.data + (gsize)row * p.stride;
        for (gint col = 0; col < p.width; ++col, pixel += 4) {
            unsigned primary = 3-color;
            if (pixel[primary] < 180 || pixel[(primary+1)%3] > 70 ||
                pixel[(primary+2)%3] > 70) {
                failed = TRUE;
                fprintf(stderr,"MRV_STREAM_PIXEL_MISMATCH color=%u x=%d y=%d rgb=%u,%u,%u\n",
                        color,col,row,pixel[2],pixel[1],pixel[0]);
                return;
            }
        }
    }
    if (color == colors) return;
    if (color != colors+1) { failed = TRUE; return; }
    colors = color;
    printf("MRV_STREAM_PRIMARY color=%u pixels=307200\n", colors);
    fflush(stdout);
    if (colors == 3) completed = g_get_monotonic_time();
}

static void channel_event(SpiceChannel *channel, SpiceChannelEvent event, gpointer unused) {
    (void)unused;
    if (closing) return;
    if (event == SPICE_CHANNEL_OPENED) {
        if (SPICE_IS_MAIN_CHANNEL(channel) && ++main_open != 1) failed = TRUE;
        if (SPICE_IS_DISPLAY_CHANNEL(channel) && ++display_open != 1) failed = TRUE;
    } else if (event == SPICE_CHANNEL_CLOSED || event == SPICE_CHANNEL_ERROR_CONNECT ||
               event == SPICE_CHANNEL_ERROR_TLS || event == SPICE_CHANNEL_ERROR_LINK ||
               event == SPICE_CHANNEL_ERROR_AUTH || event == SPICE_CHANNEL_ERROR_IO ||
               event == SPICE_CHANNEL_SWITCHING) failed = TRUE;
}
static void channel_new(SpiceSession *session, SpiceChannel *channel, gpointer unused) {
    (void)session; (void)unused;
    g_signal_connect(channel,"channel-event",G_CALLBACK(channel_event),NULL);
    if (SPICE_IS_DISPLAY_CHANNEL(channel)) {
        g_signal_connect(channel,"display-invalidate",G_CALLBACK(invalidate),NULL);
        if (!spice_channel_connect(channel)) failed = TRUE;
    }
}
static gboolean tick(gpointer unused) {
    (void)unused;
    gint64 now = g_get_monotonic_time();
    if (failed || now >= deadline || (completed && now-completed >= 3000000)) {
        result = failed || colors != 3 || main_open != 1 || display_open != 1;
        printf("MRV_STREAM_STATE main=%u display=%u colors=%u failed=%d\n",
               main_open,display_open,colors,failed);
        fflush(stdout);
        g_main_loop_quit(loop);
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}
static gboolean drain(gpointer unused) {
    (void)unused;
    g_main_loop_quit(loop);
    return G_SOURCE_REMOVE;
}
static void *worker(void *unused) {
    (void)unused;
    GMainContext *ctx = g_main_context_default();
    if (!g_main_context_acquire(ctx)) return NULL;
    g_main_context_push_thread_default(ctx);
    loop = g_main_loop_new(ctx,FALSE);
    SpiceSession *session = spice_session_new();
    char *secure[] = {"all",NULL};
    g_object_set(session,"host","127.0.0.1","port",NULL,"tls-port",port,
                 "password","mrv-ci-synthetic-ticket","cert-subject","CN=mrv-ci.test",
                 "ca",ca,"secure-channels",secure,"verify",SPICE_SESSION_VERIFY_SUBJECT,
                 "proxy",NULL,"pubkey",NULL,"enable-audio",FALSE,"enable-usbredir",FALSE,NULL);
    g_signal_connect(session,"channel-new",G_CALLBACK(channel_new),NULL);
    deadline = g_get_monotonic_time()+20*G_USEC_PER_SEC;
    if (!spice_session_connect(session)) failed = TRUE;
    g_timeout_add(25,tick,NULL);
    g_main_loop_run(loop);
    closing=TRUE;
    spice_session_disconnect(session);
    g_timeout_add(300,drain,NULL);
    g_main_loop_run(loop);
    g_object_unref(session);
    g_main_loop_unref(loop);
    g_main_context_pop_thread_default(ctx);
    g_main_context_release(ctx);
    return NULL;
}
int main(int argc,char **argv) {
    if (argc==2 && !strcmp(argv[1],"--layout")) {
        printf("%zu %zu %zu %zu %zu %zu %zu %zu %u %u %u %u %u %u %u %u %u %u %u %u\n",
               sizeof(SpiceLinkHeader),offsetof(SpiceLinkMess,channel_type),
               offsetof(SpiceLinkMess,num_common_caps),offsetof(SpiceLinkMess,caps_offset),
               offsetof(SpiceLinkReply,num_common_caps),offsetof(SpiceLinkReply,caps_offset),
               sizeof(SpiceMiniDataHeader),offsetof(SpiceMiniDataHeader,size),
               SPICE_COMMON_CAP_MINI_HEADER,SPICE_CHANNEL_MAIN,SPICE_CHANNEL_DISPLAY,
               SPICE_MSG_MAIN_INIT,SPICE_MSG_MAIN_MULTI_MEDIA_TIME,
               SPICE_MSG_DISPLAY_SURFACE_CREATE,SPICE_MSG_DISPLAY_STREAM_CREATE,
               SPICE_MSG_DISPLAY_STREAM_DATA,SPICE_MSG_DISPLAY_STREAM_DESTROY,
               SPICE_STREAM_FLAGS_TOP_DOWN,SPICE_VIDEO_CODEC_TYPE_MJPEG,SPICE_VIDEO_CODEC_TYPE_H264);
        return 0;
    }
    if (argc!=3) return 2;
    gchar *bytes=NULL; gsize len=0;
    if (!g_file_get_contents(argv[1],&bytes,&len,NULL) || !len || len>512*1024) {
        g_free(bytes); return 2;
    }
    ca=g_byte_array_new_take((guint8*)bytes,len);
    char *end=NULL;
    long n=strtol(argv[2],&end,10);
    if (!end || *end || n<1 || n>65535) return 2;
    port=argv[2];
    pthread_t thread;
    if (pthread_create(&thread,NULL,worker,NULL)) return 2;
    pthread_join(thread,NULL);
    g_byte_array_unref(ca);
    if (!result) puts("MRV_NATIVE_COMPRESSED_STREAM_OK");
    return result;
}
