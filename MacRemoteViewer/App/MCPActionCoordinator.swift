import AppKit
import Foundation
import Observation

/// App-owned approval UI and the only bridge from a typed request to a session.
/// The stdio process cannot create an approval or choose a connection file.
@MainActor
@Observable
final class MCPActionCoordinator {
    private weak var model: AppModel?
    private(set) var isEnabled = false
    private(set) var failedToStart = false
    @ObservationIgnored private var listener: MCPActionSocket?
    @ObservationIgnored private var gate = MCPActionGate()
    @ObservationIgnored private var prompt: Prompt?
    @ObservationIgnored private var reconnectPanel: NSOpenPanel?
    @ObservationIgnored private weak var reconnectHost: NSWindow?
    @ObservationIgnored private var windowObservers: [NSObjectProtocol] = []

    private struct ResolutionChange {
        let preference: GuestResolutionPreference
        let frame: RemoteFrame
    }

    private struct Prompt {
        let approval: MCPActionApproval
        let lease: MCPActionLease
        let alert: NSAlert
        let host: NSWindow
        let timeout: Task<Void, Never>
        let resolution: ResolutionChange?
    }

    init(model: AppModel) { self.model = model }

    func setEnabled(_ enabled: Bool) {
        if !enabled {
            disable()
            model?.publishMCPSnapshot()
            return
        }
        guard model?.mcpDiagnosticsRunning == true, NSApp.isActive, listener == nil else { return }
        listener = try? MCPActionSocket { [weak self] request, lease in
            Task { @MainActor [weak self] in
                guard let self else { lease.respond(.init(code: .operationsUnavailable)); return }
                self.receive(request, lease: lease)
            }
        }
        isEnabled = listener != nil
        failedToStart = !isEnabled
        if isEnabled { watchWindowChanges() }
        model?.publishMCPSnapshot()
    }

    func disable() {
        isEnabled = false
        failedToStart = false
        contextWillChange()
        listener?.stop()
        listener = nil
        windowObservers.forEach { NotificationCenter.default.removeObserver($0) }
        windowObservers.removeAll()
    }

    func contextWillChange() {
        revokePrompt(.cancelled)
        if let panel = reconnectPanel {
            reconnectPanel = nil
            reconnectHost = nil
            panel.cancel(nil)
        }
    }

    func reviewCurrentContext() {
        // Validation again at commit is synchronous. This check also removes
        // stale UI promptly when a remote connection closes on its own.
        if let prompt, context(for: prompt.host, owning: prompt.alert.window) != prompt.approval.context {
            revokePrompt(.staleTarget)
        }
    }

    private var foregroundWorkspace: NSWindow? {
        guard let window = NSApp.keyWindow, hasFocus(window) else { return nil }
        return window
    }

    private func hasFocus(_ host: NSWindow, owning sheet: NSWindow? = nil) -> Bool {
        guard NSApp.isActive, host.isVisible, !host.isMiniaturized,
              AppWindowPresenter.isWorkspaceWindow(host), let key = NSApp.keyWindow else { return false }
        return key === host || (key === sheet && key.sheetParent === host)
    }

    private func context(for host: NSWindow?, owning sheet: NSWindow? = nil) -> MCPActionContext {
        let observation = model?.session?.mcpObservation
        return .init(enabled: isEnabled && model?.mcpDiagnosticsRunning == true,
                     foreground: host.map { hasFocus($0, owning: sheet) } ?? false,
                     selectedID: observation?.id, phase: observation?.phase)
    }

    private func watchWindowChanges() {
        let center = NotificationCenter.default
        windowObservers.append(center.addObserver(forName: NSWindow.didBecomeKeyNotification,
                                                  object: nil, queue: .main) { [weak self] event in
            // AppKit sends this on the main queue. Only the sendable identity,
            // never the Notification or any window state, crosses isolation.
            guard let object = event.object else { return }
            let identity = ObjectIdentifier(object as AnyObject)
            MainActor.assumeIsolated {
                guard let self else { return }
                if let prompt = self.prompt, identity != ObjectIdentifier(prompt.host),
                   identity != ObjectIdentifier(prompt.alert.window) {
                    self.revokePrompt(.notForeground)
                }
                if let panel = self.reconnectPanel, identity != ObjectIdentifier(panel),
                   identity != self.reconnectHost.map(ObjectIdentifier.init) {
                    self.contextWillChange()
                }
            }
        })
        windowObservers.append(center.addObserver(forName: NSWindow.willCloseNotification,
                                                  object: nil, queue: .main) { [weak self] event in
            guard let object = event.object else { return }
            let identity = ObjectIdentifier(object as AnyObject)
            MainActor.assumeIsolated {
                guard let self else { return }
                if identity == self.prompt.map({ ObjectIdentifier($0.host) })
                    || identity == self.reconnectHost.map(ObjectIdentifier.init) { self.contextWillChange() }
            }
        })
    }

