#!/usr/bin/env python3
"""對鎖定的 CocoaSpice checkout 套用 Homebrew 相容 overlay。"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = Path(__file__).resolve().parent
CHECKOUT = ROOT / "ThirdParty" / "CocoaSpice"


def overlay_gst_ios_init(checkout: Path) -> None:
    source = OVERLAY / "gst_ios_init.m"
    target = checkout / "Sources" / "CocoaSpice" / "gst_ios_init.m"
    shutil.copyfile(source, target)


def _replace_once(path: Path, replacements: list[tuple[str, str]]) -> None:
    text = path.read_text()
    for old, new in replacements:
        if old not in text:
            raise SystemExit(f"找不到 {path.name} 預期片段:\n{old}")
        text = text.replace(old, new, 1)
    path.write_text(text)


def overlay_csmain(checkout: Path) -> None:
    path = checkout / "Sources" / "CocoaSpice" / "CSMain.m"
    text = path.read_text()
    replacements = [
        (
            "    if ((_main_context = g_main_context_new()) == NULL) {",
            "    // Homebrew spice-gtk 沒有 spice_util_set_main_context，改跑 default context。\n"
            "    if ((_main_context = g_main_context_ref(g_main_context_default())) == NULL) {",
        ),
        (
            "            spice_util_set_main_context(_main_context);\n",
            "            // spice_util_set_main_context 僅存在於 UTM spice-gtk fork。\n",
        ),
        (
            "            spice_util_set_main_context(NULL);\n",
            "",
        ),
    ]
    for old, new in replacements:
        if old not in text:
            raise SystemExit(f"找不到 CSMain.m 預期片段:\n{old}")
        text = text.replace(old, new, 1)
    path.write_text(text)
    _replace_once(path, [
        ('#import <pthread.h>', '#import <pthread.h>\n#import <stdlib.h>'),
        ("    gint _loop_quit;", "    gint _loop_quit;\n    dispatch_semaphore_t _workerReady;\n    BOOL _workerOwnsContext;"),
        ("""    gst_ios_init();
    
    g_main_context_ref(self->_main_context);
    g_main_context_push_thread_default(self->_main_context);""",
         """    g_main_context_ref(self->_main_context);
    // Acquire explicitly: push_thread_default has no return value and merely
    // emits a critical on failure. Never report a worker that lacks ownership.
    if (!g_main_context_acquire(self->_main_context)) {
        self->_workerOwnsContext = NO;
        dispatch_semaphore_signal(self->_workerReady);
        g_main_context_unref(self->_main_context);
        return NULL;
    }
    g_main_context_push_thread_default(self->_main_context);
    gst_ios_init();
    self->_workerOwnsContext = YES;
    dispatch_semaphore_signal(self->_workerReady);"""),
        ("""    g_main_context_pop_thread_default(self->_main_context);
    g_main_context_unref(self->_main_context);""",
         """    g_main_context_pop_thread_default(self->_main_context);
    g_main_context_release(self->_main_context);
    g_main_context_unref(self->_main_context);"""),
        ("""            if (pthread_create(&spiceThread, &qosAttribute, &spice_main_loop, (__bridge_retained void *)self) != 0) {
                return NO;
            }
            self.running = YES;
            self.spiceThread = spiceThread;""",
         """            _workerReady = dispatch_semaphore_create(0);
            _workerOwnsContext = NO;
            void *retainedSelf = (__bridge_retained void *)self;
            int result = pthread_create(&spiceThread, &qosAttribute, &spice_main_loop, retainedSelf);
            pthread_attr_destroy(&qosAttribute);
            if (result != 0) {
                CFBridgingRelease(retainedSelf);
                return NO;
            }
            // Do not let the AppKit thread create channels until the worker
            // owns the default context and has initialized GStreamer.
            dispatch_semaphore_wait(_workerReady, DISPATCH_TIME_FOREVER);
            if (!_workerOwnsContext) {
                pthread_join(spiceThread, NULL);
                return NO;
            }
            self.running = YES;
            self.spiceThread = spiceThread;"""),
        ("""    g_main_context_invoke_full(self.glibMainContext,
                               G_PRIORITY_DEFAULT,
                               callBlockInMainContext,
                               data,
                               cleanupBlock);""",
         """    if (g_main_context_is_owner(self.glibMainContext)) {
        callBlockInMainContext(data);
        cleanupBlock(data);
        return;
    }
    // invoke_full may acquire an idle default context and execute inline on
    // the caller. Explicit attachment preserves worker-only dispatch.
    GSource *source = g_idle_source_new();
    g_source_set_priority(source, G_PRIORITY_DEFAULT);
    g_source_set_callback(source, callBlockInMainContext, data, cleanupBlock);
    g_source_attach(source, self.glibMainContext);
    g_source_unref(source);"""),
    ])
    # Replace the whole pinned upstream default handler rather than attempting
    # to recognize secrets in arbitrary native diagnostic text.
    text = path.read_text()
    start = text.index("static void logHandler(")
    end = text.index("\nvoid *spice_main_loop(", start)
    old = text[start:end]
    if "log_domain, message" not in old or "handler(line);" not in old:
        # Refuse drift in the pinned upstream handler.
        raise SystemExit("unexpected upstream CSMain log handler")
    new = r"""static void logHandler(const gchar *log_domain, GLogLevelFlags log_level,
                       const gchar *message, gpointer user_data)
{
    // Never forward arbitrary domains or formatted native messages to stdout,
    // stderr, OSLog or the optional callback. They may contain credentials.
    (void)log_domain;
    (void)message;
    if ((log_level & (G_LOG_LEVEL_INFO | G_LOG_LEVEL_DEBUG)) != 0) return;
    const char *level = "UNKNOWN";
    if (log_level & G_LOG_LEVEL_ERROR) level = "ERROR";
    else if (log_level & G_LOG_LEVEL_CRITICAL) level = "CRITICAL";
    else if (log_level & G_LOG_LEVEL_WARNING) level = "WARNING";
    else if (log_level & G_LOG_LEVEL_MESSAGE) level = "MESSAGE";
    if ((log_level & G_LOG_LEVEL_CRITICAL) &&
        g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_GLIB_TRACE"), "1") == 0) {
        uint64_t tid = 0;
        pthread_threadid_np(NULL, &tid);
        fprintf(stderr, "MRV_GLIB_CRITICAL tid=%llu appkit=%d ownsDefault=%d\n",
                (unsigned long long)tid, pthread_main_np(),
                g_main_context_is_owner(g_main_context_default()));
        fflush(stderr);
    }
    @autoreleasepool {
        LogHandler_t handler = (__bridge LogHandler_t)user_data;
        if (handler) {
            handler([NSString stringWithFormat:@"%s GLib (details suppressed)\n", level]);
        } else {
            fprintf(stdout, "%s GLib (details suppressed)\n", level);
            fflush(stdout);
        }
    }
}
"""
    path.write_text(text[:start] + new + text[end:])
    _replace_once(path, [
        ("""    gst_ios_init();
    self->_workerOwnsContext = YES;""",
         """    gst_ios_init();
    // Synthetic warning only, enabled by the validated startup probe in CI.
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_NATIVE_LOG_CANARY"), "1") == 0) {
        g_log("mrv-test-private-domain", G_LOG_LEVEL_WARNING,
              "%s", "mrv-test-private-native-message");
        fprintf(stdout, "MRV_NATIVE_LOG_CANARY_EMITTED\\n");
        fflush(stdout);
    }
    self->_workerOwnsContext = YES;"""),
    ])


def overlay_worker_lifecycle(checkout: Path) -> None:
    path = checkout / "Sources" / "CocoaSpice" / "CSMain.m"
    _replace_once(path, [
        ("""@property (nonatomic, nullable, strong) dispatch_group_t group;""",
         """@property (nonatomic, nullable, strong) dispatch_group_t group;
