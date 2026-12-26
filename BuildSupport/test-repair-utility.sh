#!/usr/bin/env bash
# Native AppKit smoke test for the actual RepairUtility and RepairJob source.
# Uses only local synthetic windows, synthetic events and a stub SwiftUI view.
# Run on a macOS GUI runner, NOT on a user's interactive desktop.
set -euo pipefail

if [[ "$(uname -s)" != Darwin ]]; then
    echo "SKIP: AppKit repair utility requires a macOS window server."
    exit 77
fi

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
cat > "$scratch/RepairUtilitySmoke.swift" <<'SWIFT'
import Foundation
import AppKit
import Observation
import SwiftUI

// Stub only collaborators of RepairUtility. The tested window and job classes
// come directly from the application source, not a reconstructed copy.
enum Language { case zhHant, english }
struct Settings {
    let language: Language = .zhHant
}
@MainActor @Observable final class AppModel {
    let settings = Settings()
}
struct StubBinding {
    let generation = UUID()
}
struct QXLPanel {
    let binding: StubBinding? = StubBinding()
}
struct QXLInstallSheet: View {
    let panel: QXLPanel
    let utility: RepairUtility
    var body: some View { TextField("Synthetic input", text: .constant("")) }
}

@MainActor final class FixtureCanvas: NSView {
    var charactersReceived: [String] = []
    var clicksReceived = 0
    override var acceptsFirstResponder: Bool { true }
    override func keyDown(with event: NSEvent) {
        if let chars = event.characters { charactersReceived.append(chars) }
    }
    override func mouseDown(with event: NSEvent) {
        clicksReceived += 1
        window?.makeFirstResponder(self)
    }
}

@main @MainActor struct RepairUtilitySmoke {
    private static func check(_ ok: @autoclosure () -> Bool, _ message: String) {
        guard ok() else {
            FileHandle.standardError.write(Data(("FAIL: " + message + "\n").utf8))
            exit(1)
        }
        print("PASS: " + message)
    }