    private func receive(_ request: MCPActionRequest, lease: MCPActionLease) {
        guard lease.useIfLive({}) else { return }
        if reconnectPanel != nil { lease.respond(.init(code: .busy)); return }
        let host = foregroundWorkspace
        switch gate.begin(request, in: context(for: host), now: MCPDiagnosticsSnapshot.now) {
        case .deny(let reason): lease.respond(.init(code: reason))
        case .direct:
            guard let host else { lease.respond(.init(code: .notForeground)); return }
            execute(request, resolution: nil, host: host, lease: lease)
        case .confirm(let approval):
            guard let host else {
                gate.cancel()
                lease.respond(.init(code: .notForeground))
                return
            }
            askLocally(approval, host: host, lease: lease)
        }
    }

    private func askLocally(_ approval: MCPActionApproval, host: NSWindow, lease: MCPActionLease) {
        guard prompt == nil, let model, let controller = model.session, hasFocus(host),
              host.attachedSheet == nil,
              let index = model.sessions.firstIndex(where: { $0 === controller }) else {
            gate.cancel()
            lease.respond(.init(code: .busy))
            return
        }
        var resolution: ResolutionChange?
        if approval.request.kind == .setResolution {
            let preference: GuestResolutionPreference
            if approval.request.mode == .matchWindow {
                preference = .matchWindow
            } else if let width = approval.request.width, let height = approval.request.height {
                preference = .preset(.init(width: width, height: height))
            } else {
                gate.cancel()
                lease.respond(.init(code: .invalidRequest))
                return
            }
            guard controller.agent.isConnected, controller.agent.supportsMonitorsConfig else {
                gate.cancel(); lease.respond(.init(code: .agentUnavailable)); return
            }
            guard controller.displaySize != nil, let frame = controller.mcpTarget(for: preference) else {
                gate.cancel(); lease.respond(.init(code: .noTarget)); return
            }
            resolution = .init(preference: preference, frame: frame)
        }
        let alert = Self.makeAlert(approval.request, tab: index + 1, size: resolution?.frame,
                                   language: model.settings.language)
        let token = approval.token
        let timeout = Task { @MainActor [weak self] in
            let now = MCPDiagnosticsSnapshot.now
            let remaining = approval.expiresAt > now ? approval.expiresAt - now : 0
            do { try await Task.sleep(for: .milliseconds(remaining)) } catch { return }
            guard self?.prompt?.approval.token == token else { return }
            self?.revokePrompt(.expired)
        }
        prompt = .init(approval: approval, lease: lease, alert: alert, host: host, timeout: timeout, resolution: resolution)
        alert.beginSheetModal(for: host) { [weak self] answer in
            Task { @MainActor [weak self] in self?.finish(token: token, approved: answer == .alertSecondButtonReturn) }
        }
        lease.onRevoked { [weak self] in
            Task { @MainActor [weak self] in
                guard self?.prompt?.approval.token == token else { return }
                self?.revokePrompt(.cancelled)
            }
        }
    }

    private func finish(token: UUID, approved: Bool) {
        guard let prompt, prompt.approval.token == token else { return }
        self.prompt = nil
        prompt.timeout.cancel()
        switch gate.finish(token: token, approved: approved, in: context(for: prompt.host, owning: prompt.alert.window), now: MCPDiagnosticsSnapshot.now) {
        case .deny(let reason): prompt.lease.respond(.init(code: reason))
        case .execute(let request):
            execute(request, resolution: prompt.resolution, host: prompt.host, owning: prompt.alert.window, lease: prompt.lease)
        }
    }

    private func revokePrompt(_ code: MCPActionCode) {
        gate.cancel()
        guard let prompt else { return }
        self.prompt = nil
        prompt.timeout.cancel()
        prompt.alert.window.sheetParent?.endSheet(prompt.alert.window, returnCode: .alertFirstButtonReturn)
        prompt.lease.respond(.init(code: code))
    }