@property (nonatomic, nullable, strong) dispatch_group_t admissionGroup;"""),
        ("""    BOOL _workerOwnsContext;""",
         """    BOOL _workerOwnsContext;
    NSLock *_submissionLock;
    dispatch_group_t _acceptedWork;
    BOOL _acceptingWork;"""),
        ("""        g_log_set_default_handler(logHandler, NULL);
    }
    return self;""",
         """        _submissionLock = [[NSLock alloc] init];
        _acceptedWork = dispatch_group_create();
        _acceptingWork = NO;
        g_log_set_default_handler(logHandler, NULL);
    }
    return self;"""),
        ("""- (BOOL)spiceStart {
    @synchronized (self) {""",
         """- (BOOL)spiceStart {
    // Lifecycle operations belong to the external owner, never a worker
    // callback which could be waiting for the owner to complete a join.
    if (g_main_context_is_owner(_main_context)) return NO;
    @synchronized (self) {"""),
        ("""            self.running = YES;
            self.spiceThread = spiceThread;""",
         """            self.running = YES;
            self.spiceThread = spiceThread;
            [_submissionLock lock];
            _acceptingWork = YES;
            [_submissionLock unlock];"""),
        ("""- (void)spiceStop {
    @synchronized (self) {
        if (self.running) {
            void *status;
            g_atomic_int_set(&_loop_quit, TRUE);""",
         """- (void)spiceStop {
    // Never join the current worker or wait on its own admission group.
    if (g_main_context_is_owner(_main_context)) return;
    @synchronized (self) {
        if (self.running) {
            void *status;
            // Callers must first retire sessions and GPU work. This is a
            // drain of CSMain submissions, not of every GLib/GStreamer source.
            [_submissionLock lock];
            _acceptingWork = NO;
            [_submissionLock unlock];
            dispatch_group_wait(_acceptedWork, DISPATCH_TIME_FOREVER);
            g_atomic_int_set(&_loop_quit, TRUE);"""),
        ("""        dispatch_group_leave(block.group);
    }
}""",
         """        dispatch_group_leave(block.group);
    }
    if (block.admissionGroup) {
        dispatch_group_leave(block.admissionGroup);
    }
}"""),
        ("""    // invoke_full may acquire an idle default context and execute inline on
    // the caller. Explicit attachment preserves worker-only dispatch.
    GSource *source = g_idle_source_new();
    g_source_set_priority(source, G_PRIORITY_DEFAULT);
    g_source_set_callback(source, callBlockInMainContext, data, cleanupBlock);
    g_source_attach(source, self.glibMainContext);
    g_source_unref(source);""",
         """    // External submissions are admitted atomically with attachment.
    // The lifecycle lock is separate: stop can wait for admitted work
    // without preventing nested submissions from the current worker.
    [_submissionLock lock];
    if (!_acceptingWork) {
        [_submissionLock unlock];
        // The upstream void API cannot report rejection. Drop the block
        // without executing native operations off-worker or stranding a
        // syncWith caller's dispatch group.
        cleanupBlock(data);
        return;
    }
    block.admissionGroup = _acceptedWork;
    dispatch_group_enter(_acceptedWork);
    GSource *source = g_idle_source_new();
    g_source_set_priority(source, G_PRIORITY_DEFAULT);
    g_source_set_callback(source, callBlockInMainContext, data, cleanupBlock);
    g_source_attach(source, self.glibMainContext);
    [_submissionLock unlock];
    g_source_unref(source);"""),
        ("""    // Synthetic warning only, enabled by the validated startup probe in CI.
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_NATIVE_LOG_CANARY"), "1") == 0) {""",
         """    // Synthetic warning only, once per process even across restarts.
    static gint canaryEmitted = 0;
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_NATIVE_LOG_CANARY"), "1") == 0 &&
        g_atomic_int_compare_and_exchange(&canaryEmitted, 0, 1)) {"""),
        ("""- (BOOL)isCurrentContextMain {
    return g_main_context_is_owner(self.glibMainContext);
}""",
         """- (BOOL)isCurrentContextMain {
    return g_main_context_is_owner(self.glibMainContext);
}

// Idle worker only. No live SPICE sessions, channels, renderer or GPU
// operations are allowed during this startup integration probe.
- (BOOL)mrvVerifyWorkerLifecycle {
    if (!pthread_main_np() || !self.running ||
        g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") != 0) return NO;
    for (NSUInteger round = 0; round < 3; round++) {
        __block NSUInteger completed = 0;
        __block BOOL valid = YES;
        for (NSUInteger index = 0; index < 128; index++) {
            [self asyncWith:^{
                if (pthread_main_np() || !self.isCurrentContextMain) valid = NO;
                if (index == 0) {
                    // Reentrant sync executes on the owning worker.
                    [self syncWith:^{
                        if (!self.isCurrentContextMain) valid = NO;
                    }];
                    // A worker cannot stop/join itself.
                    [self spiceStop];
                }
                completed++;
            }];
        }
        [self spiceStop];
        if (!valid || completed != 128 || self.running) return NO;

        // Both APIs must reject external work when stopped, and the
        // synchronous caller must return rather than hang.
        [self asyncWith:^{ completed++; }];
        [self syncWith:^{ completed++; }];
        if (completed != 128 || ![self spiceStart]) return NO;
        [self syncWith:^{
            if (!self.isCurrentContextMain || pthread_main_np()) valid = NO;
        }];
        if (!valid || completed != 128) return NO;
    }
    [self spiceStop];
    return !self.running;
}"""),
    ])


def overlay_display_initial_frame(checkout: Path) -> None:
    """第一次掛 renderer 時把完整 framebuffer 拷到 Metal，避免畫面留下黑色區塊。

    只改 `Sources/CocoaSpice/`：Xcode 的 CocoaSpiceNoUsb target 編譯這份來源
    （NoUsb 目錄是同一組檔案的 symlink）。
    """
    display = checkout / "Sources" / "CocoaSpice" / "CSDisplay.m"
    renderer = checkout / "Sources" / "CocoaSpice" / "CSDisplay+Renderer.m"
    protected = checkout / "Sources" / "CocoaSpice" / "CSDisplay+Protected.h"

    _replace_once(
        display,
        [
            (
                """- (void)updateVisibleAreaWithRect:(CGRect)rect {
    CGRect primary = self.canvasArea;
    CGRect visible = CGRectIntersection(primary, rect);
    if (CGRectIsNull(visible)) {
        SPICE_DEBUG("[CocoaSpice] The monitor area is not intersecting primary surface");
        self.ready = NO;
        self.visibleArea = CGRectZero;
    } else {
        self.visibleArea = visible;
    }
    self.displaySize = self.visibleArea.size;
    if (!self.isGLEnabled) {
        [self rebuildCanvasTexture];
    }
    [self rebuildDisplayVertices];
    self.ready = YES;
}""",
                """- (void)updateVisibleAreaWithRect:(CGRect)rect {
    CGRect primary = self.canvasArea;
    CGRect visible = CGRectIntersection(primary, rect);
    if (CGRectIsNull(visible) || CGRectIsEmpty(visible)) {
        SPICE_DEBUG("[CocoaSpice] The monitor area is not intersecting primary surface");
        self.ready = NO;
        self.visibleArea = CGRectZero;
        self.displaySize = CGSizeZero;
        return;
    }
    self.visibleArea = visible;
    self.displaySize = self.visibleArea.size;
    // vertices 與 ready 必須在第一次 canvas blit 之前就緒，否則第一幀全畫面
    // copy 會被 renderer 丟掉，之後只剩 dirty region，畫面會留下黑色區塊。
    [self rebuildDisplayVertices];
    self.ready = YES;
    if (!self.isGLEnabled) {
        [self rebuildCanvasTexture];
    } else {
        [self invalidate];
    }
}""",
            ),
            (
                """#endif /* TARGET_OS_SIMULATOR */
    [self drawRegion:visibleArea];
}""",
                """#endif /* TARGET_OS_SIMULATOR */
    [self rebuildDisplayVertices];
    if (self.vertices) {
        self.ready = YES;
    }
    [self drawRegion:visibleArea];
}""",
            ),
            (
                """    self.canvasData = NULL;
    self.canvasBuffer = NULL; // no more new draws
    if (self.canvasIsBusy) {""",
                """    self.canvasData = NULL;
    self.canvasBuffer = NULL; // no more new draws
    // guest 改解析度會銷毀舊 surface；不可把上一張 canvas 的 dirty rect
    // 帶到新的較小 buffer，否則 didModifyRange 會超出長度並 abort。
    self.canvasDirtyRect = CGRectZero;
    if (self.canvasIsBusy) {""",
            ),
            (
                """    self.numVertices = sizeof(quadVertices) / sizeof(CSRenderVertex);
}

- (void)drawRegion:(CGRect)rect {
    if (!self.canvasData || !self.canvasBuffer) {
        return; // not ready to draw yet
    }
    self.canvasIsBusy = YES;
    NSInteger pixelSize = (self.canvasFormat == SPICE_SURFACE_FMT_32_xRGB) ? 4 : 2;
    // create draw region
    MTLRegion region = {
        { rect.origin.x-self.visibleArea.origin.x, rect.origin.y-self.visibleArea.origin.y, 0 }, // MTLOrigin
        { rect.size.width, rect.size.height, 1} // MTLSize
    };
    NSUInteger offset = (NSUInteger)(rect.origin.y*self.canvasStride + rect.origin.x*pixelSize);
    NSUInteger totalBytes = rect.size.width*rect.size.height*pixelSize;
#if TARGET_OS_OSX || TARGET_OS_SIMULATOR
    for (NSUInteger i = 0; i < rect.size.height; i++) {
#if TARGET_OS_SIMULATOR
        memcpy(self.canvasBuffer.contents + offset + i*self.canvasStride,
               self.canvasData + offset + i*self.canvasStride,
               rect.size.width*pixelSize);
#else /* !TARGET_OS_SIMULATOR */
        [self.canvasBuffer didModifyRange:NSMakeRange(offset+i*self.canvasStride,
                                                      rect.size.width*pixelSize)];
#endif /* TARGET_OS_SIMULATOR */
    }
#endif
    dispatch_semaphore_t drawCompletedEvent = dispatch_semaphore_create(0);
    [self copyBuffer:self.canvasBuffer""",
                """    self.numVertices = sizeof(quadVertices) / sizeof(CSRenderVertex);
}

/// 把目前 CPU framebuffer 完整上傳到 Metal。必須在 SPICE context 上呼叫。
- (void)repaintCurrentFramebuffer {
    // 與 canvas 同一時間點重抓 cursor shape，讓第一幀 snapshot 含 overlay。
    self.cursor.display = self;
    if (self.isGLEnabled) {
        [self invalidate];
        return;
    }
    [self rebuildDisplayVertices];
    if (!CGRectIsEmpty(self.visibleArea) && self.canvasData && self.canvasBuffer && self.vertices) {
        self.ready = YES;
        [self drawRegion:self.visibleArea];
        return;
    }
    [self invalidate];
}

/// 把 damage rect 裁成 canvas 內的整數像素。視窗自動改解析度時，
/// 上一張 surface 的 dirty region 可能比新 buffer 大。
- (CGRect)clippedDrawRect:(CGRect)rect {
    CGRect bounds = self.canvasArea;
    if (CGRectIsEmpty(bounds)) {
        return CGRectNull;
    }
    if (!CGRectIsEmpty(self.visibleArea)) {
        CGRect visible = CGRectIntersection(bounds, self.visibleArea);
        if (!CGRectIsNull(visible) && !CGRectIsEmpty(visible)) {
            bounds = visible;
        }
    }
    CGRect clipped = CGRectIntersection(rect, bounds);
    if (CGRectIsNull(clipped) || CGRectIsEmpty(clipped)) {
        return CGRectNull;
    }
    clipped = CGRectIntersection(CGRectIntegral(clipped), bounds);
    if (CGRectIsNull(clipped) || CGRectIsEmpty(clipped)) {
        return CGRectNull;
    }
    return clipped;
}

- (void)drawRegion:(CGRect)rect {
    if (!self.canvasData || !self.canvasBuffer || self.canvasStride <= 0) {
        return; // not ready to draw yet
    }
    rect = [self clippedDrawRect:rect];
    if (CGRectIsNull(rect) || CGRectIsEmpty(rect)) {
        return;
    }
    NSInteger pixelSize = (self.canvasFormat == SPICE_SURFACE_FMT_32_xRGB) ? 4 : 2;
    NSInteger x = (NSInteger)rect.origin.x;
    NSInteger y = (NSInteger)rect.origin.y;
    NSInteger width = (NSInteger)rect.size.width;
    NSInteger height = (NSInteger)rect.size.height;
    if (x < 0 || y < 0 || width <= 0 || height <= 0 || pixelSize <= 0) {
        return;
    }
    NSUInteger stride = (NSUInteger)self.canvasStride;
    NSUInteger rowBytes = (NSUInteger)width * (NSUInteger)pixelSize;
    if (rowBytes == 0 || rowBytes > stride || (NSUInteger)x > (stride - rowBytes) / (NSUInteger)pixelSize) {
        return;
    }
    NSUInteger offset = (NSUInteger)y * stride + (NSUInteger)x * (NSUInteger)pixelSize;
    NSUInteger bufferLength = self.canvasBuffer.length;
    NSUInteger maxHeight = 0;
    for (NSInteger row = 0; row < height; row++) {
        NSUInteger end = self.canvasBufferOffset + offset + (NSUInteger)row * stride + rowBytes;
        if (end > bufferLength) {
            break;
        }
        maxHeight = (NSUInteger)row + 1;
    }
    if (maxHeight == 0) {
        return;
    }
    height = (NSInteger)maxHeight;
    NSInteger destX = x - (NSInteger)self.visibleArea.origin.x;
    NSInteger destY = y - (NSInteger)self.visibleArea.origin.y;
    if (self.canvasTexture) {
        NSInteger maxWidth = (NSInteger)self.canvasTexture.width - destX;
        NSInteger maxDestHeight = (NSInteger)self.canvasTexture.height - destY;
        if (destX < 0 || destY < 0 || maxWidth <= 0 || maxDestHeight <= 0) {
            return;
        }
        if (width > maxWidth) {
            width = maxWidth;
            rowBytes = (NSUInteger)width * (NSUInteger)pixelSize;
        }
        if (height > maxDestHeight) {
            height = maxDestHeight;
        }
    }
    if (self.canvasIsBusy) {
        rect.size.width = width;
        rect.size.height = height;
        self.canvasDirtyRect = CGRectUnion(self.canvasDirtyRect, rect);
        return;
    }
    self.canvasIsBusy = YES;
    MTLRegion region = {
        { destX, destY, 0 },
        { width, height, 1 }
    };
#if TARGET_OS_OSX || TARGET_OS_SIMULATOR
    for (NSUInteger i = 0; i < (NSUInteger)height; i++) {
        NSUInteger location = self.canvasBufferOffset + offset + i * stride;
#if TARGET_OS_SIMULATOR
        memcpy(self.canvasBuffer.contents + location,
               self.canvasData + offset + i * stride,
               rowBytes);
#else /* !TARGET_OS_SIMULATOR */
        [self.canvasBuffer didModifyRange:NSMakeRange(location, rowBytes)];
#endif /* TARGET_OS_SIMULATOR */
    }
#endif
    [self copyBuffer:self.canvasBuffer""",
            ),
            (
                """        [self rebuildDisplayVertices];
    }];
    // possibly retrigger cursor rebuild
    self.cursor.display = self;
}""",
                """        [self rebuildDisplayVertices];
        // device 就緒後才重建 cursor texture。太早呼叫時 rebuildCursorWithSize
        // 會直接 return，hasCursor 維持 NO：滑鼠輸入正常，但 overlay 要等到
        // guest 下次送 cursor shape 才出現。
        self.cursor.display = self;
    }];
}""",
            ),
        ],
    )

    _replace_once(
        renderer,
        [
            (
                """#import "CSRenderer.h"
#import <stdatomic.h>""",
                """#import "CSRenderer.h"
#import "CSMain.h"
#import <stdatomic.h>""",
            ),
            (
                """- (void)addRenderer:(id<CSRenderer>)renderer {
    NSArray<id<CSRenderer>> *renderers = self.renderers;
    if (![renderers containsObject:renderer]) {
        self.renderers = [renderers arrayByAddingObject:renderer];
    }
    if (!self.device) {
        self.device = renderer.device;
    } else {
        NSAssert(self.device == renderer.device, @"Cannot use two renderers from different Metal devices!");
    }
    [renderer invalidateRenderSource:self withCompletion:nil];
}""",
                """- (void)addRenderer:(id<CSRenderer>)renderer {
    NSArray<id<CSRenderer>> *renderers = self.renderers;
    BOOL isNewRenderer = ![renderers containsObject:renderer];
    if (isNewRenderer) {
        self.renderers = [renderers arrayByAddingObject:renderer];
    }
    BOOL needsDevice = (self.device == nil);
    if (needsDevice) {
        self.device = renderer.device;
    } else {
        NSAssert(self.device == renderer.device, @"Cannot use two renderers from different Metal devices!");
    }
    if (isNewRenderer || needsDevice) {
        // setDevice 是丟到 SPICE thread 的 async；必須在同一條 queue 再拷一次
        // 目前 framebuffer，否則 Metal texture 可能只有後來的 dirty tiles。
        [CSMain.sharedInstance asyncWith:^{
            [self repaintCurrentFramebuffer];
        }];
    } else {
        [renderer invalidateRenderSource:self withCompletion:nil];
    }
}""",
            ),
        ],
    )

    _replace_once(
        protected,
        [
            (
                """@property (nonatomic) BOOL hasInitialConfig;

/// Create a new display for a given channel and monitor""",
                """@property (nonatomic) BOOL hasInitialConfig;

/// 在 renderer／device 就緒後，把目前 framebuffer 完整呈現一次。
- (void)repaintCurrentFramebuffer;

/// Create a new display for a given channel and monitor""",
            ),
        ],
    )


def overlay_renderer_worker_registration(checkout: Path) -> None:
    """Serialize renderer membership and source capture with native display updates."""
    root = checkout / "Sources" / "CocoaSpice"
    path = root / "CSDisplay+Renderer.m"
    _replace_once(path, [
        ("""- (void)addRenderer:(id<CSRenderer>)renderer {
    NSArray<id<CSRenderer>> *renderers = self.renderers;
    BOOL isNewRenderer""",
         """- (void)addRenderer:(id<CSRenderer>)renderer {
    // Do not capture worker-owned texture/vertex fields on AppKit.
    [CSMain.sharedInstance syncWith:^{
    NSArray<id<CSRenderer>> *renderers = self.renderers;
    BOOL isNewRenderer"""),
        ("""        [renderer invalidateRenderSource:self withCompletion:nil];
    }
}

- (void)removeRenderer:(id<CSRenderer>)renderer {
    NSMutableArray<id<CSRenderer>> *renderers = [self.renderers mutableCopy];
    [renderers removeObject:renderer];
    self.renderers = renderers;
    [renderer disableRender];
}""",
         """        [renderer invalidateRenderSource:self withCompletion:nil];
    }
    }];
}

- (void)removeRenderer:(id<CSRenderer>)renderer {
    [CSMain.sharedInstance syncWith:^{
        NSMutableArray<id<CSRenderer>> *renderers = [self.renderers mutableCopy];
        // A repeated removal must not disable a renderer now used elsewhere.
        if (![renderers containsObject:renderer]) return;
        [renderers removeObject:renderer];
        self.renderers = renderers;
        // The worker submits all older source snapshots before this clear;
        // no later invalidation can find this renderer in the old list.
        [renderer disableRender];
    }];
}

- (NSUInteger)mrvRendererCount {
    // Probe only; return a sentinel if the worker did not admit the query.
    if (![[[NSProcessInfo processInfo] environment][@"MRV_ENABLE_INTEGRATION_PROBES"] isEqualToString:@"1"])
        return NSUIntegerMax;
    __block NSUInteger count = NSUIntegerMax;
    [CSMain.sharedInstance syncWith:^{ count = self.renderers.count; }];
    return count;
}"""),
    ])
    _replace_once(root / "include" / "CSDisplay+Renderer.h", [
        ("- (void)removeRenderer:(id<CSRenderer>)renderer NS_SWIFT_NAME(removeRenderer(_:));",
         "- (void)removeRenderer:(id<CSRenderer>)renderer NS_SWIFT_NAME(removeRenderer(_:));\n"
         "/// Integration-only count on the owning worker.\n"
         "- (NSUInteger)mrvRendererCount NS_SWIFT_NAME(mrvRendererCount());"),
    ])


def pkgconfig_tokens(*args: str) -> list[str]:
    output = subprocess.check_output(["pkg-config", *args], text=True)
    return [token for token in output.split() if token]


def swift_string_list(values: list[str]) -> str:
    inner = ", ".join(f'"{item}"' for item in values)
    return f"[{inner}]"


def overlay_renderer_protected_category(checkout: Path) -> None:
    """公開 header 已宣告 `CSDisplay (Renderer)`；內部 header 必須用不同 category 名稱。"""
    path = checkout / "Sources" / "CocoaSpice" / "CSDisplay+Renderer_Protected.h"
    _replace_once(
        path,
        [
            (
                "@interface CSDisplay (Renderer)\n",
                "@interface CSDisplay (RendererProtected)\n",
            )
        ],
    )


def overlay_metal_renderer_diagnostics(checkout: Path) -> None:
    """消除 CocoaSpiceRenderer 在 Xcode Issues 出現的協議／initializer 警告。

    公開 header 不能只 forward-declare `CSRenderer` 就去 conform；
    `_CSRendererSourceData` 的介面多了未實作的 `device:` 參數。
    """
    header = checkout / "Sources" / "CocoaSpiceRenderer" / "include" / "CSMetalRenderer.h"
    impl = checkout / "Sources" / "CocoaSpiceRenderer" / "CSMetalRenderer.m"
    protocol_header = checkout / "Sources" / "CocoaSpiceRenderer" / "CSRenderer.h"
    public_protocol_header = checkout / "Sources" / "CocoaSpiceRenderer" / "include" / "CSRenderer.h"
    for path in (header, impl, protocol_header):
        if not path.is_file():
            raise SystemExit(f"找不到 {path}")

    text = protocol_header.read_text()
    if "#ifndef CSRenderer_h" not in text:
        protocol_header.write_text(
            "#ifndef CSRenderer_h\n#define CSRenderer_h\n\n" + text.rstrip() + "\n\n#endif /* CSRenderer_h */\n"
        )
    shutil.copyfile(protocol_header, public_protocol_header)

    _replace_once(
        header,
        [
            (
                "@protocol CSRenderSource;\n@protocol CSRenderer;\n",
                '#import "CSRenderer.h"\n@protocol CSRenderSource;\n',
            )
        ],
    )
    _replace_once(
        impl,
        [
            (
                "- (instancetype)init NS_UNAVAILABLE;\n"
                "- (nullable instancetype)initWithRenderSource:(id<CSRenderSource>)renderSource device:(id<MTLDevice>)device;\n"
                "- (nullable instancetype)initWithRenderSource:(id<CSRenderSource>)renderSource atOffset:(CGPoint)offset device:(id<MTLDevice>)device NS_DESIGNATED_INITIALIZER;",
                "- (instancetype)init NS_UNAVAILABLE;\n"
                "- (nullable instancetype)initWithRenderSource:(id<CSRenderSource>)renderSource;\n"
                "- (nullable instancetype)initWithRenderSource:(id<CSRenderSource>)renderSource atOffset:(CGPoint)offset NS_DESIGNATED_INITIALIZER;",
            )
        ],
    )


def overlay_metal_renderer_complete_pending_draws(impl: Path) -> None:
    """copyBuffer completion 綁在下一次 draw；沒 drawable 或 disableRender 時必須立刻放掉。"""
    _replace_once(
        impl,
        [
            (
                """    if (renderPassDescriptor == nil || currentDrawable == nil) {
        return;
    }""",
                """    if (renderPassDescriptor == nil || currentDrawable == nil) {
        // 沒有 drawable 也要完成 copyBuffer callback，否則共用 spice thread 會卡住所有連線。
        [self _completeDraw];
        return;
    }""",
            ),
            (
                """- (void)disableRender {
    dispatch_async(dispatch_get_main_queue(), ^{
        self.renderSourceData = nil;
        self.renderNeedsUpdate = NO;
    });
}""",
                """- (void)disableRender {
    dispatch_async(dispatch_get_main_queue(), ^{
        // 先放掉等待中的 copyBuffer completion，再清畫面狀態。
        [self _completeDraw];
        self.renderSourceData = nil;
        self.renderNeedsUpdate = NO;
    });
}""",
            ),
        ],
    )


def overlay_metal_frame_observation(checkout: Path) -> None:
    """Notify only after a real draw command buffer completes successfully."""
    root = checkout / "Sources" / "CocoaSpiceRenderer"
    _replace_once(root / "include" / "CSMetalRenderer.h", [
        ("/// Modify upscaler and downscaler settings",
         "/// Optional callback on the main queue after a successful GPU draw. Set on main.\n"
         "@property (nonatomic, copy, nullable) void (^frameRenderedHandler)(void);\n\n"
         "/// Modify upscaler and downscaler settings"),
    ])
    _replace_once(root / "CSMetalRenderer.m", [
        ("""    [commandBuffer presentDrawable:currentDrawable];

    [commandBuffer addCompletedHandler:^(id<MTLCommandBuffer> commandBuffer) {
        dispatch_async(dispatch_get_main_queue(), ^{
            [self _completeDraw];
        });
    }];""",
         """    [commandBuffer presentDrawable:currentDrawable];

    // Capture the handler at submission, never read a newer session's handler
    // when an older GPU command buffer completes.
    void (^frameHandler)(void) = self.frameRenderedHandler;
    [commandBuffer addCompletedHandler:^(id<MTLCommandBuffer> commandBuffer) {
        BOOL rendered = commandBuffer.status == MTLCommandBufferStatusCompleted;
        dispatch_async(dispatch_get_main_queue(), ^{
            [self _completeDraw];
            if (rendered && frameHandler) {
                frameHandler();
            }
        });
    }];"""),
    ])


def overlay_connection_pve_api(checkout: Path) -> None:
    """Expose a typed PVE configuration API inside the pinned CocoaSpice implementation."""
    source = checkout / "Sources" / "CocoaSpice"
    header = source / "include" / "CSConnection.h"
    impl = source / "CSConnection.m"
    declaration = """/// Configure a CA-verified, TLS-only PVE connection before connect.
- (BOOL)configurePVEHost:(NSString *)host
                 tlsPort:(NSString *)tlsPort
                   proxy:(nullable NSString *)proxy
                      ca:(NSData *)ca
             certSubject:(NSString *)subject
                password:(NSString *)password;
/// Terminal PVE teardown; never reuse this connection after calling it.
- (BOOL)disconnectPVEAndClearCredentials;
/// Integration-only query of native proxy credential presence (never values).
- (BOOL)hasPVEProxyCredentials;
/// Query on the SPICE worker when the agent capability callback fires.
- (BOOL)hasPVEClipboardCapability;

"""
    implementation = """- (BOOL)configurePVEHost:(NSString *)host
                 tlsPort:(NSString *)tlsPort
                   proxy:(NSString *)proxy
                      ca:(NSData *)ca
             certSubject:(NSString *)subject
                password:(NSString *)password
{
    if (!host.length || !tlsPort.length || !ca.length || !subject.length) {
        return NO;
    }
    __block BOOL configured = NO;
    [CSMain.sharedInstance syncWith:^{
        if (!self.spiceSession) return;
        self.isTLSOnly = YES;
        gchar *channels[] = { "all", NULL };
        g_object_set(self.spiceSession,
                 "host", host.UTF8String,
                 "tls-port", tlsPort.UTF8String,
                 "port", NULL,
                 "password", password.UTF8String,
                 "cert-subject", subject.UTF8String,
                 "secure-channels", channels,
                 "enable-audio", FALSE,
                 "enable-usbredir", FALSE,
                 "verify", SPICE_SESSION_VERIFY_SUBJECT,
                 // Empty string explicitly disables proxy; NULL re-reads SPICE_PROXY.
                 "proxy", proxy.length ? proxy.UTF8String : "",
                 "pubkey", NULL,
                 NULL);
        // Reject an invalid native proxy rather than silently connecting direct.
        SpiceURI *appliedProxy = spice_session_get_proxy_uri(self.spiceSession);
        if ((proxy.length > 0) != (appliedProxy != NULL)) return;
        GByteArray *caArray = g_byte_array_new();
        g_byte_array_append(caArray, ca.bytes, (guint)ca.length);
        g_object_set(self.spiceSession, "ca", caArray, NULL);
        g_byte_array_unref(caArray);
        configured = YES;
    }];
    return configured;
}

- (BOOL)disconnectPVEAndClearCredentials {
    __block BOOL cleared = NO;
    [CSMain.sharedInstance syncWith:^{
        SpiceSession *session = self.spiceSession;
        if (!session) return;
        // Keep credentials available for every live channel. Only clear them
        // after terminal disconnect, not when the main channel authenticates.
        spice_session_disconnect(session);
        SpiceURI *proxy = spice_session_get_proxy_uri(session);
        if (proxy) {
            // Clear the existing URI in place, including any other references.
            spice_uri_set_user(proxy, NULL);
            spice_uri_set_password(proxy, NULL);
        }
        // Host can contain an opaque PVE signed destination, not just DNS.
        g_object_set(session, "password", NULL, "host", NULL, NULL);
        gchar *password = NULL;
        gchar *host = NULL;
        g_object_get(session, "password", &password, "host", &host, NULL);
        cleared = (!password || !*password) && (!host || !*host) &&
                  (!proxy || (!spice_uri_get_user(proxy) && !spice_uri_get_password(proxy)));
        g_free(password);
        g_free(host);
    }];
    return cleared;
}

- (BOOL)hasPVEProxyCredentials {
    __block BOOL present = NO;
    [CSMain.sharedInstance syncWith:^{
        if (!self.spiceSession) return;
        SpiceURI *proxy = spice_session_get_proxy_uri(self.spiceSession);
        if (proxy) {
            const gchar *user = spice_uri_get_user(proxy);
            const gchar *password = spice_uri_get_password(proxy);
            present = user && *user && password && *password;
        }
    }];
    return present;
}

- (BOOL)hasPVEClipboardCapability {
    return self.spiceMain &&
        spice_main_channel_agent_test_capability(self.spiceMain, VD_AGENT_CAP_CLIPBOARD_BY_DEMAND);
}

"""
    _replace_once(header, [("- (BOOL)connect;", declaration + "- (BOOL)connect;")])
    _replace_once(impl, [
        ("""- (instancetype)initWithHost:(NSString *)host port:(NSString *)port {
    if (self = [super init]) {
        self.spiceSession = spice_session_new();
        self.host = host;
        self.port = port;
        [self finishInit];
    }
    return self;
}""",
         """- (instancetype)initWithHost:(NSString *)host port:(NSString *)port {
    if (self = [super init]) {
        // The PVE adapter uses this initializer after spiceStart succeeds.
        [CSMain.sharedInstance syncWith:^{
            self.spiceSession = spice_session_new();
            self.host = host;
            self.port = port;
            [self finishInit];
        }];
    }
    return self;
}"""),
        ("""- (BOOL)connect {
    return spice_session_connect(self.spiceSession);
}

- (void)disconnect {
    spice_session_disconnect(self.spiceSession);
}""",
         implementation + """- (BOOL)connect {
    // Channel creation and coroutine scheduling must share the GLib context.
    __block BOOL initiated = NO;
    [CSMain.sharedInstance syncWith:^{
        initiated = spice_session_connect(self.spiceSession);
    }];
    return initiated;
}

- (void)disconnect {
    [CSMain.sharedInstance syncWith:^{
        spice_session_disconnect(self.spiceSession);
    }];
}"""),
    ])


def overlay_session_sharing_category(checkout: Path) -> None:
    """`CSSession.m` 私有 `(Sharing)` 與公開 `CSSession+Sharing.h` 同名，會 duplicate category。

    `SharingPrivate` 只讓 `CSSession.m` 編譯期看得到 `-createDefaultShareReadme`；
    方法仍實作在 `CSSession+Sharing.m` 的公開 `(Sharing)` category。
    """
    path = checkout / "Sources" / "CocoaSpice" / "CSSession.m"
    _replace_once(
        path,
        [
            (
                "@interface CSSession (Sharing)\n",
                "@interface CSSession (SharingPrivate)\n",
            )
        ],
    )


def overlay_package_swift(checkout: Path) -> None:
    path = checkout / "Package.swift"
    text = path.read_text()
    marker = '.headerSearchPath("ExternalHeaders/spice-client-glib-2.0")]),'
    if marker not in text:
        raise SystemExit("找不到 Package.swift 的 CocoaSpice cSettings 結尾")

    # Homebrew GLib／spice-gtk header 的 Doxygen 標記會灌爆 Xcode Issues。
    cflags = pkgconfig_tokens("--cflags", "spice-client-glib-2.0", "glib-2.0", "gstreamer-1.0")
    cflags.append("-Wno-documentation")
    libs = pkgconfig_tokens("--libs", "spice-client-glib-2.0", "glib-2.0", "gstreamer-1.0")
    replacement = (
        '.headerSearchPath("ExternalHeaders/spice-client-glib-2.0"),\n'
        f"                .unsafeFlags({swift_string_list(cflags)})],\n"
        "            linkerSettings: [\n"
        f"                .unsafeFlags({swift_string_list(libs)})]),"
    )
    text = text.replace(marker, replacement, 1)

    renderer_marker = (
        '            resources: [\n'
        '                .process("CSShaders.metal")]),'
    )
    if renderer_marker not in text:
        raise SystemExit("找不到 Package.swift 的 CocoaSpiceRenderer resources 結尾")
    text = text.replace(
        renderer_marker,
        '            resources: [\n'
        '                .process("CSShaders.metal")],\n'
        "            cSettings: [\n"
        '                .unsafeFlags(["-Wno-documentation"])]),',
        1,
    )
    path.write_text(text)


def overlay_horizontal_scroll_compatibility(checkout: Path) -> None:
    """Shift+wheel compatibility, atomic on the GLib context and preserving held Shift."""
    source = checkout / "Sources" / "CocoaSpice"
    header = source / "include" / "CSInput.h"
    impl = source / "CSInput.m"
    _replace_once(header, [
        ("/// Sends a mouse button without moving the mouse",
         "/// Opt-in Shift+wheel compatibility; not a native horizontal scroll event.\n"
         "- (void)sendHorizontalScrollCompatibility:(CSInputButton)buttonMask dx:(CGFloat)dx "
         "NS_SWIFT_NAME(sendHorizontalScrollCompatibility(_:dx:));\n\n"
         "/// Sends a mouse button without moving the mouse"),
    ])
    _replace_once(impl, [
        ("    CGFloat                 _scroll_delta_y;",
         "    CGFloat                 _scroll_delta_y;\n    CGFloat                 _scroll_delta_x;"),
        ("- (void)sendMouseButton:(CSInputButton)button mask:(CSInputButton)mask pressed:(BOOL)pressed {",
         """- (void)sendHorizontalScrollCompatibility:(CSInputButton)buttonMask dx:(CGFloat)dx {
    if (!isfinite(dx) || !self.channel || self.disableInputs) return;
    gint button_state = cs_button_mask_to_spice(buttonMask);
    [CSMain.sharedInstance asyncWith:^{
        SpiceInputsChannel *inputs = self.channel;
        if (!inputs || self.disableInputs) return;
        // Physical modifiers are tracked on this same context. Avoid Ctrl/Alt/Super combinations.
        const unsigned int modifiers[] = {0x1d, 0x11d, 0x38, 0x138, 0x15b, 0x15c};
        for (unsigned int i = 0; i < G_N_ELEMENTS(modifiers); i++) {
            unsigned int key = modifiers[i];
            if (self->_key_state[key / 32] & (1u << (key % 32))) {
                self->_scroll_delta_x = 0;
                return;
            }
        }
        self->_scroll_delta_x += CLAMP(dx, -64.0, 64.0);
        int ticks = (int)self->_scroll_delta_x;
        if (!ticks) return;
        self->_scroll_delta_x -= ticks;
        BOOL shiftHeld = (self->_key_state[0x2a / 32] & (1u << (0x2a % 32))) ||
                         (self->_key_state[0x36 / 32] & (1u << (0x36 % 32)));
        if (!shiftHeld) spice_inputs_channel_key_press(inputs, 0x2a);
        int button = ticks < 0 ? SPICE_MOUSE_BUTTON_UP : SPICE_MOUSE_BUTTON_DOWN;
        for (int i = 0; i < ABS(ticks); i++) {
            spice_inputs_channel_button_press(inputs, button, button_state);
            spice_inputs_channel_button_release(inputs, button, button_state);
        }
        if (!shiftHeld) spice_inputs_channel_key_release(inputs, 0x2a);
    }];
}

- (void)sendMouseButton:(CSInputButton)button mask:(CSInputButton)mask pressed:(BOOL)pressed {"""),
        ("""- (void)releaseKeys {
    uint32_t i, b;
    
    SPICE_DEBUG("%s", __FUNCTION__);
    for (i = 0; i < SPICE_N_ELEMENTS(self->_key_state); i++) {
        if (!self->_key_state[i]) {
            continue;
        }
        for (b = 0; b < 32; b++) {
            unsigned int scancode = i * 32 + b;
            if (scancode != 0) {
                [self sendKey:kCSInputKeyRelease code:scancode];
            }
        }
    }
}""",
         """- (void)releaseKeys {
    // Read and clear key state on the same GLib context as queued key presses.
    [CSMain.sharedInstance asyncWith:^{
        SpiceInputsChannel *inputs = self.channel;
        for (unsigned int i = 0; i < SPICE_N_ELEMENTS(self->_key_state); i++) {
            for (unsigned int b = 0; b < 32; b++) {
                unsigned int key = i * 32 + b;
                if (inputs && key && (self->_key_state[i] & (1u << b))) {
                    spice_inputs_channel_key_release(inputs, key);
                }
            }
            self->_key_state[i] = 0;
        }
        self->_scroll_delta_x = 0;
        self->_scroll_delta_y = 0;
    }];
}"""),
        ("#import <glib.h>", "#import <glib.h>\n#import <math.h>"),
    ])


def overlay_input_release_and_secure_attention(checkout: Path) -> None:
    """Keep Pause and synthetic secure attention ordered with physical key events."""
    source = checkout / "Sources" / "CocoaSpice"
    header = source / "include" / "CSInput.h"
    impl = source / "CSInput.m"
    _replace_once(header, [
        ("- (void)releaseKeys;", "- (void)releaseKeys;\n\n"
         "/// Send Ctrl+Alt+Delete without releasing physically held modifiers.\n"
         "- (void)sendSecureAttention;\n"),
    ])
    _replace_once(impl, [
        ("    uint32_t                _key_state[512 / 32];",
         "    uint32_t                _key_state[512 / 32];\n    BOOL                    _pause_down;"),
        ("- (void)sendPause:(CSInputKey)type {\n    if (!self.channel) {\n        return;\n    }\n    [CSMain.sharedInstance asyncWith:^{\n        SpiceInputsChannel *inputs = self.channel;\n        /* Send proper scancodes. This will send same scancodes\n         * as hardware.\n         * The 0x21d is a sort of Third-Ctrl while\n         * 0x45 is the NumLock.\n         */\n        if (type == kCSInputKeyPress) {\n            spice_inputs_channel_key_press(inputs, 0x21d);\n            spice_inputs_channel_key_press(inputs, 0x45);\n        } else {\n            spice_inputs_channel_key_release(inputs, 0x21d);\n            spice_inputs_channel_key_release(inputs, 0x45);\n        }\n    }];\n}",
         """- (void)sendPause:(CSInputKey)type {
    if (!self.channel || self.disableInputs) return;
    [CSMain.sharedInstance asyncWith:^{
        SpiceInputsChannel *inputs = self.channel;
        if (!inputs || self.disableInputs) return;
        BOOL pressed = type == kCSInputKeyPress;
        if (self->_pause_down == pressed) return;
        self->_pause_down = pressed;
        if (pressed) {
            spice_inputs_channel_key_press(inputs, 0x21d);
            spice_inputs_channel_key_press(inputs, 0x45);
        } else {
            spice_inputs_channel_key_release(inputs, 0x21d);
            spice_inputs_channel_key_release(inputs, 0x45);
        }
    }];
}

- (void)sendSecureAttention {
    if (!self.channel || self.disableInputs) return;
    [CSMain.sharedInstance asyncWith:^{
        SpiceInputsChannel *inputs = self.channel;
        if (!inputs || self.disableInputs) return;
        BOOL ctrlHeld = (self->_key_state[0x1d / 32] & (1u << (0x1d % 32))) ||
                        (self->_key_state[0x11d / 32] & (1u << (0x11d % 32)));
        BOOL altHeld = (self->_key_state[0x38 / 32] & (1u << (0x38 % 32))) ||
                       (self->_key_state[0x138 / 32] & (1u << (0x138 % 32)));
        BOOL deleteHeld = self->_key_state[0x153 / 32] & (1u << (0x153 % 32));
        if (!ctrlHeld) spice_inputs_channel_key_press(inputs, 0x1d);
        if (!altHeld) spice_inputs_channel_key_press(inputs, 0x38);
        spice_inputs_channel_key_press(inputs, 0x153);
        if (!deleteHeld) spice_inputs_channel_key_release(inputs, 0x153);
        if (!altHeld) spice_inputs_channel_key_release(inputs, 0x38);
        if (!ctrlHeld) spice_inputs_channel_key_release(inputs, 0x1d);
    }];
}"""),
        ("        self->_scroll_delta_x = 0;\n        self->_scroll_delta_y = 0;",
         """        if (inputs && self->_pause_down) {
            spice_inputs_channel_key_release(inputs, 0x21d);
            spice_inputs_channel_key_release(inputs, 0x45);
        }
        self->_pause_down = NO;
        self->_scroll_delta_x = 0;
        self->_scroll_delta_y = 0;"""),
    ])


def overlay_canvas_gpu_lifetime(checkout: Path) -> None:
    """Own CPU staging memory; never wait for an AppKit draw on the GLib worker."""
    display = checkout / "Sources" / "CocoaSpice" / "CSDisplay.m"
    metal = checkout / "Sources" / "CocoaSpiceRenderer" / "CSMetalRenderer.m"
    _replace_once(display, [
        ('#import "CSDisplay+Renderer_Protected.h"', '#import "CSDisplay+Renderer_Protected.h"\n#import <math.h>'),
        ("""    if (self.canvasIsBusy) {
        dispatch_semaphore_t invalidateComplete = dispatch_semaphore_create(0);
        [self invalidateWithCompletion:^{
            dispatch_semaphore_signal(invalidateComplete);
        }];
        dispatch_semaphore_wait(invalidateComplete, DISPATCH_TIME_FOREVER);
    }
    [self disableScanout];""",
         """    // Staging buffers are Metal-owned, not aliases of SPICE surface memory.
    // An in-flight GPU command retains its old buffer; no UI-thread wait is needed.
    self.canvasIsBusy = NO;
    self.canvasTexture = nil;
    [self disableScanout];"""),
        ("""    MTLTextureDescriptor *textureDescriptor = [[MTLTextureDescriptor alloc] init];
    // don't worry that that components are reversed, we fix it in shaders""",
         """    // Bound allocation before converting dimensions or multiplying stride.
    const NSUInteger maxCanvasBytes = 256u * 1024u * 1024u;
    if (!self.canvasData || self.canvasStride <= 0 ||
        !isfinite(self.canvasArea.size.height) || self.canvasArea.size.height < 1 ||
        self.canvasArea.size.height > 16384 ||
        !isfinite(visibleArea.size.width) || !isfinite(visibleArea.size.height) ||
        visibleArea.size.width < 1 || visibleArea.size.width > 16384 ||
        visibleArea.size.height < 1 || visibleArea.size.height > 16384 ||
        (NSUInteger)self.canvasStride > maxCanvasBytes / (NSUInteger)self.canvasArea.size.height ||
        (NSUInteger)visibleArea.size.width > maxCanvasBytes / 4 / (NSUInteger)visibleArea.size.height) {
        return;
    }
    NSUInteger canvasSize = (NSUInteger)self.canvasStride * (NSUInteger)self.canvasArea.size.height;
    MTLTextureDescriptor *textureDescriptor = [[MTLTextureDescriptor alloc] init];
    // don't worry that that components are reversed, we fix it in shaders"""),
        ("""    self.canvasTexture = [self.device newTextureWithDescriptor:textureDescriptor];
    uintptr_t canvasDataAligned = trunc_page_kernel((uintptr_t)self.canvasData);
    NSUInteger canvasSize = self.canvasStride * self.canvasArea.size.height;
    if (!canvasDataAligned || !canvasSize) {
        return; // it will be freed
    }
#if TARGET_OS_SIMULATOR
    self.canvasBuffer = [self.device newBufferWithBytes:(void *)self.canvasData
                                                 length:canvasSize
                                                options:0];
#else /* !TARGET_OS_SIMULATOR */
    // round size up to multiple of page size
    self.canvasBufferOffset = ((uintptr_t)self.canvasData - canvasDataAligned);
    canvasSize += self.canvasBufferOffset;
    canvasSize = round_page_kernel(canvasSize);
    self.canvasBuffer = [self.device newBufferWithBytesNoCopy:(void *)canvasDataAligned
                                                       length:canvasSize
#if TARGET_OS_OSX
                                                      options:MTLResourceStorageModeManaged
#else
                                                      options:MTLResourceCPUCacheModeWriteCombined
#endif
                                                  deallocator:nil];
#endif /* TARGET_OS_SIMULATOR */""",
         """    id<MTLTexture> texture = [self.device newTextureWithDescriptor:textureDescriptor];
    id<MTLBuffer> buffer = [self.device newBufferWithLength:canvasSize
                                                   options:MTLResourceStorageModeShared];
    if (!texture || !buffer) {
        self.ready = NO;
        self.canvasBuffer = nil;
        self.canvasTexture = nil;
        self.canvasIsBusy = NO;
        self.canvasDirtyRect = CGRectZero;
        return;
    }
    // A new staging generation must not inherit busy/dirty state from the old surface.
    self.canvasIsBusy = NO;
    self.canvasDirtyRect = CGRectZero;
    self.canvasTexture = texture;
    self.canvasBufferOffset = 0;
    self.canvasBuffer = buffer;"""),
        ("""#if TARGET_OS_OSX || TARGET_OS_SIMULATOR
    for (NSUInteger i = 0; i < (NSUInteger)height; i++) {
        NSUInteger location = self.canvasBufferOffset + offset + i * stride;
#if TARGET_OS_SIMULATOR
        memcpy(self.canvasBuffer.contents + location,
               self.canvasData + offset + i * stride,
               rowBytes);
#else /* !TARGET_OS_SIMULATOR */
        [self.canvasBuffer didModifyRange:NSMakeRange(location, rowBytes)];
#endif /* TARGET_OS_SIMULATOR */
    }
#endif
    [self copyBuffer:self.canvasBuffer""",
         """    id<MTLBuffer> submittedBuffer = self.canvasBuffer;
    for (NSUInteger i = 0; i < (NSUInteger)height; i++) {
        NSUInteger location = offset + i * stride;
        memcpy((uint8_t *)submittedBuffer.contents + location,
               (const uint8_t *)self.canvasData + location, rowBytes);
    }
    [self copyBuffer:submittedBuffer"""),
        ("""        [CSMain.sharedInstance asyncWith:^{
            CGRect dirtyRect = self.canvasDirtyRect;
            self.canvasDirtyRect = CGRectZero;
            self.canvasIsBusy = NO;""",
         """        [CSMain.sharedInstance asyncWith:^{
            // A late completion must not clear the busy bit of a new surface.
            if (self.canvasBuffer != submittedBuffer) return;
            CGRect dirtyRect = self.canvasDirtyRect;
            self.canvasDirtyRect = CGRectZero;
            self.canvasIsBusy = NO;"""),
    ])
    _replace_once(metal, [
        ("""    id<MTLBlitCommandEncoder> blitEncoder = [commandBuffer blitCommandEncoder];
    blitEncoder.label = @"Renderer Canvas Updates";""",
         """    id<MTLBlitCommandEncoder> blitEncoder = [commandBuffer blitCommandEncoder];
    if (!blitEncoder) {
        if (completion) completion();
        return;
    }
    blitEncoder.label = @"Renderer Canvas Updates";"""),
        ("""    [blitEncoder endEncoding];

    [commandBuffer commit];

    dispatch_async(dispatch_get_main_queue(), ^{
        if (completion) {
            [self _addDrawCompletion:completion];
        }
        self.renderSourceData = sourceData;
        self.renderNeedsUpdate = YES;
    });""",
         """    [blitEncoder endEncoding];

    // CPU staging memory may be reused after the GPU finishes reading it.
    // Main-queue delivery bounds queued publications to one per active canvas.
    // No drawable or next draw is required, and the GLib worker never waits on it.
    if (completion) {
        [commandBuffer addCompletedHandler:^(id<MTLCommandBuffer> finished) {
            dispatch_async(dispatch_get_main_queue(), completion);
        }];
    }
    [commandBuffer commit];

    dispatch_async(dispatch_get_main_queue(), ^{
        self.renderSourceData = sourceData;
        self.renderNeedsUpdate = YES;
    });"""),
        ("""    void (^frameHandler)(void) = self.frameRenderedHandler;
    [commandBuffer addCompletedHandler:""",
         """    void (^frameHandler)(void) = self.frameRenderedHandler;
    // Transfer only callbacks submitted with this draw. An older GPU completion
    // must not drain callbacks added by a newer frame.
    NSArray<completionCallback_t> *submittedCompletions = [self.renderCompletions copy];
    [self.renderCompletions removeAllObjects];
    [commandBuffer addCompletedHandler:"""),
        ("""            [self _completeDraw];
            if (rendered && frameHandler)""",
         """            for (completionCallback_t completion in submittedCompletions) {
                completion();
            }
            if (rendered && frameHandler)"""),
    ])


def overlay_scanout_ownership(checkout: Path) -> None:
    """Never publish a server-owned IOSurface; fence stale GPU copies."""
    display = checkout / "Sources" / "CocoaSpice" / "CSDisplay.m"
    _replace_once(display, [
        ("@property (nonatomic) BOOL shadowNeedsFullCopy;",
         "@property (nonatomic) BOOL shadowNeedsFullCopy;\n"
         "@property (nonatomic, nullable) id<MTLCommandQueue> shadowQueue;\n"
         "- (void)resetScanout;"),
        ("""    self.shadowTexture = nil;
    self.presentTexture = nil;
}""",
         """    [self resetScanout];
}"""),
        ("""    /* should only be called when the display has a scanout */
    g_return_if_fail(scanout != NULL);
    
    self.isGLEnabled = YES;""",
         """    if (!scanout) {
        [self resetScanout];
        return;
    }
    self.isGLEnabled = YES;"""),
        ("""        // the shadow buffer belongs to the old device
        self.shadowTexture = nil;
        self.presentTexture = nil;""",
         """        // The shadow allocation belongs to the old device/queue.
        self.shadowTexture = nil;
        self.presentTexture = nil;
        self.shadowQueue = nil;"""),
        ("""                [self rebuildScanoutTextureWithSurface:self.delayedScanoutSurface width:self.delayedScanoutInfo.width height:self.delayedScanoutInfo.height];
                self.delayedScanoutSurface = nil;""",
         """                // Transfer the owned +1 reference before the consuming call.
                IOSurfaceRef surface = self.delayedScanoutSurface;
                self.delayedScanoutSurface = nil;
                [self rebuildScanoutTextureWithSurface:surface width:self.delayedScanoutInfo.width height:self.delayedScanoutInfo.height];"""),
        ("""        // present the shadow copy once we have one, see
        // `copyScanoutRect:withCompletion:`
        id<MTLTexture> presentTexture = self.presentTexture;
        return presentTexture ?: self.glTexture;""",
         """        // A gl_draw_done acknowledgement permits the server to overwrite
        // its IOSurface. Only a completed private copy is safe to present.
        return self.presentTexture;"""),
        ("""        g_object_unref(channel);
    }];
}

- (void)updateVisibleAreaWithRect:""",
         """        g_object_unref(channel);
    }];
    if (_delayedScanoutSurface) {
        CFRelease(_delayedScanoutSurface);
        _delayedScanoutSurface = nil;
    }
}

- (void)updateVisibleAreaWithRect:"""),
        ("""- (void)rebuildScanoutTextureWithScanout:(SpiceGlScanout)scanout {
    IOSurfaceID iosurfaceid = 0;""",
         """// Called on the GLib context. Drop an unconsumed lookup reference and
// invalidate previous copy generations before accepting a new scanout.
- (void)resetScanout {
    if (self.delayedScanoutSurface) {
        CFRelease(self.delayedScanoutSurface);
        self.delayedScanoutSurface = nil;
    }
    self.presentTexture = nil;
    self.shadowTexture = nil;
    self.shadowQueue = nil;
    self.glTexture = nil;
    self.shadowNeedsFullCopy = YES;
    [self disableScanout];
}

- (void)rebuildScanoutTextureWithScanout:(SpiceGlScanout)scanout {
    [self resetScanout];
    IOSurfaceID iosurfaceid = 0;"""),
        ("""- (void)rebuildScanoutTextureWithSurface:(IOSurfaceRef)surface width:(NSUInteger)width height:(NSUInteger)height {
    MTLTextureDescriptor *textureDescriptor""",
         """- (void)rebuildScanoutTextureWithSurface:(IOSurfaceRef)surface width:(NSUInteger)width height:(NSUInteger)height {
    // Consume the +1 reference on all paths. Bound dimensions and allocation
    // before invoking Metal, and do not trust metadata over the IOSurface.
    const NSUInteger maxScanoutBytes = 256u * 1024u * 1024u;
    if (!surface) return;
    if (!width || !height || width > 16384 || height > 16384 ||
        width > IOSurfaceGetWidth(surface) || height > IOSurfaceGetHeight(surface) ||
        width > maxScanoutBytes / 4 / height) {
        CFRelease(surface);
        [self resetScanout];
        return;
    }
    self.shadowTexture = nil;
    self.presentTexture = nil;
    self.shadowQueue = nil;
    MTLTextureDescriptor *textureDescriptor"""),
        ("""    CFRelease(surface);
    [self rebuildShadowTextureWithWidth:width height:height];""",
         """    CFRelease(surface);
    if (!self.glTexture) {
        [self resetScanout];
        return;
    }
    [self rebuildShadowTextureWithWidth:width height:height];"""),
        ("""    // if this fails we present the scanout directly, which is correct but
    // couples the server to our display refresh
    self.shadowTexture = [self.device newTextureWithDescriptor:textureDescriptor];""",
         """    // If allocation fails, skip presentation instead of sampling memory
    // the server is allowed to overwrite.
    self.shadowTexture = [self.device newTextureWithDescriptor:textureDescriptor];"""),
        ("""    id<MTLTexture> source = self.glTexture;
    id<MTLTexture> destination = self.shadowTexture;
    id<MTLCommandQueue> queue = self.renderers.firstObject.commandQueue;""",
         """    id<MTLTexture> source = self.glTexture;
    id<MTLCommandQueue> queue = self.renderers.firstObject.commandQueue;
    if (self.shadowQueue != queue) {
        // A replacement renderer may use a different command queue. Do not
        // overwrite a texture which the old queue may still be reading.
        self.shadowTexture = nil;
        self.presentTexture = nil;
        self.shadowQueue = queue;
        self.shadowNeedsFullCopy = YES;
    }
    if (source && queue && !self.shadowTexture) {
        [self rebuildShadowTextureWithWidth:source.width height:source.height];
        self.shadowNeedsFullCopy = YES;
    }
    id<MTLTexture> destination = self.shadowTexture;"""),
        ("""        // Either nothing can present this frame, or we have nowhere to copy it
        // to. We must not acknowledge here and then present `glTexture`: that
        // hands the renderer the surface the server is now free to overwrite.
        // Going through the renderer instead holds the acknowledgement until
        // the frame is on screen, which is what we did before the copy existed,
        // and costs nothing when there is nothing to draw.
        [self invalidateWithCompletion:^{
            [CSMain.sharedInstance asyncWith:completion];
        }];
        return;""",
         """        // No GPU reads the raw IOSurface in this branch. Acknowledge without
        // waiting on AppKit, and force a full copy when rendering recovers.
        self.shadowNeedsFullCopy = YES;
        completion();
        return;"""),
        ("""    if (!CGRectIsEmpty(damaged)) {
        [blitEncoder copyFromTexture:source""",
         """    if (!CGRectIsNull(damaged) && !CGRectIsEmpty(damaged)) {
        [blitEncoder copyFromTexture:source"""),
        ("""    // later copies build on this one, and the queue keeps them in order
    self.shadowNeedsFullCopy = NO;

    [commandBuffer addCompletedHandler:^(id<MTLCommandBuffer> commandBuffer) {
        BOOL succeeded = commandBuffer.error == nil;""",
         """    [commandBuffer addCompletedHandler:^(id<MTLCommandBuffer> commandBuffer) {
        BOOL succeeded = commandBuffer.status == MTLCommandBufferStatusCompleted;"""),
        ("""            if (succeeded && destination == self.shadowTexture) {
                // publish before the completion runs, so the invalidate it
                // triggers picks up this frame
                self.presentTexture = destination;
            }""",
         """            if (source == self.glTexture && destination == self.shadowTexture &&
                queue == self.shadowQueue) {
                if (succeeded) {
                    self.shadowNeedsFullCopy = NO;
                    self.presentTexture = destination;
                } else {
                    // A failed partial copy may corrupt the existing shadow.
                    self.shadowNeedsFullCopy = YES;
                    self.presentTexture = nil;
                    [self disableScanout];
                }
            }"""),
    ])


def overlay_metal_pixel_probe(checkout: Path) -> None:
    """Opt-in GPU drawable readback for the synthetic loopback display test."""
    root = checkout / "Sources" / "CocoaSpiceRenderer"
    # Metal normalized alpha is 0...1, not an 8-bit integer.
    _replace_once(root / "CSShaders.metal", [
        ("colorSample.a = 0xff;", "colorSample.a = 1.0h;"),
    ])
    _replace_once(root / "include" / "CSMetalRenderer.h", [
        ("/// Modify upscaler and downscaler settings",
         "/// Test-only pixel and GPU seconds (zero if unavailable), delivered on main after completion.\n"
         "@property (nonatomic, copy, nullable) void (^smokePixelHandler)(uint32_t pixel, double gpuSeconds);\n"
         "/// Test-only same-draw center plus four quarter-position pixels.\n"
         "@property (nonatomic, copy, nullable) void (^smokeRegionHandler)(uint32_t center, uint32_t a, uint32_t b, uint32_t c, uint32_t d);\n\n"
         "/// Modify upscaler and downscaler settings"),
    ])
    _replace_once(root / "CSMetalRenderer.m", [
        ("""    [self _renderCommand:commandBuffer
              drawSource:sourceData""",
         """    void (^sampleHandler)(uint32_t, double) = self.smokePixelHandler;
    void (^regionHandler)(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) = self.smokeRegionHandler;
    id<MTLTexture> drawableTexture = currentDrawable.texture;
    id<MTLBuffer> sampleBuffer = nil;
    if (sampleHandler || regionHandler) [self _setViewportCGSize:CGSizeMake(drawableTexture.width, drawableTexture.height)];
    if ((sampleHandler || regionHandler) && !view.framebufferOnly &&
        drawableTexture.pixelFormat == MTLPixelFormatBGRA8Unorm &&
        drawableTexture.width && drawableTexture.height) {
        sampleBuffer = [drawableTexture.device newBufferWithLength:(regionHandler ? 1280 : 256) options:MTLResourceStorageModeShared];
        if (sampleBuffer) renderPassDescriptor.colorAttachments[0].storeAction = MTLStoreActionStore;
    }

    [self _renderCommand:commandBuffer
              drawSource:sourceData"""),
        ("""    [commandBuffer presentDrawable:currentDrawable];

    // Capture the handler at submission""",
         """    if (sampleBuffer) {
        id<MTLBlitCommandEncoder> probe = [commandBuffer blitCommandEncoder];
        if (probe) {
            [probe copyFromTexture:drawableTexture sourceSlice:0 sourceLevel:0
                      sourceOrigin:MTLOriginMake(drawableTexture.width / 2, drawableTexture.height / 2, 0)
                        sourceSize:MTLSizeMake(1, 1, 1)
                          toBuffer:sampleBuffer destinationOffset:0
             destinationBytesPerRow:256 destinationBytesPerImage:256];
            if (regionHandler) {
                NSUInteger xs[] = { drawableTexture.width / 4, drawableTexture.width * 3 / 4,
                                    drawableTexture.width / 4, drawableTexture.width * 3 / 4 };
                NSUInteger ys[] = { drawableTexture.height / 4, drawableTexture.height / 4,
                                    drawableTexture.height * 3 / 4, drawableTexture.height * 3 / 4 };
                for (NSUInteger i = 0; i < 4; ++i) {
                    [probe copyFromTexture:drawableTexture sourceSlice:0 sourceLevel:0
                              sourceOrigin:MTLOriginMake(xs[i], ys[i], 0)
                                sourceSize:MTLSizeMake(1, 1, 1)
                                  toBuffer:sampleBuffer destinationOffset:(i + 1) * 256
                     destinationBytesPerRow:256 destinationBytesPerImage:256];
                }
            }
            [probe endEncoding];
        } else {
            sampleBuffer = nil;
        }
    }
    [commandBuffer presentDrawable:currentDrawable];

    // Capture the handler at submission"""),
        ("""            if (rendered && frameHandler) {
                frameHandler();
            }""",
         """            if (rendered && frameHandler) {
                frameHandler();
            }
            if ((sampleHandler || regionHandler) && (!rendered || !sampleBuffer)) {
                NSLog(@"MRV_PIXEL_READBACK_UNAVAILABLE gpuStatus=%lu buffer=%d", (unsigned long)commandBuffer.status, sampleBuffer != nil);
            }
            if (rendered && sampleHandler && sampleBuffer) {
                uint32_t pixel = 0;
                memcpy(&pixel, sampleBuffer.contents, sizeof(pixel));
                double gpuStart = commandBuffer.GPUStartTime;
                double gpuEnd = commandBuffer.GPUEndTime;
                double gpuSeconds = (gpuStart > 0 && gpuEnd > gpuStart) ? gpuEnd - gpuStart : 0;
                sampleHandler(pixel, gpuSeconds);
            }
            if (rendered && regionHandler && sampleBuffer) {
                uint32_t values[5];
                for (NSUInteger i = 0; i < 5; ++i) {
                    memcpy(&values[i], (const uint8_t *)sampleBuffer.contents + i * 256, sizeof(uint32_t));
                }
                regionHandler(values[0], values[1], values[2], values[3], values[4]);
            }"""),
    ])


def overlay_channel_lifetime_guards(checkout: Path) -> None:
    """Validate main-channel pointers on the worker, not before scheduling."""
    source = checkout / "Sources" / "CocoaSpice"
    _replace_once(source / "CSInput.m", [
        ("""- (void)requestMouseMode:(BOOL)server {
    if (!self.spiceMain) {
        return;
    }
    [CSMain.sharedInstance asyncWith:^{
        SpiceMainChannel *main = self.spiceMain;""",
         """- (void)requestMouseMode:(BOOL)server {
    [CSMain.sharedInstance asyncWith:^{
        SpiceMainChannel *main = self.spiceMain;
        if (!main || !self.channel) return;"""),
    ])
    _replace_once(source / "CSDisplay.m", [
        ("""    if (!self.spiceMain) {
        SPICE_DEBUG("[CocoaSpice] ignoring change resolution because main channel not found");
        return;
    }
    [CSMain.sharedInstance asyncWith:^{
        SpiceMainChannel *main = self.spiceMain;
        spice_main_channel_update_display_enabled""",
         """    [CSMain.sharedInstance asyncWith:^{
        SpiceMainChannel *main = self.spiceMain;
        if (!main) return;
        spice_main_channel_update_display_enabled"""),
        ("""    if (_isEnabled != isEnabled) {
        if (!self.spiceMain) {
            SPICE_DEBUG("[CocoaSpice] ignoring display enable change because main channel not found");
            return;
        }
        [CSMain.sharedInstance asyncWith:^{
            spice_main_channel_update_display_enabled(self.spiceMain, (int)self.monitorID, isEnabled, TRUE);
            self->_isEnabled = isEnabled;
        }];
    }""",
         """    [CSMain.sharedInstance asyncWith:^{
        SpiceMainChannel *main = self.spiceMain;
        if (!main || self->_isEnabled == isEnabled) return;
        spice_main_channel_update_display_enabled(main, (int)self.monitorID, isEnabled, TRUE);
        self->_isEnabled = isEnabled;
    }];"""),
    ])


def overlay_connection_lifecycle(checkout: Path) -> None:
    """Do not report disconnected while the live SpiceSession still has channels."""
    impl = checkout / "Sources" / "CocoaSpice" / "CSConnection.m"
    _replace_once(impl, [
        ('#import <spice/vd_agent.h>', '#import <spice/vd_agent.h>\n#import <stdlib.h>\n#import <stdio.h>'),
        ("@property (nonatomic, readwrite) BOOL isTLSOnly;",
         "@property (nonatomic, readwrite) BOOL isTLSOnly;\n@property (nonatomic) BOOL disconnectNotified;"),
        ("""    NSInteger code = kCSConnectionErrorNone;
    
    switch (event) {""",
         """    NSInteger code = kCSConnectionErrorNone;
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_GLIB_TRACE"), "1") == 0) {
        fprintf(stderr, "MRV_CONN_EVENT session=%p channel=%p event=%d\\n",
                (void *)self.spiceSession, (void *)channel, (int)event);
        fflush(stderr);
    }
    switch (event) {"""),
        ("""    CSConnection *self = (__bridge CSConnection *)data;
    int chid;
    
    g_object_get(channel, "channel-id", &chid, NULL);
    SPICE_DEBUG("new channel (#%d)", chid);""",
         """    CSConnection *self = (__bridge CSConnection *)data;
    int chid = -1, type = -1;
    if (s != self.spiceSession || !SPICE_IS_CHANNEL(channel)) return;
    g_object_get(channel, "channel-id", &chid, "channel-type", &type, NULL);
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_GLIB_TRACE"), "1") == 0) {
        fprintf(stderr, "MRV_CONN_NEW session=%p channel=%p type=%d id=%d\\n",
                (void *)s, (void *)channel, type, chid);
        fflush(stderr);
    }
    SPICE_DEBUG("new channel (#%d)", chid);"""),
        ("""    g_object_get(channel, "channel-id", &chid, NULL);
    if (SPICE_IS_MAIN_CHANNEL(channel)) {""",
         """    if (s != self.spiceSession || !SPICE_IS_CHANNEL(channel)) return;
    int type = -1;
    g_object_get(channel, "channel-id", &chid, "channel-type", &type, NULL);
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_GLIB_TRACE"), "1") == 0) {
        fprintf(stderr, "MRV_CONN_DESTROY session=%p channel=%p type=%d id=%d\\n",
                (void *)s, (void *)channel, type, chid);
        fflush(stderr);
    }
    if (SPICE_IS_MAIN_CHANNEL(channel)) {"""),
        ("""    // ideally we do this in cs_connection_destroy() but because that happens so late, it opens us up
    // to retain cycles if the caller waits for `spiceDisconnect:` to cleanup.
    if (self.channels.count == 0) {
        [self.delegate spiceDisconnected:self];
    }""", """    // The wrapper array excludes the main channel. Empty wrappers alone
    // do not mean the session disconnected (e.g. a display disappears).
    // Do not wait for every external wrapper reference to be released either.
    GList *remaining = spice_session_get_channels(s);
    BOOL empty = remaining == NULL;
    g_list_free(remaining);
    if (!self.spiceMain && empty && !self.disconnectNotified) {
        self.disconnectNotified = YES;
        [self.delegate spiceDisconnected:self];
    }"""),
        ("""    SPICE_DEBUG("spice connection destroyed");
    // this happens pretty late--after every SpiceChannel has been deallocated""",
         """    SPICE_DEBUG("spice connection destroyed");
    if (!self.disconnectNotified) {
        self.disconnectNotified = YES;
        [self.delegate spiceDisconnected:self];
    }"""),
        ("""        initiated = spice_session_connect(self.spiceSession);""",
         """        self.disconnectNotified = NO;
        if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_GLIB_TRACE"), "1") == 0) {
            fprintf(stderr, "MRV_CONN_CONNECT session=%p\\n", (void *)self.spiceSession);
            fflush(stderr);
        }
        initiated = spice_session_connect(self.spiceSession);"""),
        ("""- (void)disconnect {
    [CSMain.sharedInstance syncWith:^{
        spice_session_disconnect(self.spiceSession);""",
         """- (void)disconnect {
    [CSMain.sharedInstance syncWith:^{
        if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_GLIB_TRACE"), "1") == 0) {
            fprintf(stderr, "MRV_CONN_DISCONNECT session=%p\\n", (void *)self.spiceSession);
            fflush(stderr);
        }
        spice_session_disconnect(self.spiceSession);"""),
    ])


def overlay_drawable_demand(checkout: Path) -> None:
    """Avoid acquiring a drawable for a clean or invisible frame."""
    root = checkout / "Sources" / "CocoaSpiceRenderer"
    _replace_once(root / "include" / "CSMetalRenderer.h", [
        ("/// Modify upscaler and downscaler settings",
         "/// Mark the retained frame dirty on main (e.g. when a tab becomes active).\n"
         "- (void)requestPresentationRefresh;\n\n"
         "/// Modify upscaler and downscaler settings"),
    ])
    _replace_once(root / "CSMetalRenderer.m", [
        ("""    // Obtain a renderPassDescriptor generated from the view's drawable textures
    MTLRenderPassDescriptor *renderPassDescriptor = view.currentRenderPassDescriptor;
    id<CAMetalDrawable> currentDrawable = view.currentDrawable;

    if (renderPassDescriptor == nil || currentDrawable == nil) {
        // 沒有 drawable 也要完成 copyBuffer callback，否則共用 spice thread 會卡住所有連線。
        [self _completeDraw];
        return;
    }

    const _CSRendererSourceData *sourceData = self.renderSourceData;

    if (!self.renderNeedsUpdate || !sourceData.isVisible) {
        [self _completeDraw];
        return;
    }

    // Consume the flag: every content change re-sets it via
    // invalidateRenderSource:, so without this the view keeps re-rendering
    // an unchanged frame on every vsync forever.
    self.renderNeedsUpdate = NO;

    // synchronize with rendererQueue in order to access currentCommandBuffer
    id<MTLCommandBuffer> commandBuffer = [_commandQueue commandBuffer];
    commandBuffer.label = @"Draw Frame";""",
         """    const _CSRendererSourceData *sourceData = self.renderSourceData;

    // Do not ask MetalKit for a drawable on idle ticks. In particular,
    // covered background tabs should not consume a drawable just to return.
    // Pending invalidate completions must still be drained.
    if (!self.renderNeedsUpdate || !sourceData.isVisible) {
        [self _completeDraw];
        return;
    }

    MTLRenderPassDescriptor *renderPassDescriptor = view.currentRenderPassDescriptor;
    id<CAMetalDrawable> currentDrawable = view.currentDrawable;
    if (renderPassDescriptor == nil || currentDrawable == nil) {
        [self _completeDraw];
        return; // Retain dirty state until a drawable is available.
    }

    id<MTLCommandBuffer> commandBuffer = [_commandQueue commandBuffer];
    if (!commandBuffer) {
        [self _completeDraw];
        return; // Retry the retained frame at a later draw.
    }
    self.renderNeedsUpdate = NO;
    commandBuffer.label = @"Draw Frame";"""),
        ("""    [self _setViewportCGSize:size];
}

- (void)setViewportOrigin:""",
         """    [self _setViewportCGSize:size];
    // A new drawable size must redraw even when the guest is static.
    self.renderNeedsUpdate = YES;
}

- (void)requestPresentationRefresh {
    // RemoteCanvasView calls this on the AppKit main thread.
    self.renderNeedsUpdate = YES;
}

- (void)setViewportOrigin:"""),
        ("""        [self _initializeUpscaler:upscaler downscaler:downscaler];
    });""",
         """        [self _initializeUpscaler:upscaler downscaler:downscaler];
        self.renderNeedsUpdate = YES;
    });"""),
    ])


def overlay_cursor_texture_ownership(checkout: Path) -> None:
    """Never modify cursor textures retained by an older GPU draw."""
    root = checkout / "Sources" / "CocoaSpice"
    path = root / "CSCursor.m"
    _replace_once(path, [
        ('#import <spice-client.h>', '#import <spice-client.h>\n#import <math.h>\n#import <stdio.h>'),
        ("""@property (nonatomic) CGPoint mouseGuest;""",
         """@property (nonatomic) CGPoint mouseGuest;
- (BOOL)updateCursorWithSize:(CGSize)size center:(CGPoint)hotspot pixels:(const void *)pixels;
- (void)destroyCursor;"""),
        ("""        return;
    }
    
    CGPoint hotspot = CGPointMake(cursor_shape->hot_spot_x, cursor_shape->hot_spot_y);
    CGSize newSize = CGSizeMake(cursor_shape->width, cursor_shape->height);
    if (!CGSizeEqualToSize(newSize, self.cursorSize) || !CGPointEqualToPoint(hotspot, self.cursorHotspot)) {
        [self rebuildCursorWithSize:newSize center:hotspot];
    }
    [self drawCursor:cursor_shape->data];
    // this has to be after drawCursor: which runs in the same serial queue
    g_boxed_free(SPICE_TYPE_CURSOR_SHAPE, cursor_shape);
    self.cursorHidden = NO;
    cs_cursor_invalidate(self);""",
         """        [self destroyCursor];
        cs_cursor_invalidate(self);
        return;
    }

    CGPoint hotspot = CGPointMake(cursor_shape->hot_spot_x, cursor_shape->hot_spot_y);
    CGSize newSize = CGSizeMake(cursor_shape->width, cursor_shape->height);
    // The boxed SPICE shape owns its pixels until the synchronous upload returns.
    BOOL updated = [self updateCursorWithSize:newSize center:hotspot pixels:cursor_shape->data];
    g_boxed_free(SPICE_TYPE_CURSOR_SHAPE, cursor_shape);
    if (updated) self.cursorHidden = NO;
    cs_cursor_invalidate(self);"""),
        ("""- (void)setDisplay:(CSDisplay *)display {
    _display = display;
    cs_cursor_set(self.channel, NULL, (__bridge void *)self);
}""",
         """- (void)setDisplay:(CSDisplay *)display {
    // Callers in CSConnection and the display repaint/device paths are
    // worker-owned. Avoid re-uploading an unchanged valid shape on repaint.
    NSAssert(CSMain.sharedInstance.isCurrentContextMain, @"Cursor display must be set on worker");
    if (_display == display && self.hasCursor && self.texture.device == display.device) return;
    _display = display;
    if (!display) {
        [self destroyCursor];
        return;
    }
    cs_cursor_set(self.channel, NULL, (__bridge void *)self);
}"""),
        ("""    return !self.isInhibited && self.hasCursor && !self.cursorHidden;""",
         """    return !self.isInhibited && self.hasCursor && !self.cursorHidden &&
           self.texture != nil && self.vertices != nil;"""),
        ("""- (void)rebuildCursorWithSize:(CGSize)size center:(CGPoint)hotspot {
    // hotspot is the offset in buffer for the center of the pointer
    if (!self.device) {
        SPICE_DEBUG("[CocoaSpice] MTL device not ready for cursor draw");
        return;
    }""",
         """- (BOOL)updateCursorWithSize:(CGSize)size center:(CGPoint)hotspot pixels:(const void *)pixels {
    NSAssert(CSMain.sharedInstance.isCurrentContextMain, @"Cursor shape must be updated on worker");
    id<MTLDevice> device = self.device;
    // Bound the client allocation independently of the remote shape parser.
    // SpiceCursorShape exposes no byte length; its decoded buffer remains
    // the responsibility of spice-gtk.
    if (!device || !pixels || !isfinite(size.width) || !isfinite(size.height) ||
        size.width < 1 || size.height < 1 || size.width > 1024 || size.height > 1024 ||
        floor(size.width) != size.width || floor(size.height) != size.height ||
        !isfinite(hotspot.x) || !isfinite(hotspot.y) ||
        hotspot.x < 0 || hotspot.y < 0 || hotspot.x >= size.width || hotspot.y >= size.height) {
        [self destroyCursor];
        return NO;
    }"""),
        ("""    self.texture = [self.device newTextureWithDescriptor:textureDescriptor];""",
         """    // A shape update must not write into a texture held by an earlier
    // source snapshot, even when its size and hotspot did not change.
    id<MTLTexture> texture = [device newTextureWithDescriptor:textureDescriptor];"""),
        ("""    self.vertices = [self.device newBufferWithBytes:quadVertices
                                             length:sizeof(quadVertices)
                                            options:MTLResourceStorageModeShared];

    // Calculate the number of vertices by dividing the byte length by the size of each vertex""",
         """    id<MTLBuffer> vertices = [device newBufferWithBytes:quadVertices
                                                length:sizeof(quadVertices)
                                               options:MTLResourceStorageModeShared];
    if (!texture || !vertices) {
        [self destroyCursor];
        return NO;
    }
    [texture replaceRegion:MTLRegionMake2D(0, 0, (NSUInteger)size.width, (NSUInteger)size.height)
                mipmapLevel:0 withBytes:pixels bytesPerRow:(NSUInteger)size.width * 4];
    // Publish only a complete pair on the worker. Old snapshots retain their
    // original resources, which are never overwritten by another shape.
    self.texture = texture;
    self.vertices = vertices;

    // Calculate the number of vertices by dividing the byte length by the size of each vertex"""),
        ("""    self.hasCursor = YES;
}""", """    self.hasCursor = YES;
    return YES;
}"""),
        ("""- (void)drawCursor:(const void *)buffer {
    CGSize cursorSize = self.cursorSize;
    if (CGSizeEqualToSize(cursorSize, CGSizeZero)) {
        return;
    }
    const NSInteger pixelSize = 4;
    MTLRegion region = {
        { 0, 0 }, // MTLOrigin
        { cursorSize.width, cursorSize.height, 1} // MTLSize
    };
    [self.texture replaceRegion:region
                    mipmapLevel:0
                      withBytes:buffer
                    bytesPerRow:cursorSize.width*pixelSize];
}""",
         """// Integration-only GPU readback. Never wait for the GPU on the normal
// cursor path, and do not access a real guest cursor.
static BOOL mrv_cursor_pixel(id<MTLTexture> texture, id<MTLCommandQueue> queue, uint32_t expected) {
    if (!texture) return NO;
    id<MTLBuffer> buffer = [queue.device newBufferWithLength:256 options:MTLResourceStorageModeShared];
    id<MTLCommandBuffer> command = [queue commandBuffer];
    id<MTLBlitCommandEncoder> encoder = [command blitCommandEncoder];
    if (!buffer || !encoder) return NO;
    [encoder copyFromTexture:texture sourceSlice:0 sourceLevel:0
                sourceOrigin:MTLOriginMake(0,0,0) sourceSize:MTLSizeMake(1,1,1)
                    toBuffer:buffer destinationOffset:0 destinationBytesPerRow:256
           destinationBytesPerImage:256];
    [encoder endEncoding];
    [command commit];
    [command waitUntilCompleted];
    return command.status == MTLCommandBufferStatusCompleted &&
           *(const uint32_t *)buffer.contents == expected;
}

- (BOOL)mrvVerifyTextureLifetimeWithQueue:(id<MTLCommandQueue>)queue {
    if (!CSMain.sharedInstance.isCurrentContextMain ||
        g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") != 0 ||
        self.device != queue.device) return NO;
    uint32_t firstPixels[] = {0xffff0000, 0xffff0000, 0xffff0000, 0xffff0000};
    uint32_t nextPixels[] = {0xff00ff00, 0xff00ff00, 0xff00ff00, 0xff00ff00};
    CGSize size = CGSizeMake(2, 2);
    if (![self updateCursorWithSize:size center:CGPointZero pixels:firstPixels]) return NO;
    id<MTLTexture> first = self.texture;
    id<MTLBuffer> vertices = self.vertices;
    if (![self updateCursorWithSize:size center:CGPointZero pixels:nextPixels]) return NO;
    id<MTLTexture> next = self.texture;
    if (first == next || vertices == self.vertices ||
        !mrv_cursor_pixel(first, queue, firstPixels[0]) ||
        !mrv_cursor_pixel(next, queue, nextPixels[0])) return NO;
    if ([self updateCursorWithSize:CGSizeMake(1025, 2) center:CGPointZero pixels:firstPixels] ||
        self.hasCursor || self.texture || self.vertices) return NO;
    if ([self updateCursorWithSize:size center:CGPointMake(2,0) pixels:firstPixels] ||
        self.hasCursor || self.texture || self.vertices) return NO;
    if (![self updateCursorWithSize:size center:CGPointZero pixels:firstPixels]) return NO;
    [self destroyCursor];
    return !self.hasCursor && !self.texture && !self.vertices &&
           mrv_cursor_pixel(first, queue, firstPixels[0]) &&
           mrv_cursor_pixel(next, queue, nextPixels[0]);
}"""),
    ])
    _replace_once(root / "CSCursor+Protected.h", [
        ("- (instancetype)initWithChannel:(SpiceCursorChannel *)channel NS_DESIGNATED_INITIALIZER;",
         "- (instancetype)initWithChannel:(SpiceCursorChannel *)channel NS_DESIGNATED_INITIALIZER;\n"
         "- (BOOL)mrvVerifyTextureLifetimeWithQueue:(id<MTLCommandQueue>)queue;"),
    ])
    _replace_once(root / "CSDisplay.m", [
        ("""        display->_device = renderer.device;
        NSDictionary *properties = @{""",
         """        display->_device = renderer.device;
        // An isolated, unconnected cursor channel exercises the same worker
        // shape upload as production; do not attach it to a live guest.
        SpiceChannel *cursorChannel = spice_channel_new(session, SPICE_CHANNEL_CURSOR, 0);
        BOOL cursorOK = NO;
        if (cursorChannel) {
            CSCursor *cursor = [[CSCursor alloc] initWithChannel:SPICE_CURSOR_CHANNEL(cursorChannel)];
            cursor.display = display;
            cursorOK = [cursor mrvVerifyTextureLifetimeWithQueue:renderer.commandQueue];
            cursor.display = nil;
        }
        if (!cursorOK) {
            display = nil;
            g_object_unref(session);
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO); });
            return;
        }
        puts("MRV_CURSOR_TEXTURE_LIFETIME_OK"); fflush(stdout);
        NSDictionary *properties = @{"""),
    ])


def overlay_canvas_upload_recovery(checkout: Path) -> None:
    """Publish completed canvas uploads on the owning worker, not at submit."""
    path = checkout / "Sources" / "CocoaSpice" / "CSDisplay.m"
    _replace_once(path, [
        ("@property (nonatomic) BOOL canvasIsBusy;",
         "@property (nonatomic) BOOL canvasIsBusy;\n"
         "@property (nonatomic) BOOL canvasUploadValid;\n"
         "@property (nonatomic) BOOL canvasRetryAvailable;\n"
         "@property (nonatomic, nullable) id<MTLCommandQueue> canvasUploadQueue;\n"
         "@property (nonatomic) NSUInteger mrvCanvasFaultStage;"),
        ("""    } else {
        return self.canvasTexture;
    }
}""",
         """    } else {
        return self.canvasUploadValid ? self.canvasTexture : nil;
    }
}"""),
        ("""    self.canvasIsBusy = NO;
    self.canvasTexture = nil;
    [self disableScanout];""",
         """    self.canvasIsBusy = NO;
    self.canvasUploadValid = NO;
    self.canvasUploadQueue = nil;
    self.canvasTexture = nil;
    [self disableScanout];"""),
        ("""- (void)rebuildCanvasTexture {
    CGRect visibleArea = self.visibleArea;""",
         """- (void)rebuildCanvasTexture {
    // Invalidate old publication even when allocation or validation fails.
    self.canvasUploadValid = NO;
    self.canvasRetryAvailable = YES;
    self.canvasUploadQueue = nil;
    self.canvasIsBusy = NO;
    self.canvasDirtyRect = CGRectZero;
    self.canvasBuffer = nil;
    self.canvasTexture = nil;
    [self disableScanout];
    CGRect visibleArea = self.visibleArea;"""),
        ("""    if (!self.canvasData || !self.canvasBuffer || self.canvasStride <= 0) {
        return; // not ready to draw yet
    }
    rect = [self clippedDrawRect:rect];""",
         """    if (!self.canvasData || !self.canvasBuffer || !self.canvasTexture || self.canvasStride <= 0) {
        return; // not ready to draw yet
    }
    id<MTLCommandQueue> queue = self.renderers.firstObject.commandQueue;
    if (!queue) {
        self.canvasUploadValid = NO;
        return; // a later renderer attach repaints the full framebuffer
    }
    if (!self.canvasIsBusy && self.canvasUploadQueue && self.canvasUploadQueue != queue) {
        // The old command queue may still sample its texture. Allocate a
        // fresh generation before uploading through the replacement queue.
        [self rebuildCanvasTexture];
        return;
    }
    if (!self.canvasUploadValid) rect = self.visibleArea;
    rect = [self clippedDrawRect:rect];"""),
        ("""    [self copyBuffer:submittedBuffer
              region:region
        sourceOffset:self.canvasBufferOffset + offset
   sourceBytesPerRow:self.canvasStride
          completion:^ {
        [CSMain.sharedInstance asyncWith:^{
            // A late completion must not clear the busy bit of a new surface.
            if (self.canvasBuffer != submittedBuffer) return;
            CGRect dirtyRect = self.canvasDirtyRect;
            self.canvasDirtyRect = CGRectZero;
            self.canvasIsBusy = NO;
            if (!CGRectIsEmpty(dirtyRect)) {
                [self drawRegion:dirtyRect];
            }
        }];
    }];""",
         """    id<MTLTexture> destination = self.canvasTexture;
    self.canvasUploadQueue = queue;
    BOOL full = destX == 0 && destY == 0 &&
                (NSUInteger)width == destination.width && (NSUInteger)height == destination.height;
    BOOL previouslyValid = self.canvasUploadValid;
    // Failure injection is private to the explicit loopback integration test.
    BOOL inject = g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
                  g_strcmp0(g_getenv("MRV_CANVAS_UPLOAD_FAULT"), "1") == 0;
    BOOL rejectEncode = inject && self.mrvCanvasFaultStage == 0;
    BOOL rejectCompletion = inject && self.mrvCanvasFaultStage == 2;
    if (rejectEncode) self.mrvCanvasFaultStage = 1;
    if (rejectCompletion) self.mrvCanvasFaultStage = 3;
    // All state and source publication remain on the worker. Metal retains
    // submitted staging/texture resources until GPU completion.
    void (^finish)(BOOL) = ^(BOOL success) {
        if (self.canvasBuffer != submittedBuffer || self.canvasTexture != destination ||
            self.canvasUploadQueue != queue) return;
        self.canvasIsBusy = NO;
        CGRect dirty = self.canvasDirtyRect;
        self.canvasDirtyRect = CGRectZero;
        if (self.isGLEnabled) {
            self.canvasUploadValid = NO;
            return;
        }
        if (self.renderers.firstObject.commandQueue != queue) {
            self.canvasUploadValid = NO;
            if (self.renderers.count) [self drawRegion:self.visibleArea];
            return;
        }
        if (!success || (!previouslyValid && !full)) {
            self.canvasUploadValid = NO;
            [self disableScanout];
            // One immediate retry per failure episode; persistent failures
            // wait for the next damage/repaint, never spin the GLib worker.
            if (self.canvasRetryAvailable) {
                self.canvasRetryAvailable = NO;
                [self drawRegion:self.visibleArea];
            }
            return;
        }
        self.canvasUploadValid = YES;
        self.canvasRetryAvailable = YES;
        [self invalidate];
        if (inject && self.mrvCanvasFaultStage == 1 && full) self.mrvCanvasFaultStage = 2;
        else if (inject && self.mrvCanvasFaultStage == 3 && full) {
            self.mrvCanvasFaultStage = 4;
            puts("MRV_CANVAS_UPLOAD_RECOVERY_OK"); fflush(stdout);
        }
        if (!CGRectIsEmpty(dirty)) [self drawRegion:dirty];
    };
    id<MTLCommandBuffer> command = rejectEncode ? nil : [queue commandBuffer];
    id<MTLBlitCommandEncoder> encoder = [command blitCommandEncoder];
    if (!encoder) {
        finish(NO);
        return;
    }
    command.label = @"Canvas Upload";
    [encoder copyFromBuffer:submittedBuffer
                sourceOffset:self.canvasBufferOffset + offset
           sourceBytesPerRow:self.canvasStride
         sourceBytesPerImage:0
                  sourceSize:region.size
                   toTexture:destination
            destinationSlice:0
            destinationLevel:0
           destinationOrigin:region.origin];
    [encoder endEncoding];
    [command addCompletedHandler:^(id<MTLCommandBuffer> completed) {
        BOOL success = !rejectCompletion && completed.status == MTLCommandBufferStatusCompleted;
        [CSMain.sharedInstance asyncWith:^{ finish(success); }];
    }];
    [command commit];"""),
    ])


def overlay_metal_publication_mailbox(checkout: Path) -> None:
    """Coalesce callback-free source snapshots; preserve completion barriers."""
    root = checkout / "Sources" / "CocoaSpiceRenderer"
    _replace_once(root / "include" / "CSMetalRenderer.h", [
        ("/// Modify upscaler and downscaler settings",
         "/// Integration-only mailbox burst test on an isolated renderer.\n"
         "- (BOOL)mrvVerifyPublicationMailbox NS_SWIFT_NAME(mrvVerifyPublicationMailbox());\n\n"
         "/// Modify upscaler and downscaler settings"),
    ])
    _replace_once(root / "CSMetalRenderer.m", [
        ("@interface CSMetalRenderer ()",
         """// Access batch fields only under the publication lock.
@interface _MRVPublication : NSObject
@property (nonatomic, strong, nullable) const _CSRendererSourceData *source;
@property (nonatomic) BOOL clearPending;
@end
@implementation _MRVPublication @end

// Isolated fixture: never used as a live display or submitted for rendering.
@interface _MRVPublicationFixture : NSObject<CSRenderSource>
@property (nonatomic, strong) id<MTLTexture> texture;
@property (nonatomic, strong) id<MTLBuffer> vertices;
@end
@implementation _MRVPublicationFixture
- (BOOL)isVisible { return YES; }
- (CGPoint)offset { return CGPointZero; }
- (NSUInteger)numVertices { return 6; }
- (BOOL)hasAlpha { return NO; }
- (BOOL)isInverted { return NO; }
- (id<CSRenderSource>)cursorSource { return nil; }
@end

@interface CSMetalRenderer ()
@property (nonatomic, strong) NSLock *mrvPublicationLock;
@property (nonatomic, strong, nullable) _MRVPublication *mrvPendingPublication;
- (void)mrvPublishSource:(nullable const _CSRendererSourceData *)source
                   clear:(BOOL)clear;"""),
        ("""        _renderCompletions = [NSMutableArray array];""",
         """        _renderCompletions = [NSMutableArray array];
        _mrvPublicationLock = [[NSLock alloc] init];"""),
        ("""    dispatch_async(dispatch_get_main_queue(), ^{
        self.renderSourceData = sourceData;
        self.renderNeedsUpdate = YES;
    });
}

- (void)invalidateRenderSource:""",
         """    [self mrvPublishSource:sourceData clear:NO];
}

- (void)invalidateRenderSource:"""),
        ("""    dispatch_async(dispatch_get_main_queue(), ^{
        if (completion) {
            [self _addDrawCompletion:completion];
        }
        self.renderSourceData = sourceData;
        self.renderNeedsUpdate = YES;
    });
}

- (void)disableRender {
    dispatch_async(dispatch_get_main_queue(), ^{
        // 先放掉等待中的 copyBuffer completion，再清畫面狀態。
        [self _completeDraw];
        self.renderSourceData = nil;
        self.renderNeedsUpdate = NO;
    });
}""",
         """    if (!completion) {
        [self mrvPublishSource:sourceData clear:NO];
        return;
    }
    // Legacy completion-bearing updates are explicit ordering barriers:
    // seal the preceding batch, then enqueue the original callback.
    [self.mrvPublicationLock lock];
    self.mrvPendingPublication = nil;
    dispatch_async(dispatch_get_main_queue(), ^{
        [self _addDrawCompletion:completion];
        self.renderSourceData = sourceData;
        self.renderNeedsUpdate = YES;
    });
    [self.mrvPublicationLock unlock];
}

- (void)mrvPublishSource:(const _CSRendererSourceData *)source clear:(BOOL)clear {
    [self.mrvPublicationLock lock];
    _MRVPublication *batch = self.mrvPendingPublication;
    if (batch) {
        batch.source = source;
        batch.clearPending |= clear;
        [self.mrvPublicationLock unlock];
        return;
    }
    batch = [_MRVPublication new];
    batch.source = source;
    batch.clearPending = clear;
    self.mrvPendingPublication = batch;
    // Schedule while locked so a completion-bearing barrier cannot overtake
    // this batch. The dispatched block never calls user code under the lock.
    dispatch_async(dispatch_get_main_queue(), ^{
        [self.mrvPublicationLock lock];
        const _CSRendererSourceData *latest = batch.source;
        BOOL needsClear = batch.clearPending;
        batch.source = nil;
        if (self.mrvPendingPublication == batch) self.mrvPendingPublication = nil;
        [self.mrvPublicationLock unlock];
        if (needsClear) [self _completeDraw];
        self.renderSourceData = latest;
        self.renderNeedsUpdate = latest != nil;
    });
    [self.mrvPublicationLock unlock];
}

- (void)disableRender {
    [self mrvPublishSource:nil clear:YES];
}

- (BOOL)mrvVerifyPublicationMailbox {
    if (![NSThread isMainThread] ||
        ![[[NSProcessInfo processInfo] environment][@"MRV_ENABLE_INTEGRATION_PROBES"] isEqualToString:@"1"] ||
        self.mrvPendingPublication || self.renderSourceData) return NO;
    _MRVPublicationFixture *fixture = [_MRVPublicationFixture new];
    MTLTextureDescriptor *desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                                                                  width:2 height:2 mipmapped:NO];
    fixture.texture = [self.device newTextureWithDescriptor:desc];
    fixture.vertices = [self.device newBufferWithLength:256 options:MTLResourceStorageModeShared];
    if (!fixture.texture || !fixture.vertices) return NO;
    __weak const _CSRendererSourceData *first;
    @autoreleasepool {
        [self invalidateRenderSource:fixture withCompletion:nil];
        first = self.mrvPendingPublication.source;
    }
    _MRVPublication *batch = self.mrvPendingPublication;
    if (!batch || !first) return NO;
    // No yield of the main thread: the queued drain cannot run yet.
    for (NSUInteger index = 0; index < 512; index++) {
        @autoreleasepool {
            [self invalidateRenderSource:fixture withCompletion:nil];
            if (self.mrvPendingPublication != batch || !batch.source) return NO;
        }
    }
    if (first != nil) return NO;
    [self disableRender];
    if (self.mrvPendingPublication != batch || batch.source || !batch.clearPending) return NO;
    [self invalidateRenderSource:fixture withCompletion:nil];
    if (self.mrvPendingPublication != batch || !batch.source || !batch.clearPending) return NO;
    // Leave the isolated renderer cleared before starting the scanout test.
    [self disableRender];
    return self.mrvPendingPublication == batch && !batch.source && batch.clearPending;
}"""),
    ])


def overlay_metal_presentation_backpressure(checkout: Path) -> None:
    """Bound submitted presentation work without waiting on the main actor."""
    root = checkout / "Sources" / "CocoaSpiceRenderer"
    _replace_once(root / "include" / "CSMetalRenderer.h", [
        ("/// Modify upscaler and downscaler settings",
         "/// Integration-only result of a real presentation saturation/recovery test.\n"
         "- (BOOL)mrvPresentationBackpressurePassed NS_SWIFT_NAME(mrvPresentationBackpressurePassed());\n\n"
         "/// Modify upscaler and downscaler settings"),
    ])
    _replace_once(root / "CSMetalRenderer.m", [
        ("@property (nonatomic) BOOL mrvSawRecovery;",
         "@property (nonatomic) BOOL mrvSawRecovery;\n"
         "// Main-queue-only admission, held through main completion delivery.\n"
         "@property (nonatomic) BOOL mrvPresentationInFlight;\n"
         "@property (nonatomic) BOOL mrvBurstArmed;\n"
         "@property (nonatomic) BOOL mrvBurstTesting;\n"
         "@property (nonatomic) NSUInteger mrvBurstBlocked;\n"
         "@property (nonatomic) BOOL mrvBurstPassed;\n"
         "@property (nonatomic) BOOL mrvBurstRecovered;"),
        ("""    const _CSRendererSourceData *sourceData = self.renderSourceData;

    // Do not ask MetalKit for a drawable on idle ticks.""",
         """    // Bound presentation to one outstanding command per renderer.
    // Do not acquire another drawable, consume dirty state, or wait for GPU.
    // Completion delivery on main reopens admission, even on GPU error.
    if (self.mrvPresentationInFlight) {
        if (self.mrvBurstTesting) self.mrvBurstBlocked++;
        return;
    }
    const _CSRendererSourceData *sourceData = self.renderSourceData;

    // Do not ask MetalKit for a drawable on idle ticks."""),
        ("""    BOOL rejectCompletion = self.mrvRejectNextCompletion;
    self.mrvRejectNextCompletion = NO;
    [commandBuffer addCompletedHandler:""",
         """    BOOL rejectCompletion = self.mrvRejectNextCompletion;
    self.mrvRejectNextCompletion = NO;
    BOOL probeRecovery = self.mrvBurstPassed;
    self.mrvPresentationInFlight = YES;
    [commandBuffer addCompletedHandler:"""),
        ("""        BOOL rendered = !rejectCompletion && commandBuffer.status == MTLCommandBufferStatusCompleted;
        dispatch_async(dispatch_get_main_queue(), ^{
            for (completionCallback_t completion in submittedCompletions)""",
         """        BOOL rendered = !rejectCompletion && commandBuffer.status == MTLCommandBufferStatusCompleted;
        dispatch_async(dispatch_get_main_queue(), ^{
            self.mrvPresentationInFlight = NO;
            if (rendered && probeRecovery) self.mrvBurstRecovered = YES;
            for (completionCallback_t completion in submittedCompletions)"""),
        ("""    // Finalize rendering here & push the command buffer to the GPU
    [commandBuffer commit];
}""",
         """    // Finalize rendering here & push the command buffer to the GPU
    [commandBuffer commit];
    if (self.mrvBurstArmed) {
        self.mrvBurstArmed = NO;
        self.mrvBurstTesting = YES;
        // No main-queue yield: the actual submitted command still owns the
        // slot, even if the GPU finishes before these attempts.
        self.renderNeedsUpdate = YES;
        for (NSUInteger index = 0; index < 128; index++) {
            [self drawInMTKView:view];
        }
        self.mrvBurstTesting = NO;
        self.mrvBurstPassed = self.mrvPresentationInFlight &&
            self.mrvBurstBlocked == 128 && self.renderNeedsUpdate;
    }
}"""),
        ("""    self.mrvRejectNextCompletion = YES;
    return YES;
}""",
         """    self.mrvRejectNextCompletion = YES;
    self.mrvBurstBlocked = 0;
    self.mrvBurstPassed = NO;
    self.mrvBurstRecovered = NO;
    self.mrvBurstArmed = YES;
    return YES;
}

- (BOOL)mrvPresentationBackpressurePassed {
    if (![NSThread isMainThread] ||
        ![[[NSProcessInfo processInfo] environment][@"MRV_ENABLE_INTEGRATION_PROBES"] isEqualToString:@"1"])
        return NO;
    return self.mrvBurstPassed && self.mrvBurstRecovered &&
           self.mrvBurstBlocked == 128;
}"""),
    ])


def overlay_graphics_allocation_budget(checkout: Path) -> None:
    """Charge owned display/cursor resources until their Objective-C lifetime ends."""
    root = checkout / "Sources" / "CocoaSpice"
    (root / "MRVGraphicsBudget.h").write_text("""#import <Foundation/Foundation.h>
@import Metal;

NS_ASSUME_NONNULL_BEGIN
// Conservative logical payload budget, NOT measured GPU residency.
id<MTLTexture> _Nullable MRVNewTexture(id<MTLDevice> device, MTLTextureDescriptor *desc) NS_RETURNS_RETAINED;
id<MTLBuffer> _Nullable MRVNewBuffer(id<MTLDevice> device, NSUInteger length, MTLResourceOptions options) NS_RETURNS_RETAINED;
id<MTLBuffer> _Nullable MRVNewBufferWithBytes(id<MTLDevice> device, const void *bytes, NSUInteger length, MTLResourceOptions options) NS_RETURNS_RETAINED;
NS_ASSUME_NONNULL_END
""")
    display = root / "CSDisplay.m"
    _replace_once(display, [
        ("#import <stdio.h>", '#import <stdio.h>\n#import "MRVGraphicsBudget.h"\n#import <objc/runtime.h>\n#import <stdatomic.h>'),
        ("@implementation CSDisplay",
         """// One process-wide budget, shared by all display and cursor channels.
static const uint64_t mrvGraphicsMiB = 1024ull * 1024ull;
static atomic_uint_fast64_t mrvGraphicsBytes = 0;

// Hardware-adaptive admission policy; not a claim of actual GPU residency.
// Unknown RAM or working-set information uses a conservative 512 MiB input.
// Never raise a small nonzero recommendation to an artificial minimum.
static uint64_t mrv_graphics_policy(uint64_t physical, uint64_t workingSet) {
    uint64_t ramCap = physical ? physical / 16 : 512 * mrvGraphicsMiB;
    uint64_t gpuCap = workingSet ? workingSet / 4 : 512 * mrvGraphicsMiB;
    return MIN(MIN(ramCap, gpuCap), 2048 * mrvGraphicsMiB);
}

static uint64_t mrv_graphics_limit(id<MTLDevice> device) {
    if (!device) return 0;
    return mrv_graphics_policy(NSProcessInfo.processInfo.physicalMemory,
                               device.recommendedMaxWorkingSetSize);
}
static char mrvGraphicsReservationKey;

@interface _MRVGraphicsReservation : NSObject
@property (nonatomic) uint64_t bytes;
@end

@implementation _MRVGraphicsReservation
- (void)dealloc {
    if (_bytes) atomic_fetch_sub_explicit(&mrvGraphicsBytes, _bytes, memory_order_relaxed);
}
@end

static _MRVGraphicsReservation * _Nullable mrv_reserve_graphics(uint64_t bytes, uint64_t limit) NS_RETURNS_RETAINED;
static _MRVGraphicsReservation * _Nullable mrv_reserve_graphics(uint64_t bytes, uint64_t limit) {
    if (!bytes || bytes > limit || limit > 2048 * mrvGraphicsMiB) return nil;
    uint_fast64_t used = atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed);
    do {
        if (used > limit - bytes) return nil;
    } while (!atomic_compare_exchange_weak_explicit(&mrvGraphicsBytes, &used, used + bytes,
                                                     memory_order_relaxed, memory_order_relaxed));
    _MRVGraphicsReservation *reservation = [_MRVGraphicsReservation new];
    reservation.bytes = bytes;
    return reservation;
}

id<MTLTexture> MRVNewTexture(id<MTLDevice> device, MTLTextureDescriptor *desc) {
    // All selected textures are 2D, nonmipmapped, one sample, at most
    // four bytes per pixel. Charge 4 even for the 16-bit canvas format.
    if (!device || !desc.width || !desc.height || desc.width > 16384 || desc.height > 16384 ||
        desc.textureType != MTLTextureType2D || desc.mipmapLevelCount != 1 ||
        desc.sampleCount != 1 || desc.arrayLength != 1 ||
        desc.width > mrv_graphics_limit(device) / 4 / desc.height) return nil;
    _MRVGraphicsReservation *reservation = mrv_reserve_graphics((uint64_t)desc.width * desc.height * 4,
                                                              mrv_graphics_limit(device));
    if (!reservation) return nil;
    id<MTLTexture> texture = [device newTextureWithDescriptor:desc];
    if (texture) objc_setAssociatedObject(texture, &mrvGraphicsReservationKey, reservation, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    // Failed allocation releases the reservation. Successful allocation
    // keeps it alive with the actual resource, not with the session wrapper.
    return texture;
}

id<MTLBuffer> MRVNewBuffer(id<MTLDevice> device, NSUInteger length, MTLResourceOptions options) {
    if (!device) return nil;
    _MRVGraphicsReservation *reservation = mrv_reserve_graphics(length, mrv_graphics_limit(device));
    if (!reservation) return nil;
    id<MTLBuffer> buffer = [device newBufferWithLength:length options:options];
    if (buffer) objc_setAssociatedObject(buffer, &mrvGraphicsReservationKey, reservation, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    return buffer;
}

id<MTLBuffer> MRVNewBufferWithBytes(id<MTLDevice> device, const void *bytes, NSUInteger length, MTLResourceOptions options) {
    if (!device || !bytes) return nil;
    _MRVGraphicsReservation *reservation = mrv_reserve_graphics(length, mrv_graphics_limit(device));
    if (!reservation) return nil;
    id<MTLBuffer> buffer = [device newBufferWithBytes:bytes length:length options:options];
    if (buffer) objc_setAssociatedObject(buffer, &mrvGraphicsReservationKey, reservation, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    return buffer;
}

static BOOL mrv_verify_graphics_budget(id<MTLDevice> device) {
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") != 0) return NO;
    const uint64_t MiB = mrvGraphicsMiB;
    // Synthetic Intel/integrated, discrete, unified and unknown input vectors.
    if (mrv_graphics_policy(8192 * MiB, 4096 * MiB) != 512 * MiB ||
        mrv_graphics_policy(16384 * MiB, 2048 * MiB) != 512 * MiB ||
        mrv_graphics_policy(32768 * MiB, 24576 * MiB) != 2048 * MiB ||
        mrv_graphics_policy(65536 * MiB, 65536 * MiB) != 2048 * MiB ||
        mrv_graphics_policy(0, 0) != 512 * MiB ||
        mrv_graphics_policy(4096 * MiB, 0) != 256 * MiB ||
        mrv_graphics_policy(0, 64 * MiB) != 16 * MiB ||
        mrv_graphics_policy(UINT64_MAX, UINT64_MAX) != 2048 * MiB ||
        mrv_graphics_policy(15, 3) != 0) return NO;
    uint64_t limit = mrv_graphics_limit(device);
    if (limit < 6144 || limit > 2048 * MiB) return NO;
    uint64_t baseline = atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed);
    if (baseline != 0) return NO; // isolated process before display allocations
    MTLTextureDescriptor *desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                                                                  width:16 height:16 mipmapped:NO];
    __weak id<MTLTexture> old;
    @autoreleasepool {
        // Two independent owners charge the same process-wide ledger.
        __attribute__((objc_precise_lifetime)) id<MTLTexture> texture = MRVNewTexture(device, desc);
        __attribute__((objc_precise_lifetime)) id<MTLBuffer> staging = MRVNewBuffer(device, 4096, MTLResourceStorageModeShared);
        if (!texture || !staging) return NO;
        old = texture;
        if (atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed) != 5120) return NO;
        @autoreleasepool {
            // Fill the rest with an accounting-only reservation; never
            // allocate a GiB on the CI runner to exercise rejection.
            __attribute__((objc_precise_lifetime)) _MRVGraphicsReservation *full = mrv_reserve_graphics(limit - 5120, limit);
            if (!full || mrv_reserve_graphics(1, limit) || MRVNewTexture(device, desc) ||
                MRVNewBuffer(device, 1, MTLResourceStorageModeShared)) return NO;
            if (atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed) != limit) return NO;
        }
        if (atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed) != 5120 || !old ||
            mrv_reserve_graphics(1, 5120) || mrv_reserve_graphics(1, 4096)) return NO;
        @autoreleasepool {
            __attribute__((objc_precise_lifetime)) id<MTLTexture> recovered = MRVNewTexture(device, desc);
            if (!recovered || atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed) != 6144) return NO;
        }
        if (atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed) != 5120) return NO;
    }
    return !old && atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed) == baseline;
}

@implementation CSDisplay"""),
        ("""    id<MTLTexture> texture = [self.device newTextureWithDescriptor:textureDescriptor];
    id<MTLBuffer> buffer = [self.device newBufferWithLength:canvasSize
                                                   options:MTLResourceStorageModeShared];""",
         """    id<MTLTexture> texture = MRVNewTexture(self.device, textureDescriptor);
    id<MTLBuffer> buffer = texture ? MRVNewBuffer(self.device, canvasSize, MTLResourceStorageModeShared) : nil;"""),
        ("""    self.shadowTexture = [self.device newTextureWithDescriptor:textureDescriptor];""",
         """    self.shadowTexture = MRVNewTexture(self.device, textureDescriptor);"""),
        ("""    self.vertices = [self.device newBufferWithBytes:quadVertices
                                             length:sizeof(quadVertices)
                                            options:MTLResourceCPUCacheModeWriteCombined];""",
         """    self.vertices = MRVNewBufferWithBytes(self.device, quadVertices, sizeof(quadVertices),
                                         MTLResourceCPUCacheModeWriteCombined);"""),
        ("""        // An isolated, unconnected cursor channel exercises the same worker""",
         """        if (!mrv_verify_graphics_budget(renderer.device)) {
            display = nil;
            g_object_unref(session);
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO); });
            return;
        }
        printf("MRV_GRAPHICS_BUDGET_OK limit=%llu vectors=9\\n",
               (unsigned long long)mrv_graphics_limit(renderer.device)); fflush(stdout);
        // An isolated, unconnected cursor channel exercises the same worker"""),
    ])
    _replace_once(root / "CSCursor.m", [
        ("#import <stdio.h>", '#import <stdio.h>\n#import "MRVGraphicsBudget.h"'),
        ("id<MTLTexture> texture = [device newTextureWithDescriptor:textureDescriptor];",
         "id<MTLTexture> texture = MRVNewTexture(device, textureDescriptor);"),
        ("""    id<MTLBuffer> vertices = [device newBufferWithBytes:quadVertices
                                                length:sizeof(quadVertices)
                                               options:MTLResourceStorageModeShared];""",
         """    id<MTLBuffer> vertices = texture ? MRVNewBufferWithBytes(device, quadVertices, sizeof(quadVertices),
                                                             MTLResourceStorageModeShared) : nil;"""),
    ])


def overlay_canvas_allocation_retry(checkout: Path) -> None:
    """Retry failed owned canvas allocations with one weak delayed wakeup."""
    path = checkout / "Sources" / "CocoaSpice" / "CSDisplay.m"
    _replace_once(path, [
        ("@property (nonatomic) NSUInteger mrvCanvasFaultStage;",
         "@property (nonatomic) NSUInteger mrvCanvasFaultStage;\n"
         "@property (nonatomic) BOOL mrvAllocationRetryPending;\n"
         "@property (nonatomic) NSUInteger mrvAllocationRetryDelayMs;\n"
         "@property (nonatomic) NSUInteger mrvBudgetRecoveryStage;\n"
         "@property (nonatomic, strong, nullable) id mrvBudgetTestHold;\n"
         "- (void)mrvScheduleCanvasAllocationRetry;"),
        ("""    self.canvasData = NULL;
    self.canvasBuffer = NULL; // no more new draws""",
         """    self.canvasData = NULL;
    self.mrvBudgetTestHold = nil;
    self.mrvAllocationRetryDelayMs = 0;
    self.canvasBuffer = NULL; // no more new draws"""),
        ("""    [self rebuildDisplayVertices];
    if (!CGRectIsEmpty(self.visibleArea) && self.canvasData && self.canvasBuffer && self.vertices) {""",
         """    if (self.canvasData && !CGRectIsEmpty(self.visibleArea) &&
        (!self.canvasBuffer || !self.canvasTexture || !self.vertices)) {
        // Reattach must recover allocations previously denied while unhosted.
        [self mrvScheduleCanvasAllocationRetry];
        return;
    }
    [self rebuildDisplayVertices];
    if (!CGRectIsEmpty(self.visibleArea) && self.canvasData && self.canvasBuffer && self.vertices) {"""),
        ("""- (void)rebuildCanvasTexture {
    // Invalidate old publication even when allocation or validation fails.""",
         """- (void)mrvScheduleCanvasAllocationRetry {
    NSAssert(CSMain.sharedInstance.isCurrentContextMain, @"Canvas allocation retry belongs to worker");
    if (self.mrvAllocationRetryPending || !self.canvasData || self.isGLEnabled ||
        !self.device || !self.renderers.count || CGRectIsEmpty(self.visibleArea)) return;
    self.mrvAllocationRetryPending = YES;
    NSUInteger delay = self.mrvAllocationRetryDelayMs ?: 500;
    self.mrvAllocationRetryDelayMs = MIN(delay * 2, 4000);
    // The timer owns neither the display nor a raw framebuffer pointer.
    // Recheck current state after admission on the worker; no stale surface
    // data is captured, and a destroyed/unhosted canvas stops this chain.
    __weak CSDisplay *weakDisplay = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)delay * NSEC_PER_MSEC),
                   dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        [CSMain.sharedInstance asyncWith:^{
            CSDisplay *display = weakDisplay;
            if (!display) return;
            display.mrvAllocationRetryPending = NO;
            if (!display.canvasData || display.isGLEnabled || !display.device ||
                !display.renderers.count || CGRectIsEmpty(display.visibleArea)) {
                display.mrvBudgetTestHold = nil;
                display.mrvAllocationRetryDelayMs = 0;
                return;
            }
            if (display.mrvBudgetRecoveryStage == 1 && display.mrvBudgetTestHold) {
                display.mrvBudgetTestHold = nil;
                display.mrvBudgetRecoveryStage = 2;
            }
            if (!display.canvasBuffer || !display.canvasTexture || !display.vertices)
                [display rebuildCanvasTexture];
            else
                display.mrvAllocationRetryDelayMs = 0;
        }];
    });
}

- (void)rebuildCanvasTexture {
    // Invalidate old publication even when allocation or validation fails."""),
        ("""    id<MTLTexture> texture = MRVNewTexture(self.device, textureDescriptor);
    id<MTLBuffer> buffer = texture ? MRVNewBuffer(self.device, canvasSize, MTLResourceStorageModeShared) : nil;""",
         """    if (!self.renderers.count) return;
    // Integration-only shared-ledger exhaustion; no actual large allocation.
    if (!self.mrvBudgetRecoveryStage &&
        g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") == 0 &&
        g_strcmp0(g_getenv("MRV_CANVAS_BUDGET_FAULT"), "1") == 0) {
        uint64_t used = atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed);
        uint64_t limit = mrv_graphics_limit(self.device);
        if (used < limit) {
            self.mrvBudgetTestHold = mrv_reserve_graphics(limit - used, limit);
            if (self.mrvBudgetTestHold) self.mrvBudgetRecoveryStage = 1;
        }
    }
    id<MTLTexture> texture = MRVNewTexture(self.device, textureDescriptor);
    id<MTLBuffer> buffer = texture ? MRVNewBuffer(self.device, canvasSize, MTLResourceStorageModeShared) : nil;"""),
        ("""        self.canvasDirtyRect = CGRectZero;
        return;
    }
    // A new staging generation""",
         """        self.canvasDirtyRect = CGRectZero;
        [self mrvScheduleCanvasAllocationRetry];
        return;
    }
    // A new staging generation"""),
        ("""    [self rebuildDisplayVertices];
    if (self.vertices) {
        self.ready = YES;
    }
    [self drawRegion:visibleArea];""",
         """    [self rebuildDisplayVertices];
    if (!self.vertices) {
        self.ready = NO;
        self.canvasBuffer = nil;
        self.canvasTexture = nil;
        [self mrvScheduleCanvasAllocationRetry];
        return;
    }
    self.ready = YES;
    self.mrvAllocationRetryDelayMs = 0;
    [self drawRegion:visibleArea];"""),
        ("""        self.canvasUploadValid = YES;
        self.canvasRetryAvailable = YES;
        [self invalidate];""",
         """        self.canvasUploadValid = YES;
        self.canvasRetryAvailable = YES;
        [self invalidate];
        if (self.mrvBudgetRecoveryStage == 2 && full) {
            self.mrvBudgetRecoveryStage = 3;
            puts("MRV_CANVAS_BUDGET_RECOVERY_OK"); fflush(stdout);
        }"""),
    ])


def overlay_graphics_budget_observation(checkout: Path) -> None:
    """Expose a test-only numeric ledger reading without retaining resources."""
    root = checkout / "Sources" / "CocoaSpice"
    _replace_once(root / "include" / "CSDisplay.h", [
        ("- (void)screenshotWithCompletion:(screenshotCallback_t)completion;",
         "- (void)screenshotWithCompletion:(screenshotCallback_t)completion;\n"
         "/// Integration-only process-wide logical resource bytes; UINT64_MAX when disabled.\n"
         "+ (uint64_t)mrvGraphicsBytesForProbe NS_SWIFT_NAME(mrvGraphicsBytesForProbe());"),
    ])
    _replace_once(root / "CSDisplay.m", [
        ("@implementation CSDisplay",
         """@implementation CSDisplay

+ (uint64_t)mrvGraphicsBytesForProbe {
    if (g_strcmp0(g_getenv("MRV_ENABLE_INTEGRATION_PROBES"), "1") != 0) return UINT64_MAX;
    return atomic_load_explicit(&mrvGraphicsBytes, memory_order_relaxed);
}"""),
    ])


def overlay_metal_draw_failure_recovery(checkout: Path) -> None:
    """Do not present an unencoded draw; retry failed current presentations."""
    root = checkout / "Sources" / "CocoaSpiceRenderer"
    _replace_once(root / "include" / "CSMetalRenderer.h", [
        ("/// Modify upscaler and downscaler settings",
         "/// Integration-only one-shot encoder rejection and completion failure simulation.\n"
         "- (BOOL)mrvArmDrawFailureProbe NS_SWIFT_NAME(mrvArmDrawFailureProbe());\n"
         "- (BOOL)mrvDrawFailureProbePassed NS_SWIFT_NAME(mrvDrawFailureProbePassed());\n\n"
         "/// Modify upscaler and downscaler settings"),
    ])
    _replace_once(root / "CSMetalRenderer.m", [
        ("@property (nonatomic) BOOL renderNeedsUpdate;",
         "@property (nonatomic) BOOL renderNeedsUpdate;\n"
         "@property (nonatomic) BOOL mrvRejectNextEncode;\n"
         "@property (nonatomic) BOOL mrvRejectNextCompletion;\n"
         "@property (nonatomic) BOOL mrvSawEncodeRejection;\n"
         "@property (nonatomic) BOOL mrvSawCompletionRejection;\n"
         "@property (nonatomic) BOOL mrvSawRecovery;"),
        ("""    [self _renderCommand:commandBuffer
              drawSource:sourceData
          viewportOrigin:self.renderViewportOrigin
           viewportScale:self.renderViewportScale
            viewportSize:self.renderViewportSize
                 sampler:self.renderSampler
    renderPassDescriptor:renderPassDescriptor];""",
         """    BOOL rejectEncode = self.mrvRejectNextEncode;
    if (rejectEncode) {
        self.mrvRejectNextEncode = NO;
        self.mrvSawEncodeRejection = YES;
    }
    if (rejectEncode || ![self _renderCommand:commandBuffer
              drawSource:sourceData
          viewportOrigin:self.renderViewportOrigin
           viewportScale:self.renderViewportScale
            viewportSize:self.renderViewportSize
                 sampler:self.renderSampler
    renderPassDescriptor:renderPassDescriptor]) {
        // No encoded frame: do not present or report successful rendering.
        self.renderNeedsUpdate = YES;
        [self _completeDraw];
        return;
    }"""),
        ("""    [self.renderCompletions removeAllObjects];
    [commandBuffer addCompletedHandler:^(id<MTLCommandBuffer> commandBuffer) {
        BOOL rendered = commandBuffer.status == MTLCommandBufferStatusCompleted;""",
         """    [self.renderCompletions removeAllObjects];
    BOOL rejectCompletion = self.mrvRejectNextCompletion;
    self.mrvRejectNextCompletion = NO;
    [commandBuffer addCompletedHandler:^(id<MTLCommandBuffer> commandBuffer) {
        BOOL rendered = !rejectCompletion && commandBuffer.status == MTLCommandBufferStatusCompleted;"""),
        ("""            if (rendered && frameHandler) {
                frameHandler();
            }""",
         """            if (!rendered && self.renderSourceData == sourceData) {
                // Never resurrect a disabled or superseded source. Retry a
                // retained current frame on the next regular draw tick.
                self.renderNeedsUpdate = YES;
            }
            if (rejectCompletion) self.mrvSawCompletionRejection = YES;
            if (rendered && self.mrvSawCompletionRejection) self.mrvSawRecovery = YES;
            if (rendered && frameHandler) {
                frameHandler();
            }"""),
        ("""    renderEncoder.label = @"View Presentation";""",
         """    if (!renderEncoder) return NO;
    renderEncoder.label = @"View Presentation";"""),
        ("""    [renderEncoder endEncoding];
}

- (void)_renderEncoder:""",
         """    [renderEncoder endEncoding];
    return YES;
}

- (void)_renderEncoder:"""),
        ("""- (void)requestPresentationRefresh {""",
         """- (BOOL)mrvArmDrawFailureProbe {
    if (![NSThread isMainThread] ||
        ![[[NSProcessInfo processInfo] environment][@"MRV_ENABLE_INTEGRATION_PROBES"] isEqualToString:@"1"])
        return NO;
    self.mrvSawEncodeRejection = NO;
    self.mrvSawCompletionRejection = NO;
    self.mrvSawRecovery = NO;
    self.mrvRejectNextEncode = YES;
    self.mrvRejectNextCompletion = YES;
    return YES;
}

- (BOOL)mrvDrawFailureProbePassed {
    if (![NSThread isMainThread] ||
        ![[[NSProcessInfo processInfo] environment][@"MRV_ENABLE_INTEGRATION_PROBES"] isEqualToString:@"1"])
        return NO;
    return !self.mrvRejectNextEncode && !self.mrvRejectNextCompletion &&
           self.mrvSawEncodeRejection && self.mrvSawCompletionRejection && self.mrvSawRecovery;
}

- (void)requestPresentationRefresh {"""),
    ])


def overlay_clipboard_input_guards(checkout: Path) -> None:
    """Reject malformed or oversized remote data before bridging into Swift."""
    path = checkout / "Sources" / "CocoaSpice" / "CSSession.m"
    _replace_once(path, [
        ("""    CSSession *self = (__bridge CSSession *)user_data;
    char *textData;

    SPICE_DEBUG("clipboard got data");
    
    if (type == VD_AGENT_CLIPBOARD_UTF8_TEXT && size > 0) {
        gchar *conv = NULL;
        /* on windows, gtk+ would already convert to LF endings, but
           not on unix */
        if (spice_main_channel_agent_test_capability(self.main, VD_AGENT_CAP_GUEST_LINEEND_CRLF)) {
            conv = spice_dos2unix((gchar*)data, size);
            size = (guint)strlen(conv);
        }
        // original data may not be null terminated
        textData = calloc(size + 1, sizeof(char));
        memcpy(textData, conv ? conv : (const char *)data, size);
        NSString *string = [NSString stringWithUTF8String:textData];
        free(textData);
        [self.pasteboardDelegate setString:string];
        g_free(conv);
    } else if (type == VD_AGENT_CLIPBOARD_UTF8_TEXT) {
        [self.pasteboardDelegate setString:@""];
    } else {
        CSPasteboardType cspbType = cspbTypeForClipboardType(type);
        NSData *pasteData = [NSData dataWithBytes:data length:size];
        [self.pasteboardDelegate setData:pasteData forType:cspbType];
    }""",
         """    CSSession *self = (__bridge CSSession *)user_data;
    // Match the Swift per-item bound before allocating or bridging data.
    if (main != self.main || selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD ||
        !self.shareClipboard || self.sessionReadOnly || !self.pasteboardDelegate ||
        size > 16u * 1024u * 1024u || (size && !data)) return;

    if (type == VD_AGENT_CLIPBOARD_UTF8_TEXT) {
        if (!size) {
            [self.pasteboardDelegate setString:@""];
            return;
        }
        // Permit a conventional single terminal NUL but reject embedded NUL
        // and malformed UTF-8 rather than truncating or bridging nil.
        if (data[size - 1] == 0) --size;
        if (size && !g_utf8_validate((const gchar *)data, size, NULL)) return;
        NSString *string = size ?
            [[NSString alloc] initWithBytes:data length:size encoding:NSUTF8StringEncoding] : @"";
        if (!string) return;
        if (spice_main_channel_agent_test_capability(main, VD_AGENT_CAP_GUEST_LINEEND_CRLF)) {
            string = [string stringByReplacingOccurrencesOfString:@"\\r\\n" withString:@"\\n"];
        }
        [self.pasteboardDelegate setString:string];
    } else {
        switch (type) {
            case VD_AGENT_CLIPBOARD_IMAGE_PNG:
            case VD_AGENT_CLIPBOARD_IMAGE_BMP:
            case VD_AGENT_CLIPBOARD_IMAGE_TIFF:
            case VD_AGENT_CLIPBOARD_IMAGE_JPG:
                break;
            default: return;
        }
        CSPasteboardType cspbType = cspbTypeForClipboardType(type);
        NSData *pasteData = [NSData dataWithBytes:data length:size];
        [self.pasteboardDelegate setData:pasteData forType:cspbType];
    }"""),
        ("""    CSPasteboardType cspbType = cspbTypeForClipboardType(type);
    NSData *data = [self.pasteboardDelegate dataForType:cspbType];""",
         """    switch (type) {
        case VD_AGENT_CLIPBOARD_UTF8_TEXT:
        case VD_AGENT_CLIPBOARD_IMAGE_PNG:
        case VD_AGENT_CLIPBOARD_IMAGE_BMP:
        case VD_AGENT_CLIPBOARD_IMAGE_TIFF:
        case VD_AGENT_CLIPBOARD_IMAGE_JPG: break;
        default: return FALSE;
    }
    CSPasteboardType cspbType = cspbTypeForClipboardType(type);
    NSData *data = [self.pasteboardDelegate dataForType:cspbType];"""),
        ("""    SPICE_DEBUG("[CocoaSpice] seen UIPasteboardChangedNotification");""",
         """    if (notification.object != self.pasteboardDelegate) return;
    SPICE_DEBUG("[CocoaSpice] seen UIPasteboardChangedNotification");"""),
        ("""    SPICE_DEBUG("[CocoaSpice] seen UIPasteboardRemovedNotification");""",
         """    if (notification.object != self.pasteboardDelegate) return;
    SPICE_DEBUG("[CocoaSpice] seen UIPasteboardRemovedNotification");"""),
    ])
    # Match only within the named release callback, not its entire body.
    # Preserve any upstream release behavior/checks; fail on missing or
    # ambiguous function boundaries instead of silently skipping the guard.
    text = path.read_text()
    begin = text.index("static void cs_clipboard_release(")
    end = text.index("\nstatic void ", begin + 1)
    release = text[begin:end]
    anchor = "CSSession *self = (__bridge CSSession *)user_data;"
    if release.count(anchor) != 1:
        raise SystemExit("CSSession.m: ambiguous clipboard release prologue")
    release = release.replace(
        anchor,
        anchor + "\n    if (main != self.main || selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD ||"
        "\n        self.sessionReadOnly || !self.shareClipboard) return;",
        1,
    )
    path.write_text(text[:begin] + release + text[end:])



def overlay_clipboard_request_epochs(checkout: Path) -> None:
    """Track outstanding legacy clipboard requests on the GLib context.

    A response has a type but no request ID. Do not issue a second request
    for that type until the first has been consumed, even across activation.
    """
    source = checkout / "Sources" / "CocoaSpice"
    _replace_once(source / "include" / "CSSession.h", [
        ("@property (nonatomic, weak, nullable) id<CSPasteboardDelegate> pasteboardDelegate;",
         "@property (nonatomic, weak, nullable) id<CSPasteboardDelegate> pasteboardDelegate;\n\n"
         "/// Serialize clipboard activation and outstanding request epochs on the worker.\n"
         "- (void)pve_setClipboardDelegate:(nullable id<CSPasteboardDelegate>)delegate enabled:(BOOL)enabled "
         "NS_SWIFT_NAME(pve_setClipboardDelegate(_:enabled:));"),
    ])
    path = source / "CSSession.m"
    _replace_once(path, [
        ("@property (nonatomic, nullable) SpiceMainChannel *main;",
         "@property (nonatomic, nullable) SpiceMainChannel *main;\n"
         "@property (atomic) NSUInteger clipboardEpoch;\n"
         "@property (nonatomic, strong) NSMutableDictionary<NSNumber *, NSNumber *> *clipboardRequests;"),
        ("@implementation CSSession\n",
         """@implementation CSSession

- (void)pve_setClipboardDelegate:(id<CSPasteboardDelegate>)delegate enabled:(BOOL)enabled {
    [CSMain.sharedInstance syncWith:^{
        if (self.shareClipboard != enabled || self.pasteboardDelegate != delegate) {
            self.clipboardEpoch += 1;
        }
        self.shareClipboard = enabled;
        self.pasteboardDelegate = delegate;
        // Keep outstanding requests until their replies arrive, even if
        // the old activation is no longer eligible to write.
    }];
}
"""),
        ("""    // Match the Swift per-item bound before allocating or bridging data.
    if (main != self.main || selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD ||""",
         """    // Consume exactly one request, including stale/malformed replies.
    // Unsolicited data is never allowed to reach the pasteboard.
    if (main != self.main || selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD) return;
    NSNumber *requestedEpoch = self.clipboardRequests[@(type)];
    [self.clipboardRequests removeObjectForKey:@(type)];
    if (!requestedEpoch || requestedEpoch.unsignedIntegerValue != self.clipboardEpoch) return;
    // Match the Swift per-item bound before allocating or bridging data.
    if (main != self.main || selection != VD_AGENT_CLIPBOARD_SELECTION_CLIPBOARD ||"""),
        ("""    g_object_ref(main);
    [CSMain.sharedInstance asyncWith:^{
        for (int n = 0; n < ntypes; ++n) {
            spice_main_channel_clipboard_selection_request(main, selection,
                                                           types[n]);
        }
        g_object_unref(main);
    }];""",
         """    if (main != self.main || !self.pasteboardDelegate || !ntypes || !types || ntypes > 32)
        return FALSE;
    // Signal-owned types are only valid during the callback.
    NSData *offered = [NSData dataWithBytes:types length:ntypes * sizeof(guint32)];
    NSUInteger epoch = self.clipboardEpoch;
    g_object_ref(main);
    [CSMain.sharedInstance asyncWith:^{
        if (self.main == main && self.shareClipboard && !self.sessionReadOnly &&
            self.pasteboardDelegate && self.clipboardEpoch == epoch) {
            if (!self.clipboardRequests) self.clipboardRequests = [NSMutableDictionary dictionary];
            const guint32 *copiedTypes = offered.bytes;
            for (guint n = 0; n < ntypes; ++n) {
                guint32 type = copiedTypes[n];
                switch (type) {
                    case VD_AGENT_CLIPBOARD_UTF8_TEXT:
                    case VD_AGENT_CLIPBOARD_IMAGE_PNG:
                    case VD_AGENT_CLIPBOARD_IMAGE_BMP:
                    case VD_AGENT_CLIPBOARD_IMAGE_TIFF:
                    case VD_AGENT_CLIPBOARD_IMAGE_JPG: break;
                    default: continue;
                }
                if (self.clipboardRequests[@(type)]) continue;
                self.clipboardRequests[@(type)] = @(epoch);
                spice_main_channel_clipboard_selection_request(main, selection, type);
            }
        }
        g_object_unref(main);
    }];"""),
        ("""        [CSMain.sharedInstance asyncWith:^{
            spice_main_channel_clipboard_selection_notify(main, selection, type, data.bytes, data.length);
            g_object_unref(main);
        }];""",
         """        NSUInteger epoch = self.clipboardEpoch;
        [CSMain.sharedInstance asyncWith:^{
            if (self.main == main && self.shareClipboard && !self.sessionReadOnly &&
                self.pasteboardDelegate && self.clipboardEpoch == epoch)
                spice_main_channel_clipboard_selection_notify(main, selection, type, data.bytes, data.length);
            g_object_unref(main);
        }];"""),
        ("""        self.main = g_object_ref(SPICE_MAIN_CHANNEL(channel));""",
         """        [self.clipboardRequests removeAllObjects];
        self.clipboardEpoch += 1;
        self.main = g_object_ref(SPICE_MAIN_CHANNEL(channel));"""),
        ("""        g_object_unref(self.main);
        self.main = NULL;""",
         """        [self.clipboardRequests removeAllObjects];
        self.clipboardEpoch += 1;
        g_object_unref(self.main);
        self.main = NULL;"""),
    ])


def overlay_scanout_runtime_probe(checkout: Path) -> None:
    """Exercise actual scanout code with a local IOSurface and real Metal queue.

    The isolated display owns an unconnected SpiceChannel; no server data,
    IOSurface ID lookup or fd passing is simulated by this probe.
    """
    source = checkout / "Sources" / "CocoaSpice"
    _replace_once(source / "include" / "CSDisplay.h", [
        ("- (void)screenshotWithCompletion:(screenshotCallback_t)completion;",
         "- (void)screenshotWithCompletion:(screenshotCallback_t)completion;\n\n"
         "/// Isolated integration probe; never modifies a live remote display.\n"
         "/// Completion is delivered on the AppKit main queue after worker cleanup.\n"
         "+ (void)pve_testScanoutWithRenderer:(id<CSRenderer>)renderer "
         "replacement:(id<CSRenderer>)replacement "
         "observe:(nullable void (^)(NSUInteger, void (^)(BOOL)))observe "
         "completion:(void (^)(BOOL))completion NS_SWIFT_NAME(pve_testScanout(_:replacement:observe:completion:));"),
    ])
    path = source / "CSDisplay.m"
    _replace_once(path, [
        ("#import <mach/vm_page_size.h>", "#import <mach/vm_page_size.h>\n#import <stdio.h>"),
        ("#pragma mark - Display events",
         """// Test helpers are used only by the explicit packaged-app probe.
static BOOL mrv_fill_surface(IOSurfaceRef surface, uint32_t value, BOOL patch) {
    if (IOSurfaceLock(surface, 0, NULL) != kIOReturnSuccess) return NO;
    uint8_t *base = IOSurfaceGetBaseAddress(surface);
    size_t stride = IOSurfaceGetBytesPerRow(surface);
    if (base) {
        for (size_t y = 0; y < 64; ++y) {
            uint32_t *row = (uint32_t *)(base + y * stride);
            for (size_t x = 0; x < 64; ++x)
                if (!patch || (x >= 24 && x < 40 && y >= 24 && y < 40)) row[x] = value;
        }
    }
    IOSurfaceUnlock(surface, 0, NULL);
    return base != NULL;
}

static BOOL mrv_scanout_pixel(id<MTLTexture> texture, id<MTLCommandQueue> queue,
                              NSUInteger x, NSUInteger y, uint32_t expected) {
    if (!texture || texture.storageMode != MTLStorageModePrivate || texture.iosurface) return NO;
    id<MTLBuffer> buffer = [queue.device newBufferWithLength:256 options:MTLResourceStorageModeShared];
    id<MTLCommandBuffer> command = [queue commandBuffer];
    id<MTLBlitCommandEncoder> encoder = [command blitCommandEncoder];
    if (!buffer || !encoder) return NO;
    [encoder copyFromTexture:texture sourceSlice:0 sourceLevel:0
                sourceOrigin:MTLOriginMake(x,y,0) sourceSize:MTLSizeMake(1,1,1)
                    toBuffer:buffer destinationOffset:0 destinationBytesPerRow:256
           destinationBytesPerImage:256];
    [encoder endEncoding];
    [command commit];
    // This is test-only synchronous readback, never in the production copy path.
    [command waitUntilCompleted];
    return command.status == MTLCommandBufferStatusCompleted &&
           (*(const uint32_t *)buffer.contents & 0x00ffffffu) == expected;
}

+ (void)pve_testScanoutWithRenderer:(id<CSRenderer>)renderer
                       replacement:(id<CSRenderer>)replacement
                           observe:(void (^)(NSUInteger, void (^)(BOOL)))observe
                        completion:(void (^)(BOOL))completion {
    [CSMain.sharedInstance asyncWith:^{
        if (renderer.device != replacement.device || !renderer.commandQueue ||
            !replacement.commandQueue || renderer.commandQueue == replacement.commandQueue) {
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO); });
            return;
        }
        SpiceSession *session = spice_session_new();
        SpiceChannel *channel = spice_channel_new(session, SPICE_CHANNEL_DISPLAY, 0);
        if (!channel) {
            g_object_unref(session);
            dispatch_async(dispatch_get_main_queue(), ^{ completion(NO); });
            return;
        }
        __block CSDisplay *display = [[CSDisplay alloc] initWithChannel:SPICE_DISPLAY_CHANNEL(channel)];
        // No connection is initiated and no live display receives test pixels.
        display.renderers = @[renderer];
        display->_device = renderer.device;
        NSDictionary *properties = @{
            (__bridge NSString *)kIOSurfaceWidth: @64,
            (__bridge NSString *)kIOSurfaceHeight: @64,
            (__bridge NSString *)kIOSurfaceBytesPerElement: @4,
            (__bridge NSString *)kIOSurfaceBytesPerRow: @256,
            (__bridge NSString *)kIOSurfaceAllocSize: @16384,
            (__bridge NSString *)kIOSurfacePixelFormat: @((uint32_t)0x42475241),
        };
        IOSurfaceRef surface = IOSurfaceCreate((__bridge CFDictionaryRef)properties);
        // Keep an independent owner to emulate the producer reusing its bytes.
        void (^finish)(BOOL) = ^(BOOL ok) {
            // The last GPU completion still owns its source/destination
            // and captures the display. Defer teardown until that worker
            // callback has unwound; keep the session valid during reset.
            [CSMain.sharedInstance asyncWith:^{
                [display resetScanout];
                display.renderers = @[];
                puts("MRV_SCANOUT_CLEANUP_RESET"); fflush(stdout);
                display = nil;
                if (surface) CFRelease(surface);
                puts("MRV_SCANOUT_CLEANUP_SURFACE"); fflush(stdout);
                g_object_unref(session);
                puts("MRV_SCANOUT_CLEANUP_SESSION"); fflush(stdout);
                // Swift's continuation closure is created on MainActor.
                // Never invoke it directly from the GLib worker.
                dispatch_async(dispatch_get_main_queue(), ^{
                    puts("MRV_SCANOUT_COMPLETION_MAIN"); fflush(stdout);
                    completion(ok);
                });
            }];
        };
        if (!surface || !mrv_fill_surface(surface, 0x00ff0000, NO)) {
            finish(NO);
            return;
        }
        display.isGLEnabled = YES;
        CFRetain(surface);
        [display rebuildScanoutTextureWithSurface:surface width:64 height:64];
        display.ready = YES;
        if (!display.glTexture || display.texture) {
            finish(NO);
            return;
        }
        // A small first damage rect must still copy the whole surface.
        [display copyScanoutRect:CGRectMake(24,24,16,16) withCompletion:^{
            id<MTLCommandQueue> queue = renderer.commandQueue;
            if (!CSMain.sharedInstance.isCurrentContextMain ||
                !mrv_scanout_pixel(display.texture, queue, 32,32,0x00ff0000) ||
                !mrv_scanout_pixel(display.texture, queue, 2,2,0x00ff0000)) {
                finish(NO);
                return;
            }
            puts("MRV_SCANOUT_FULL_COPY_OK"); fflush(stdout);
            // Producer can overwrite its IOSurface after the copy fence.
            if (!mrv_fill_surface(surface, 0x0000ff00, NO) ||
                !mrv_scanout_pixel(display.texture, queue, 32,32,0x00ff0000)) {
                finish(NO);
                return;
            }
            puts("MRV_SCANOUT_PRIVATE_COPY_OK"); fflush(stdout);
            [display copyScanoutRect:CGRectMake(24,24,16,16) withCompletion:^{
                if (!mrv_scanout_pixel(display.texture, queue, 32,32,0x0000ff00) ||
                    !mrv_scanout_pixel(display.texture, queue, 2,2,0x00ff0000)) {
                    finish(NO);
                    return;
                }
                puts("MRV_SCANOUT_PARTIAL_COPY_OK"); fflush(stdout);
                // Retain the exact old private texture, as an earlier
                // renderer's in-flight draw would. Switch queue and require
                // a different allocation and a full first copy.
                id<MTLTexture> previous = display.texture;
                [renderer disableRender];
                display.renderers = @[replacement];
                id<MTLCommandQueue> nextQueue = replacement.commandQueue;
                if (!mrv_fill_surface(surface, 0x000000ff, NO)) {
                    finish(NO);
                    return;
                }
                [display copyScanoutRect:CGRectMake(24,24,16,16) withCompletion:^{
                    id<MTLTexture> current = display.texture;
                    if (!current || current == previous || display.shadowQueue != nextQueue ||
                        !mrv_scanout_pixel(current, nextQueue, 32,32,0x000000ff) ||
                        !mrv_scanout_pixel(current, nextQueue, 2,2,0x000000ff) ||
                        !mrv_scanout_pixel(previous, queue, 32,32,0x0000ff00) ||
                        !mrv_scanout_pixel(previous, queue, 2,2,0x00ff0000)) {
                        finish(NO);
                        return;
                    }
                    puts("MRV_SCANOUT_QUEUE_SWITCH_OK"); fflush(stdout);
                    // No renderer: no raw IOSurface may be published and
                    // acknowledgement must not depend on a drawable.
                    [replacement disableRender];
                    display.renderers = @[];
                    __block BOOL skipped = NO;
                    [display copyScanoutRect:CGRectMake(0,0,64,64) withCompletion:^{
                        skipped = YES;
                    }];
                    if (!skipped || display.texture || display.shadowQueue ||
                        !display.shadowNeedsFullCopy) {
                        finish(NO);
                        return;
                    }
                    puts("MRV_SCANOUT_NO_RENDERER_OK"); fflush(stdout);
                    display.renderers = @[renderer];
                    if (!mrv_fill_surface(surface, 0x00ffff00, NO)) {
                        finish(NO);
                        return;
                    }
                    [display copyScanoutRect:CGRectMake(24,24,16,16) withCompletion:^{
                        if (!display.texture || display.texture == previous ||
                            display.texture == current || display.shadowQueue != queue ||
                            !mrv_scanout_pixel(display.texture, queue, 32,32,0x00ffff00) ||
                            !mrv_scanout_pixel(display.texture, queue, 2,2,0x00ffff00) ||
                            !mrv_scanout_pixel(current, nextQueue, 2,2,0x000000ff)) {
                            finish(NO);
                            return;
                        }
                        puts("MRV_SCANOUT_QUEUE_RECOVERY_OK"); fflush(stdout);
                        void (^checkFence)(void) = ^{
                            // Submit a real GPU copy, invalidate its generation
                            // before its worker completion can publish.
                            [display copyScanoutRect:CGRectMake(0,0,64,64) withCompletion:^{
                                if (display.texture || display.presentTexture || display.glTexture) {
                                    finish(NO);
                                    return;
                                }
                                puts("MRV_SCANOUT_STALE_FENCE_OK"); fflush(stdout);
                                CFRetain(surface);
                                [display rebuildScanoutTextureWithSurface:surface width:65 height:64];
                                if (display.glTexture || display.presentTexture) {
                                    finish(NO);
                                    return;
                                }
                                puts("MRV_SCANOUT_BOUNDS_OK"); fflush(stdout);
                                finish(YES);
                            }];
                            [display resetScanout];
                        };
                        if (!observe) {
                            checkFence();
                            return;
                        }
                        // Install a one-shot drawable observer on main before
                        // publishing each private texture. The observer calls
                        // back only after the real renderer's GPU readback.
                        display.visibleArea = CGRectMake(0,0,64,64);
                        display.displaySize = CGSizeMake(64,64);
                        [display rebuildDisplayVertices];
                        void (^present)(NSUInteger, void (^)(BOOL)) = ^(NSUInteger stage, void (^next)(BOOL)) {
                            dispatch_async(dispatch_get_main_queue(), ^{
                                observe(stage, ^(BOOL ok) {
                                    [CSMain.sharedInstance asyncWith:^{ next(ok); }];
                                });
                                [CSMain.sharedInstance asyncWith:^{ [display invalidate]; }];
                            });
                        };
                        present(1, ^(BOOL ok) {
                            if (!ok || !mrv_fill_surface(surface, 0x000000ff, NO)) {
                                finish(NO);
                                return;
                            }
                            puts("MRV_SCANOUT_DRAWABLE_FULL_OK"); fflush(stdout);
                            [display copyScanoutRect:CGRectMake(24,24,16,16) withCompletion:^{
                                // After the copy fence, overwrite all source
                                // bytes before the actual drawable samples it.
                                if (!mrv_scanout_pixel(display.texture, queue, 32,32,0x000000ff) ||
                                    !mrv_scanout_pixel(display.texture, queue, 2,2,0x00ffff00) ||
                                    !mrv_fill_surface(surface, 0x00ff0000, NO)) {
                                    finish(NO);
                                    return;
                                }
                                present(2, ^(BOOL ok) {
                                    if (!ok) {
                                        finish(NO);
                                        return;
                                    }
                                    puts("MRV_SCANOUT_DRAWABLE_PARTIAL_PRIVATE_OK"); fflush(stdout);
                                    // Re-present the same retained private
                                    // texture without any further guest draw.
                                    present(3, ^(BOOL ok) {
                                        if (!ok) {
                                            finish(NO);
                                            return;
                                        }
                                        puts("MRV_SCANOUT_DRAWABLE_REFRESH_OK"); fflush(stdout);
                                        checkFence();
                                    });
                                });
                            }];
                        });
                    }];
                }];
            }];
        }];
    }];
}

#pragma mark - Display events"""),
    ])


def overlay_display_geometry_notifications(checkout: Path) -> None:
    """Forward valid primary-surface geometry even without a fresh monitor event."""
    _replace_once(checkout / "Sources" / "CocoaSpice" / "CSConnection.m", [
        ("""static void cs_main_agent_update(SpiceChannel *main, gpointer data)""",
         """// The primary surface can change after (or without) a monitors notification.
static void cs_display_primary_created(SpiceChannel *channel, gint format,
                                      gint width, gint height, gint stride,
                                      gint shmid, gpointer imgdata, gpointer data)
{
    CSConnection *self = (__bridge CSConnection *)data;
    for (CSChannel *candidate in self.channels) {
        if (candidate.spiceChannel != channel || ![candidate isKindOfClass:CSDisplay.class]) continue;
        CSDisplay *display = (CSDisplay *)candidate;
        // Only update a display already announced by the monitor lifecycle.
        // CSDisplay's regular handler ran before this after-handler.
        CGSize size = display.displaySize;
        if (display.hasInitialConfig && size.width > 0 && size.height > 0) {
            [self.delegate spiceDisplayUpdated:self display:display];
        }
        break;
    }
}

static void cs_main_agent_update(SpiceChannel *main, gpointer data)"""),
        ("""        g_signal_connect_after(channel, "notify::monitors",
                               G_CALLBACK(cs_display_monitors), (__bridge void *)self);""",
         """        g_signal_connect_after(channel, "notify::monitors",
                               G_CALLBACK(cs_display_monitors), (__bridge void *)self);
        g_signal_connect_after(channel, "display-primary-create",
                               G_CALLBACK(cs_display_primary_created), (__bridge void *)self);"""),
        ("""        g_signal_handlers_disconnect_by_func(channel, G_CALLBACK(cs_display_monitors), (__bridge void *)self);""",
         """        g_signal_handlers_disconnect_by_func(channel, G_CALLBACK(cs_display_monitors), (__bridge void *)self);
        g_signal_handlers_disconnect_by_func(channel, G_CALLBACK(cs_display_primary_created), (__bridge void *)self);"""),
        ("""    } else {
        [self.delegate spiceDisplayDestroyed:self display:display];
    }""",
         """    } else {
        display.hasInitialConfig = NO;
        [self.delegate spiceDisplayDestroyed:self display:display];
    }"""),
    ])



def overlay_display_resolution_receipt(checkout: Path) -> None:
    """Report the native queue decision, never a guest-applied acknowledgement."""
    display = checkout / "Sources" / "CocoaSpice"
    header = display / "include" / "CSDisplay.h"
    implementation = display / "CSDisplay.m"
    header_old = "- (void)requestResolution:(CGRect)bounds;"
    header_new = header_old + """
/// Native receipt is a queue result, not a guest acknowledgement (0 queued,
/// 1 missing main channel, 2 disconnected agent, 3 queue rejected).
- (void)mrv_requestResolution:(CGRect)bounds receipt:(nullable void (^)(NSInteger outcome, NSInteger channelID, NSInteger monitorID, BOOL agentConnected, BOOL monitorsCapable))receipt NS_SWIFT_NAME(mrvRequestResolution(_:receipt:));"""
    method_old = """- (void)requestResolution:(CGRect)bounds {
    [CSMain.sharedInstance asyncWith:^{
        SpiceMainChannel *main = self.spiceMain;
        if (!main) return;
        spice_main_channel_update_display_enabled(main, (int)self.monitorID, TRUE, FALSE);
        spice_main_channel_update_display(main,
                                          (int)self.monitorID,
                                          bounds.origin.x,
                                          bounds.origin.y,
                                          bounds.size.width,
                                          bounds.size.height,
                                          TRUE);
        spice_main_channel_send_monitor_config(main);
    }];
}"""
    method_new = """- (void)requestResolution:(CGRect)bounds {
    [self mrv_requestResolution:bounds receipt:nil];
}

- (void)mrv_requestResolution:(CGRect)bounds receipt:(nullable void (^)(NSInteger, NSInteger, NSInteger, BOOL, BOOL))receipt {
    [CSMain.sharedInstance asyncWith:^{
        SpiceMainChannel *main = self.spiceMain;
        NSInteger channelID = self.spiceChannel ? self.channelID : -1;
        NSInteger monitorID = self.spiceChannel ? self.monitorID : -1;
        if (!main) {
            if (receipt) receipt(1, channelID, monitorID, NO, NO);
            return;
        }
        gboolean agentConnected = FALSE;
        g_object_get(main, "agent-connected", &agentConnected, NULL);
        BOOL monitorsCapable = spice_main_channel_agent_test_capability(main, VD_AGENT_CAP_MONITORS_CONFIG);
        // Keep the pinned upstream send sequence unchanged. A true return
        // only reports successful local submission, not the guest outcome.
        spice_main_channel_update_display_enabled(main, (int)self.monitorID, TRUE, FALSE);
        spice_main_channel_update_display(main,
                                          (int)self.monitorID,
                                          bounds.origin.x,
                                          bounds.origin.y,
                                          bounds.size.width,
                                          bounds.size.height,
                                          TRUE);
        gboolean queued = spice_main_channel_send_monitor_config(main);
        NSInteger outcome = queued ? 0 : (agentConnected ? 3 : 2);
        if (receipt) receipt(outcome, channelID, monitorID, agentConnected, monitorsCapable);
    }];
}"""
    include_old = "#import <spice/protocol.h>"
    include_new = include_old + "\n#import <spice/vd_agent.h>"
    header_text = header.read_text()
    impl_text = implementation.read_text()
    if header_new in header_text and method_new in impl_text and include_new in impl_text:
        return
    if (header_text.count(header_old) != 1 or impl_text.count(method_old) != 1
            or impl_text.count(include_old) != 1 or "mrv_requestResolution:" in header_text
            or "mrv_requestResolution:" in impl_text or include_new in impl_text):
        raise SystemExit("unexpected pinned CSDisplay resolution method")
    header.write_text(header_text.replace(header_old, header_new, 1))
    implementation.write_text(impl_text.replace(include_old, include_new, 1).replace(method_old, method_new, 1))


def overlay_file_transfer(checkout: Path) -> None:
    source = checkout / "Sources" / "CocoaSpice"
    header = source / "include" / "CSSession.h"
    _replace_once(header, [
        ("/// Handles data sharing between client and server",
         """/// Cancellable token for an explicit guest file copy.
@interface MRVFileTransfer : NSObject
- (void)cancel;
@end

/// Handles data sharing between client and server"""),
        ("@property (nonatomic) BOOL shareClipboard;",
         """@property (nonatomic) BOOL shareClipboard;
/// The completion result is 0 success, 1 failed, 2 cancelled.
- (nullable MRVFileTransfer *)pve_sendFiles:(NSArray<NSURL *> *)urls
                                  progress:(void (^)(int64_t, int64_t))progress
                                completion:(void (^)(NSInteger))completion
    NS_SWIFT_NAME(pve_sendFiles(_:progress:completion:));"""),
    ])
    impl = source / "CSSession.m"
    _replace_once(impl, [
        ("@implementation CSSession\n", (OVERLAY / "file-transfer.inc").read_text() +
         "\n@implementation CSSession\n" + (OVERLAY / "file-transfer-method.inc").read_text() + "\n"),
    ])


def main() -> None:
    checkout = Path(sys.argv[1]) if len(sys.argv) > 1 else CHECKOUT
    if not (checkout / "Package.swift").exists():
        raise SystemExit(f"CocoaSpice checkout 不存在：{checkout}")
    overlay_gst_ios_init(checkout)
    overlay_csmain(checkout)
    overlay_worker_lifecycle(checkout)
    _replace_once(checkout / "Sources" / "CocoaSpice" / "include" / "CSMain.h", [
        ("- (void)spiceStop;", "- (void)spiceStop;\n"
         "/// Integration-only idle worker lifecycle validation.\n"
         "- (BOOL)mrvVerifyWorkerLifecycle NS_SWIFT_NAME(mrvVerifyWorkerLifecycle());")
    ])
    overlay_package_swift(checkout)
    overlay_display_initial_frame(checkout)
    overlay_renderer_worker_registration(checkout)
    overlay_renderer_protected_category(checkout)
    overlay_metal_renderer_diagnostics(checkout)
    overlay_metal_renderer_complete_pending_draws(
        checkout / "Sources" / "CocoaSpiceRenderer" / "CSMetalRenderer.m"
    )
    overlay_metal_frame_observation(checkout)
    overlay_canvas_gpu_lifetime(checkout)
    overlay_scanout_ownership(checkout)
    overlay_scanout_runtime_probe(checkout)
    overlay_cursor_texture_ownership(checkout)
    overlay_canvas_upload_recovery(checkout)
    overlay_graphics_allocation_budget(checkout)
    overlay_canvas_allocation_retry(checkout)
    overlay_graphics_budget_observation(checkout)
    overlay_metal_pixel_probe(checkout)
    overlay_drawable_demand(checkout)
    overlay_metal_draw_failure_recovery(checkout)
    overlay_metal_publication_mailbox(checkout)
    overlay_metal_presentation_backpressure(checkout)
    overlay_connection_pve_api(checkout)
    overlay_horizontal_scroll_compatibility(checkout)
    overlay_input_release_and_secure_attention(checkout)
    overlay_session_sharing_category(checkout)
    overlay_clipboard_input_guards(checkout)
    overlay_clipboard_request_epochs(checkout)
    overlay_channel_lifetime_guards(checkout)
    overlay_display_resolution_receipt(checkout)
    overlay_connection_lifecycle(checkout)
    overlay_display_geometry_notifications(checkout)
    overlay_file_transfer(checkout)
    print(f"已套用 Homebrew overlay：{checkout}")


if __name__ == "__main__":
    main()
