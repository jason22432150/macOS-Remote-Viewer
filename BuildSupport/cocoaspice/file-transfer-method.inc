- (nullable MRVFileTransfer *)pve_sendFiles:(NSArray<NSURL *> *)urls
                                  progress:(void (^)(int64_t, int64_t))progress
                                completion:(void (^)(NSInteger))completion {
    if (!urls.count || urls.count > 32) return nil;
    __block MRVFileTransfer *transfer = nil;
    [CSMain.sharedInstance syncWith:^{
        SpiceMainChannel *main = self.main;
        gboolean connected = FALSE;
        if (main) g_object_get(main, "agent-connected", &connected, NULL);
        if (!main || !connected || self.sessionReadOnly ||
            spice_main_channel_agent_test_capability(main, VD_AGENT_CAP_FILE_XFER_DISABLED)) return;
        MRVFileTransfer *candidate = [[MRVFileTransfer alloc] init];
        candidate.progress = progress;
        candidate.completion = completion;
        candidate.sources = g_new0(GFile *, urls.count + 1);
        for (NSUInteger i = 0; i < urls.count; ++i) {
            const char *path = urls[i].fileSystemRepresentation;
            if (!urls[i].isFileURL || !path) return;
            candidate.sources[i] = g_file_new_for_path(path);
        }
        transfer = candidate;
        gpointer retained = (__bridge_retained void *)candidate;
        spice_main_channel_file_copy_async(main, candidate.sources, G_FILE_COPY_NONE,
                                           candidate.cancellable, mrv_file_progress, retained,
                                           mrv_file_finished, retained);
    }];
    return transfer;
}