    private func execute(_ request: MCPActionRequest, resolution: ResolutionChange?, host: NSWindow,
                         owning sheet: NSWindow? = nil, lease: MCPActionLease) {
        var outcome = MCPActionOutcome(code: .cancelled)
        guard lease.useIfLive({
            guard hasFocus(host, owning: sheet) else { outcome = .init(code: .notForeground); return }
            guard isEnabled, let model, let controller = model.session,
                  controller.mcpObservation.id == request.sessionID else {
                outcome = .init(code: .staleTarget); return
            }
            if request.kind == .reconnect {
                guard controller.mcpObservation.phase == .disconnected || controller.mcpObservation.phase == .failed else {
                    outcome = .init(code: .staleTarget); return
                }
            } else {
                guard controller.state == .connected else { outcome = .init(code: .staleTarget); return }
            }
            switch request.kind {
            case .retryResolution: outcome = controller.mcpRetryResolution()
            case .setResolution:
                guard let resolution else { outcome = .init(code: .staleApproval); return }
                outcome = controller.mcpSetResolution(resolution.preference, expected: resolution.frame)
            case .releaseInput:
                guard let canvas = activeCanvas(for: controller, in: host) else { outcome = .init(code: .canvasUnavailable); return }
                canvas.releaseCapture()
                outcome = .init(code: .released)
            case .disconnect:
                activeCanvas(for: controller, in: host)?.releaseCapture()
                controller.cancel()
                outcome = .init(code: .disconnected)
            case .reconnect: outcome = .init(code: openFreshPicker(for: request.sessionID, in: host))
            }
        }) else { return }
        lease.respond(outcome)
        model?.publishMCPSnapshot()
    }

    private func activeCanvas(for controller: SessionController, in host: NSWindow) -> RemoteCanvasView? {
        func find(_ view: NSView?) -> RemoteCanvasView? {
            guard let view, !view.isHidden else { return nil }
            if let canvas = view as? RemoteCanvasView,
               canvas.isActive, canvas.controller === controller { return canvas }
            for child in view.subviews {
                if let canvas = find(child) { return canvas }
            }
            return nil
        }
        return find(host.contentView)
    }

    private func openFreshPicker(for sessionID: UUID, in host: NSWindow) -> MCPActionCode {
        guard reconnectPanel == nil, host.attachedSheet == nil else { return .busy }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [.virtViewer]
        panel.message = L10n.string(.chooseRecoveryVVMessage, language: model?.settings.language ?? .zhHant)
        reconnectPanel = panel
        reconnectHost = host
        panel.beginSheetModal(for: host) { [weak self, weak panel] result in
            Task { @MainActor [weak self, weak panel] in
                guard let self, let panel, self.reconnectPanel === panel else { return }
                let host = self.reconnectHost
                self.reconnectPanel = nil
                self.reconnectHost = nil
                guard result == .OK, self.isEnabled, let host, self.hasFocus(host, owning: panel), let model = self.model,
                      let target = model.session?.mcpObservation, target.id == sessionID,
                      target.phase == .failed || target.phase == .disconnected,
                      let url = panel.url, url.pathExtension.lowercased() == "vv" else { return }
                // Only the user's explicit picker selection can originate this.
                model.open(urls: [url])
            }
        }
        return .pickerOpened
    }

    static func makeAlert(_ request: MCPActionRequest, tab: Int, size: RemoteFrame?, language: AppLanguage) -> NSAlert {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = L10n.string(.mcpApproveTitle, language: language)
        let target = L10n.string(.mcpApproveTarget, language: language, String(tab), String(request.sessionID.uuidString.prefix(8)))
        let detail: String
        switch request.kind {
        case .setResolution:
            let size = size.map { "\($0.width)×\($0.height)" } ?? "—"
            detail = L10n.string(request.mode == .matchWindow ? .mcpApproveMatch : .mcpApproveFixed,
                                 language: language, size)
        case .disconnect: detail = L10n.string(.mcpApproveDisconnect, language: language)
        case .reconnect: detail = L10n.string(.mcpApproveReconnect, language: language)
        default: detail = ""
        }
        alert.informativeText = target + "\n" + detail
        alert.addButton(withTitle: L10n.string(.mcpApproveCancel, language: language)).keyEquivalent = "\r"
        alert.addButton(withTitle: L10n.string(.mcpApproveAllow, language: language)).keyEquivalent = ""
        return alert
    }
}
