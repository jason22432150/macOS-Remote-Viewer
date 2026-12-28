import AppKit
import SwiftUI

struct RemoteSessionView: View {
    @Environment(AppModel.self) private var model
    var controller: SessionController
    @State private var router = InputRouter()
    var isActive: Bool = true

    private var language: AppLanguage { model.settings.language }

    var body: some View {
        ZStack {
            RemoteDisplayView(
                controller: controller,
                router: router,
                displaySize: controller.displaySize,
                isActive: isActive,
                useNativeDisplayPixels: model.settings.preferences.useNativeDisplayPixels,
                showLocalCursor: model.settings.preferences.showLocalCursor,
                relativeMouseRequested: controller.relativeMouseRequested,
                sessionConnected: controller.state == .connected
            )
            .background(Color.black)
            if isActive && showsOverlay {
                overlay
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.black)
        .onAppear { syncMouseInput() }
        .onChange(of: model.settings.preferences) { _, _ in syncMouseInput() }
    }

    private func syncMouseInput() {
        let preferences = model.settings.preferences
        if router.keyboardMode != preferences.guestKeyboardMode {
            for key in router.releaseAll() { controller.sendKey(key) }
            router.keyboardMode = preferences.guestKeyboardMode
        }
        router.invertScrollWheel = preferences.invertScrollWheel
        router.horizontalScrollCompatibility = preferences.horizontalScrollCompatibility
        router.mouseWheelSensitivity = preferences.mouseWheelSensitivity
        router.trackpadScrollSensitivity = preferences.trackpadScrollSensitivity
        router.sideButton4 = preferences.sideButton4
        router.sideButton5 = preferences.sideButton5
    }

    private var showsOverlay: Bool {
        switch controller.state {
        case .connected:
            return false
        default:
            return true
        }
    }

    private var overlay: some View {
        VStack(spacing: 12) {
            switch controller.state {
            case .connecting:
                ProgressView()
                Text(L10n.string(.connectingEllipsis, language: language))
            case .failed(let error):
                Image(systemName: "exclamationmark.triangle")
                    .font(.largeTitle)
                Text(error.userMessage(language: language))
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 420)
                recoveryControls
                Button(L10n.string(.back, language: language)) { model.closeSession(controller.sessionID) }
            case .disconnecting, .disconnected:
                Text(L10n.string(controller.state == .disconnecting ? .statusDisconnecting : .disconnected,
                                 language: language))
                recoveryControls
                Button(L10n.string(.back, language: language)) { model.closeSession(controller.sessionID) }
            default:
                EmptyView()
            }
        }
        .padding(24)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12))
    }

    @ViewBuilder
    private var recoveryControls: some View {
        if controller.state.canOpenFreshConnectionFile {
            Text(L10n.string(.freshConnectionHint, language: language))
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 420)
            Button(L10n.string(.openNewVV, language: language)) {
                model.chooseRecoveryFile()
            }
        }
    }

}

/// The selected session owns the only toolbar, outside the stacked canvases.
struct SessionToolbarView: View {
    @Environment(AppModel.self) private var model
    var controller: SessionController
    private var language: AppLanguage { model.settings.language }

    var body: some View {
        toolbar
            .navigationTitle(controller.profile?.title ?? "SPICE")
            .background(.bar)
    }

    private var mouseReleaseInstructions: String? {
        guard let profile = controller.profile else { return nil }
        return L10n.mouseReleaseInstructions(profile.releaseCursor, fullscreen: profile.toggleFullscreen,
                                             language: language)
    }

