import AppKit
import Observation
import SwiftUI

/// A job belongs to a session, not the visibility of its window. Never start a
/// guest check or installation from window lifecycle or presentation callbacks.
@MainActor @Observable
final class RepairJob {
    enum Phase { case connecting, checking, installing }
    var phase: Phase?
    var notice = ""
    var secret = ""
    var confirming = false
    var permit: UUID?
    private(set) var authorityEpoch = UUID()
    func invalidateAuthority() {
        authorityEpoch = UUID()
        permit = nil
        confirming = false
        if phase == .checking { task?.cancel() }
        // An installer already submitted cannot be rolled back. Let its status
        // finish; rechecks before any not-yet-submitted write fail on epoch.
    }
    var task: Task<Void, Never>?
    func start(_ phase: Phase, operation: @escaping @MainActor () async -> Void) {
        guard self.phase == nil else { return }
        self.phase = phase
        notice = ""
        task = Task { [weak self] in
            await operation()
            self?.phase = nil
            self?.task = nil
        }
    }
}

/// Independent, normal-level utility. orderFront intentionally does not make it
/// key. Clicking an editable control can take focus; the canvas's existing
/// mouseDown restores its own first responder on the next click in the viewer.
@MainActor
final class RepairUtility: NSObject, NSWindowDelegate {
    let job = RepairJob()
    let window: NSPanel
    let generation: UUID?
    init(panel: QXLPanel, model: AppModel, owner: NSWindow?) {
        window = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 450, height: 530),
                         styleMask: [.titled, .closable, .miniaturizable, .resizable, .utilityWindow],
                         backing: .buffered, defer: false)
        generation = panel.binding?.generation
        super.init()
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.becomesKeyOnlyIfNeeded = true
        window.isFloatingPanel = false
        window.level = .normal
        window.collectionBehavior = [.fullScreenAuxiliary, .moveToActiveSpace]
        window.title = model.settings.language == .zhHant ? "遠端顯示修復" : "Remote Display Repair"
        window.contentMinSize = NSSize(width: 360, height: 320)
        window.contentView = NSHostingView(rootView: QXLInstallSheet(panel: panel, utility: self)
            .environment(model))
        if let owner {
            let screen = owner.screen?.visibleFrame ?? owner.frame
            var frame = window.frame
            frame.size.width = min(frame.width, screen.width)
            frame.size.height = min(frame.height, screen.height)
            let right = owner.frame.maxX + 8
            let left = owner.frame.minX - frame.width - 8
            let preferred = right + frame.width <= screen.maxX ? right :
                (left >= screen.minX ? left : screen.maxX - frame.width)
            frame.origin.x = max(screen.minX, min(preferred, screen.maxX - frame.width))
            frame.origin.y = max(screen.minY, min(owner.frame.maxY, screen.maxY) - frame.height)
            window.setFrame(frame, display: false)
        } else { window.cascadeTopLeft(from: NSPoint(x: 32, y: (NSScreen.main?.visibleFrame.maxY ?? 600) - 32)) }
    }
    func show() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.orderFront(nil)
    }
    /// Red close/Hide is not Cancel. Keep the hosting tree and operation alive.
    func hide() {
        job.secret = ""
        job.confirming = false
        window.orderOut(nil)
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        hide()
        return false
    }
    /// Closing the owning session stops local work; it cannot roll back an
    /// installation already accepted by the guest.
    func dispose() {
        job.invalidateAuthority()
        job.task?.cancel()
        hide()
        window.contentView = nil
        window.delegate = nil
        window.close()
    }
}
