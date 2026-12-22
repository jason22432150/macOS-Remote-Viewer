import AppKit
import CoreGraphics
import Foundation

// Isolated macOS CI only. Use LaunchServices' document-open API, not direct calls to
// AppDelegate or Accessibility/AppleScript. Synthetic invalid files cannot dial a host.
@main struct FinderDocumentOpenSmoke {
    enum Failure: Error { case unsafeTarget, timedOut(String), differentWindow }
    @MainActor static func main() async throws {
        guard ProcessInfo.processInfo.environment["GITHUB_ACTIONS"] == "true",
              CommandLine.arguments.count == 2 else { throw Failure.unsafeTarget }
        let app = URL(fileURLWithPath:CommandLine.arguments[1]).standardizedFileURL
        guard let bundle=Bundle(url:app), let id=bundle.bundleIdentifier,
              NSRunningApplication.runningApplications(withBundleIdentifier:id).isEmpty else { throw Failure.unsafeTarget }
        let root=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at:root,withIntermediateDirectories:false)
        defer { try? FileManager.default.removeItem(at:root) }
        func send(_ label:String) async throws -> NSRunningApplication {
            let url=root.appendingPathComponent(label+".vv")
            try Data("[virt-viewer]\ntype=unsupported-fixture\n".utf8).write(to:url)
            let config=NSWorkspace.OpenConfiguration()
            config.activates=true; config.createsNewApplicationInstance=false
            let launched=try await NSWorkspace.shared.open([url],withApplicationAt:app,configuration:config)
            guard launched.bundleURL?.resolvingSymlinksInPath().path == app.resolvingSymlinksInPath().path else { throw Failure.unsafeTarget }
            return launched
        }
        func windows(_ pid:pid_t) -> Set<Int> {
            let rows=CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements],kCGNullWindowID) as? [[String:Any]] ?? []
            return Set(rows.compactMap { row in
                guard row[kCGWindowOwnerPID as String] as? Int == Int(pid),
                      row[kCGWindowLayer as String] as? Int == 0,
                      let bounds=row[kCGWindowBounds as String] as? [String:Any],
                      (bounds["Width"] as? NSNumber)?.intValue ?? 0 >= 320,
                      (bounds["Height"] as? NSNumber)?.intValue ?? 0 >= 160 else { return nil }
                return row[kCGWindowNumber as String] as? Int
            })
        }
        func awaitState(_ label:String,_ condition:() -> Bool) async throws {
            let until=ContinuousClock.now + .seconds(15)
            while !condition() {
                guard ContinuousClock.now < until else { throw Failure.timedOut(label) }
                try await Task.sleep(for:.milliseconds(100))
            }
        }
        let instance=try await send("cold")
        defer { _ = instance.terminate() }
        let pid=instance.processIdentifier
        try await awaitState("cold open did not foreground a workspace") {
            NSWorkspace.shared.frontmostApplication?.processIdentifier == pid && !windows(pid).isEmpty
        }
        let original=windows(pid)
        guard instance.hide() else { throw Failure.timedOut("could not hide test app") }
        try await awaitState("hide"){instance.isHidden && windows(pid).isEmpty}
        let warm=try await send("warm")
        guard warm.processIdentifier == pid else { throw Failure.differentWindow }
        try await awaitState("warm open did not reveal existing workspace") {
            !instance.isHidden && NSWorkspace.shared.frontmostApplication?.processIdentifier == pid &&
                !windows(pid).isDisjoint(with:original)
        }
        print("MRV_LAUNCHSERVICES_DOCUMENT_OPEN_OK cold=1 hidden-warm=1 reused-window=1")
    }
}