    private var toolbar: some View {
        HStack {
            Button(L10n.string(.close, language: language)) { model.closeSession(controller.sessionID) }
            if controller.state == .connected, let instructions = mouseReleaseInstructions {
                Label(instructions, systemImage: "keyboard")
                    .font(.caption)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .help(instructions)
                    .accessibilityLabel(Text(instructions))
                    // Give up hint width before compressing the session controls.
                    .layoutPriority(-1)
            } else {
                Spacer()
            }
            let repairTitle = language == .zhHant ? "遠端顯示修復" : "Remote Display Repair"
            Button {
                model.showRepair(for: controller.sessionID)
            } label: {
                if let job = model.repairUtilities[controller.sessionID]?.job, job.phase != nil {
                    Label(language == .zhHant ? "修復處理中…" : "Repair in progress…", systemImage: "clock")
                } else {
                    Image(systemName: "wrench.and.screwdriver")
                }
            }
            .help(repairTitle)
            .accessibilityLabel(Text(repairTitle))
            Button(L10n.string(.ctrlAltDel, language: language)) { controller.sendSecureAttention() }
                .disabled(controller.state != .connected)
            Button(L10n.string(controller.relativeMouseRequested ? .relativeMouseOff : .relativeMouseOn, language: language)) {
                controller.setRelativeMouseMode(!controller.relativeMouseRequested)
            }
            .disabled(controller.state != .connected)
            .help([L10n.string(.relativeMouseHelp, language: language), mouseReleaseInstructions]
                .compactMap { $0 }.joined(separator: "\n"))
            Button(L10n.string(.fullscreen, language: language)) { NSApp.keyWindow?.toggleFullScreen(nil) }
        }
        .padding(8)
    }

}

