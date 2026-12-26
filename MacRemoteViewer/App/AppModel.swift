import AppKit
import Observation
import UniformTypeIdentifiers

extension UTType {
    static let virtViewer = UTType(exportedAs: "com.macremoteviewer.virt-viewer")
}

@MainActor
@Observable
final class AppModel {
    var welcomeError: SessionError?
    @ObservationIgnored weak var repairOwner: NSWindow?
    private(set) var repairUtilities: [String?: RepairUtility] = [:]

    func showRepair(for id: String? = nil) {
        if let id, !sessions.contains(where: { $0.sessionID == id }) { return }
        let bound = id.flatMap { qxlSessions[$0] }
        // Retain the bound utility across a disconnect so the last result
        // remains inspectable. Write buttons separately require an active match.
        let binding = bound.flatMap { candidate in
            sessions.contains { $0.sessionID == id && $0.connectionGeneration == candidate.generation }
                ? candidate : nil
        }
        if let existing = repairUtilities[id], existing.generation == binding?.generation {
            existing.show()
            return
        }
        repairUtilities.removeValue(forKey: id)?.dispose()
        let utility = RepairUtility(panel: QXLPanel(binding: binding, sessionID: id),
                                    model: self, owner: repairOwner)
        repairUtilities[id] = utility
        utility.show()
    }
    func closeRepairUtilities() {
        for utility in repairUtilities.values { utility.dispose() }
        repairUtilities.removeAll()
    }
    private(set) var qxlSessions: [String: QXLBinding] = [:]
    private func invalidateRepairSelection() {
        if let id = selectedSessionID { repairUtilities[id]?.job.invalidateAuthority() }
    }
    func openQXL(profile:ConnectionProfile, uuid:UUID, platform:DisplayRepairPlatform,
                 api:QXLManagement, selectNewTab: Bool) {
        if selectNewTab { invalidateRepairSelection(); mcpActions.contextWillChange() }
        workspace.open([profile], selecting: selectNewTab)
        guard let session = sessions.first(where: { $0.sessionID == profile.sessionID }) else { return }
        qxlSessions[profile.sessionID] = QXLBinding(sessionID:profile.sessionID,
            generation:session.connectionGeneration,vmUUID:uuid,platform:platform,api:api)
    }
    let settings: AppSettings
    let workspace: SessionWorkspace

    let importer = VVFileImporter()
    private(set) var mcpDiagnosticsRunning = false
    @ObservationIgnored lazy var mcpActions = MCPActionCoordinator(model: self)
    @ObservationIgnored private var mcpPublisher: MCPDiagnosticsSocket?
    @ObservationIgnored private var mcpSampling: Task<Void, Never>?
    @ObservationIgnored private var mcpJournal = MCPDiagnosticsJournal()
    @ObservationIgnored private var importTask: Task<Void, Never>?

    var session: SessionController? { workspace.selectedSession }
    var sessions: [SessionController] { workspace.sessions }
    var selectedSessionID: String? { workspace.selectedSessionID }
    var showsTabBar: Bool { workspace.showsTabBar }

    init(
        settings: AppSettings = AppSettings(),
        makeEngine: @escaping () -> SpiceEngineing = { SpiceEngineAdapter() }
    ) {
        self.settings = settings
        self.workspace = SessionWorkspace { [settings, makeEngine] profile in
            SessionController(
                engine: makeEngine(),
                cleanup: SourceFileCleanup(
                    deleteAfterSuccessfulConnect: settings.preferences.deleteVVFileAfterConnect
                ),
                diagnostics: DiagnosticsLog(
                    sessionID: profile.sessionID,
                    fileLog: settings.fileLog
                ),
                resolutionPreference: settings.preferences.resolutionPreference,
                sessionID: profile.sessionID
            )
        }
        settings.onChange = { [weak self] in
            self?.applySettingsToActiveSession()
        }
    }

    func open(urls: [URL]) {
        guard !urls.isEmpty else { return }
        settings.fileLog.write(
            level: "INFO",
            message: "open-urls count=\(urls.count) existing-sessions=\(workspace.sessions.count)",
            sessionID: "app"
        )
        // Preserve open order without blocking AppKit on file I/O.
        let previous = importTask
        let importer = self.importer
        importTask = Task { @MainActor [weak self] in
            await previous?.value
            let result = await Task.detached(priority: .userInitiated) {
                var profiles: [ConnectionProfile] = []
                var lastError: SessionError?
                for url in urls {
                    do {
                        profiles.append(try importer.importFile(at: url))
                    } catch let error as SessionError {
                        lastError = error
                    } catch {
                        lastError = .sourceFileUnavailable
                    }
                }
                return (profiles, lastError)
            }.value
            guard let self else { return }
            if !result.0.isEmpty { self.invalidateRepairSelection(); self.mcpActions.contextWillChange() }
            self.workspace.open(result.0)
            self.publishMCPSnapshot()
            self.welcomeError = result.1
        }
    }