    private static func sendInput(_ window: NSWindow, _ canvas: FixtureCanvas, _ chars: String) {
        let center = CGPoint(x: canvas.bounds.midX, y: canvas.bounds.midY)
        guard let click = NSEvent.mouseEvent(
            with: .leftMouseDown,
            location: canvas.convert(center, to: nil),
            modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.windowNumber,
            context: nil,
            eventNumber: 1,
            clickCount: 1,
            pressure: 1
        ), let release = NSEvent.mouseEvent(
            with: .leftMouseUp,
            location: canvas.convert(center, to: nil),
            modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.windowNumber,
            context: nil,
            eventNumber: 2,
            clickCount: 1,
            pressure: 0
        ), let key = NSEvent.keyEvent(
            with: .keyDown,
            location: .zero,
            modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.windowNumber,
            context: nil,
            characters: chars,
            charactersIgnoringModifiers: chars,
            isARepeat: false,
            keyCode: 0
        ) else {
            check(false, "synthetic input events created")
            return
        }

        let oldClicks = canvas.clicksReceived
        NSApp.sendEvent(click)
        NSApp.sendEvent(release)
        NSApp.sendEvent(key)
        check(canvas.clicksReceived == oldClicks + 1, "workspace pointer event delivered")
        check(canvas.charactersReceived.last == chars, "workspace key event delivered: " + chars)
        check(window.firstResponder === canvas, "canvas remains first responder")
    }

    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        DispatchQueue.main.async {
            Task { @MainActor in
                await exercise(app)
                exit(0)
            }
        }
        app.run()
    }

    private static func exercise(_ app: NSApplication) async {
        let remote = NSWindow(contentRect: NSRect(x: 32, y: 64, width: 400, height: 300),
                              styleMask: [.titled, .closable, .resizable],
                              backing: .buffered, defer: false)
        remote.isReleasedWhenClosed = false
        remote.title = "Synthetic remote canvas"
        let canvas = FixtureCanvas(frame: remote.contentRect(forFrameRect: remote.frame))
        remote.contentView = canvas
        app.activate(ignoringOtherApps: true)
        remote.makeKeyAndOrderFront(nil)
        check(remote.makeFirstResponder(canvas), "fixture canvas accepts keyboard focus")
        for _ in 0..<40 {
            if app.keyWindow === remote { break }
            try? await Task.sleep(for: .milliseconds(50))
        }
        check(app.keyWindow === remote, "fixture workspace is key before opening repair")
        check(app.modalWindow == nil, "no AppKit modal session before opening repair")

        let model = AppModel()
        let panelA = QXLPanel()
        let a = RepairUtility(panel: panelA, model: model, owner: remote)
        a.show()
        check(a.window.isVisible, "repair utility shown")
        check(a.window.parent == nil && remote.attachedSheet == nil, "not attached to workspace")
        check(app.modalWindow == nil, "repair utility does not enter a modal session")
        check(app.keyWindow === remote && remote.firstResponder === canvas,
              "opening repair does not steal workspace keyboard focus")

        sendInput(remote, canvas, "a")

        var operationCount = 0
        var pending: CheckedContinuation<Void, Never>?
        a.job.start(.checking) {
            operationCount += 1
            await withCheckedContinuation { pending = $0 }
            a.job.notice = "synthetic check finished"
        }
        for _ in 0..<40 {
            if pending != nil { break }
            try? await Task.sleep(for: .milliseconds(50))
        }
        check(pending != nil, "synthetic repair check actually started")
        check(a.job.phase == .checking && operationCount == 1, "job reports real check phase")
        a.job.start(.installing) { operationCount += 100 }
        check(operationCount == 1, "cannot start second operation while check is pending")

        a.window.performClose(nil)
        check(!a.window.isVisible, "native red close hides utility")
        check(a.job.phase == .checking && a.job.task != nil, "close preserves pending repair operation")
        check(a.job.task?.isCancelled == false, "close does not cancel the operation")
        check(app.keyWindow === remote && remote.firstResponder === canvas, "close preserves remote input focus")
        sendInput(remote, canvas, "b")

        a.show()
        check(a.window.isVisible && a.job.phase == .checking, "reopening restores the same check")
        check(app.keyWindow === remote && remote.firstResponder === canvas, "reopening preserves remote input focus")
        pending?.resume()
        pending = nil
        for _ in 0..<40 {
            if a.job.phase == nil { break }
            try? await Task.sleep(for: .milliseconds(50))
        }
        check(a.job.phase == nil && a.job.task == nil, "job exits its running phase")
        check(a.job.notice == "synthetic check finished", "completion notice survives hiding")
        check(operationCount == 1, "no additional guest operation submitted")

        let panelB = QXLPanel()
        let b = RepairUtility(panel: panelB, model: model, owner: remote)
        b.show()
        check(a !== b && a.window !== b.window && a.job !== b.job, "each utility has a separate job and window")
        check(a.generation == panelA.binding?.generation && b.generation == panelB.binding?.generation
              && a.generation != b.generation, "utility identities are independent")
        a.dispose()
        check(!a.window.isVisible && a.window.contentView == nil && a.window.delegate == nil, "closing session releases repair view")
        check(b.window.isVisible, "disposing one utility leaves the other visible")
        b.dispose()
        check(!b.window.isVisible && b.window.contentView == nil, "second repair utility cleaned up")
        remote.close()
        print("AppKit repair utility smoke: PASS")
    }
}
SWIFT
swiftc -parse-as-library -swift-version 6 -framework AppKit -framework SwiftUI \
    "$root/MacRemoteViewer/App/RepairUtility.swift" "$scratch/RepairUtilitySmoke.swift" \
    -o "$scratch/repair-utility-smoke"
"$scratch/repair-utility-smoke"