/// A single status bar outside the ZStack. On narrow widths the natural
/// single-line layout gives way to separate rows rather than overlapping text.
struct SessionStatusBar: View {
    @State private var showingResolution = false
    @Environment(AppModel.self) private var model
    var controller: SessionController
    var transferAccessory: AnyView? = nil
    private var language: AppLanguage { model.settings.language }

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) {
                    identity
                    metrics
                    warning
                }
                .fixedSize(horizontal: true, vertical: false)
                VStack(alignment: .leading, spacing: 3) {
                    identity
                    metrics
                    warning
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let transferAccessory {
                // Fixed from idle through completion; no state-driven reflow.
                transferAccessory.frame(width: 230, height: 24)
            }
        }
        .font(.caption)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(.bar)
        .background {
            // Only synthetic integration probes install this noninteractive marker.
            if ProcessInfo.processInfo.environment["MRV_ENABLE_INTEGRATION_PROBES"] == "1" {
                SessionStatusBarProbe(sessionID: controller.sessionID)
            }
        }
    }

    private var identity: some View {
        HStack(spacing: 6) {
            Text(statusText)
                .fixedSize(horizontal: true, vertical: false)
            if let remoteIP = SessionStatusText.remoteIP(fromPresentation: controller.profile, language: language) {
                Text("·")
                    .foregroundStyle(.secondary)
                Text(remoteIP)
                    .monospaced()
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(remoteIP)
                    .textSelection(.enabled)
            }
        }
    }

    private var metrics: some View {
        HStack(spacing: 8) {
            if let names = controller.profile?.unknownFieldNames, !names.isEmpty {
                Text(L10n.string(.ignoredFieldCount, language: language, String(names.count)))
                    .foregroundStyle(.secondary)
            }
            if let milliseconds = controller.firstFrameMilliseconds {
                Text("\(L10n.string(.firstFrame, language: language)): \(milliseconds) ms")
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
            } else if controller.firstFrameDelayed {
                Text(L10n.string(.firstFrameDelayed, language: language)).foregroundStyle(.orange)
            } else if controller.state == .connected {
                Text(L10n.string(.waitingFirstFrame, language: language)).foregroundStyle(.secondary)
            }
            if controller.state == .connected {
                Button {
                    showingResolution.toggle()
                } label: {
                    Label(sizeText(controller.displaySize), systemImage: "info.circle")
                        .monospacedDigit()
                }
                .buttonStyle(.borderless)
                .help(L10n.string(.resolutionDetails, language: language))
                .accessibilityLabel(Text(L10n.string(.resolutionDetails, language: language)))
                .popover(isPresented: $showingResolution) {
                    TimelineView(.periodic(from: .now, by: 1)) { _ in
                        VStack(alignment: .leading, spacing: 6) {
                            Text(L10n.string(.resolutionDetails, language: language)).font(.headline)
                            Text(L10n.string(.resolutionRequest, language: language) + ": " + sizeText(controller.lastSentResolution))
                            Text(L10n.string(.resolutionActual, language: language) + ": " + sizeText(controller.displaySize))
                            if let delivery = controller.resolutionDelivery {
                                Text(L10n.string(.resolutionDelivery, language: language) + ": " + deliveryText(delivery))
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            Text(L10n.string(!controller.agent.isConnected ? .agentDisconnected :
                                (controller.agent.supportsMonitorsConfig ? .agentSupportsMonitors : .agentNoMonitors), language: language))
                        }.padding()
                    }
                }
            }
        }
    }

    private func deliveryText(_ delivery: ResolutionDeliveryReport) -> String {
        let key: L10nKey
        switch delivery.stage {
        case .requested: key = .resolutionLocalOnly
        case .waitingDisplay: key = .resolutionWaitingDisplay
        case .queued: key = .resolutionQueued
        case .guestReportedTarget: key = .resolutionGuestReportedTarget
        case .rejected:
            switch delivery.receipt?.rejection {
            case .missingMainChannel: key = .resolutionMissingMain
            case .agentDisconnected: key = .resolutionAgentAtDispatchDisconnected
            case .queueRejected: key = .resolutionQueueRejected
            case nil: key = .resolutionLocalRejected
            }
        }
        return L10n.string(key, language: language)
    }

    private func sizeText(_ frame: RemoteFrame?) -> String {
        frame.map { "\($0.width)×\($0.height)" } ?? "—"
    }

    @ViewBuilder
    private var warning: some View {
        if !controller.agent.isConnected {
            Text(L10n.string(.noGuestAgent, language: language)).foregroundStyle(.orange)
        } else if !controller.agent.supportsMonitorsConfig {
            Text(L10n.string(.cannotAdjustResolution, language: language)).foregroundStyle(.orange)
        } else if controller.guestDidNotApplyResolution {
            TimelineView(.periodic(from: .now, by: 1)) { _ in
                let key: L10nKey = switch controller.resolutionDelivery?.stage {
                case .queued: .guestDidNotApplyResolution
                case .rejected: .resolutionLocalRejected
                default: .resolutionDeliveryUnconfirmed
                }
                Text(L10n.string(key, language: language)).foregroundStyle(.orange)
            }
        } else if !controller.agent.supportsClipboard {
            Text(L10n.string(.clipboardUnavailable, language: language)).foregroundStyle(.orange)
        }
    }

    private var statusText: String {
        switch controller.state {
        case .idle: return L10n.string(.statusIdle, language: language)
        case .parsing: return L10n.string(.statusParsing, language: language)
        case .connecting: return L10n.string(.statusConnecting, language: language)
        case .connected: return L10n.string(.statusConnected, language: language)
        case .disconnecting: return L10n.string(.statusDisconnecting, language: language)
        case .disconnected: return L10n.string(.statusDisconnected, language: language)
        case .failed: return L10n.string(.statusFailed, language: language)
        }
    }
}

/// Noninteractive layout evidence in the existing opt-in workspace probe.
struct SessionStatusBarProbe: NSViewRepresentable {
    let sessionID: String

    func makeNSView(context: Context) -> SessionStatusBarProbeView {
        let view = SessionStatusBarProbeView()
        view.sessionID = sessionID
        return view
    }

    func updateNSView(_ nsView: SessionStatusBarProbeView, context: Context) {
        nsView.sessionID = sessionID
    }
}

final class SessionStatusBarProbeView: NSView {
    var sessionID = ""
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}
