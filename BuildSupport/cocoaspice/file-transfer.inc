#import <gio/gio.h>

@interface MRVFileTransfer ()
@property(nonatomic, assign) GCancellable *cancellable;
@property(nonatomic, copy) void (^progress)(int64_t, int64_t);
@property(nonatomic, copy) void (^completion)(NSInteger);
@property(nonatomic, assign) GFile **sources;
@property(nonatomic, assign) gint64 lastTick;
@end

@implementation MRVFileTransfer
- (instancetype)init {
    if ((self = [super init])) _cancellable = g_cancellable_new();
    return self;
}
- (void)cancel { g_cancellable_cancel(_cancellable); }
- (void)dealloc {
    if (_sources) {
        for (GFile **cursor = _sources; *cursor; ++cursor) g_object_unref(*cursor);
        g_free(_sources);
    }
    if (_cancellable) g_object_unref(_cancellable);
}
@end

static void mrv_file_progress(goffset current, goffset total, gpointer data) {
    MRVFileTransfer *transfer = (__bridge MRVFileTransfer *)data;
    gint64 now = g_get_monotonic_time();
    if (current != total && now - transfer.lastTick < 100000) return;
    transfer.lastTick = now;
    dispatch_async(dispatch_get_main_queue(), ^{ transfer.progress(current, total); });
}
static void mrv_file_finished(GObject *source, GAsyncResult *result, gpointer data) {
    MRVFileTransfer *transfer = (__bridge_transfer MRVFileTransfer *)data;
    GError *error = NULL;
    gboolean success = spice_main_channel_file_copy_finish(SPICE_MAIN_CHANNEL(source), result, &error);
    NSInteger status = success ? 0 : g_cancellable_is_cancelled(transfer.cancellable) ? 2 : 1;
    g_clear_error(&error); // Do not log untrusted paths, names, or guest error text.
    dispatch_async(dispatch_get_main_queue(), ^{ transfer.completion(status); });
}