    func chooseFile() {
        chooseFile(recovery: false)
    }

    /// Recovery always imports an explicitly selected file into a new tab.
    /// Never resurrect a terminal controller or reuse its prior ticket.
    func chooseRecoveryFile() {
        chooseFile(recovery: true)
    }

    private func chooseFile(recovery: Bool) {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.virtViewer, .data]
        panel.allowsMultipleSelection = !recovery
        panel.canChooseDirectories = false
        panel.message = L10n.string(recovery ? .chooseRecoveryVVMessage : .chooseVVMessage,
                                    language: settings.language)
        guard panel.runModal() == .OK, !panel.urls.isEmpty else { return }
        open(urls: panel.urls)
    }

    func selectSession(_ sessionID: String) {
        if workspace.selectedSessionID != sessionID, sessions.contains(where: { $0.sessionID == sessionID }) {
            invalidateRepairSelection()
            mcpActions.contextWillChange()
        }
        workspace.select(sessionID)
    }

    func closeSession() {
        if let id = selectedSessionID {
            repairUtilities.removeValue(forKey: id)?.dispose()
            qxlSessions[id] = nil
        }
        mcpActions.contextWillChange()
        workspace.closeSelected()
        publishMCPSnapshot()
    }

    func closeSession(_ sessionID: String) {
        repairUtilities.removeValue(forKey: sessionID)?.dispose()
        qxlSessions[sessionID] = nil
        if workspace.selectedSessionID == sessionID { mcpActions.contextWillChange() }
        workspace.close(sessionID)
        publishMCPSnapshot()
    }

    /// Only the regular App launch attaches this observer. --mcp never
    /// constructs an AppModel, and test probes never share their sessions.
    func activateMCPSettings() {
        settings.onMCPDiagnosticsChange = { [weak self] in self?.syncMCPDiagnostics() }
        syncMCPDiagnostics()
    }

    func stopMCPDiagnostics() {
        mcpActions.disable()
        mcpSampling?.cancel()
        mcpSampling = nil
        mcpPublisher?.stop()
        mcpPublisher = nil
        mcpJournal = MCPDiagnosticsJournal()
        mcpDiagnosticsRunning = false
    }

    private func syncMCPDiagnostics() {
        guard settings.preferences.mcpDiagnosticsEnabled else {
            stopMCPDiagnostics()
            return
        }
        guard mcpPublisher == nil else { return }
        mcpPublisher = try? MCPDiagnosticsSocket()
        guard mcpPublisher != nil else { return }
        mcpDiagnosticsRunning = true
        publishMCPSnapshot()
        mcpSampling = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: .milliseconds(400)) } catch { return }
                guard !Task.isCancelled, let self else { return }
                self.publishMCPSnapshot()
            }
        }
    }

    func publishMCPSnapshot() {
        guard let mcpPublisher else { return }
        mcpActions.reviewCurrentContext()
        let now = MCPDiagnosticsSnapshot.now
        let controllers = workspace.sessions.suffix(MCPDiagnosticsJournal.sessionLimit)
        mcpJournal.update(controllers.map(\.mcpObservation), at: now, truncated: controllers.count < workspace.sessions.count)
        mcpPublisher.publish(mcpJournal.snapshot(at: now, operationsEnabled: mcpActions.isEnabled))
    }

    /// 即使尚未寫入任何 log，也先建立資料夾再開啟 Finder。
    func revealLogFolder() {
        do {
            try settings.fileLog.ensureDirectoryExists()
        } catch {
            settings.fileLog.write(
                level: "ERROR",
                message: "log-directory-unavailable",
                sessionID: "settings"
            )
        }
        NSWorkspace.shared.open(settings.fileLog.directoryURL)
    }

    func applySettingsToActiveSession() {
        workspace.applyResolutionPreference(settings.preferences.resolutionPreference)
    }

    func releaseKeysOnAll() {
        workspace.releaseKeysOnAll()
    }
}
