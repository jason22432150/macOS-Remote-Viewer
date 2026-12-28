import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @Environment(AppModel.self) private var model
    @State private var pendingTransfer: TransferConfirmation?
    @State private var fileTransfer = FileTransferJob()
    @State private var dropError: String?
    @State private var loadingDrop = false
    @State private var transferDetailsPresented = false
    private var zh: Bool { model.settings.language == .zhHant }

    var body: some View {
        Group {
            if model.sessions.isEmpty {
                VStack(spacing: 0) {
                    WelcomeView().frame(maxWidth: .infinity, maxHeight: .infinity)
                    HStack {
                        Spacer()
                        transferDock.frame(width: 230, height: 24)
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(.bar)
                }
            } else {
                sessionWorkspace
            }
        }
        .frame(minWidth: 800, minHeight: 560)
        .onDrop(of: [.fileURL], isTargeted: nil) { providers in
            handleDrop(providers)
        }
        .alert(item: $pendingTransfer) { request in
            Alert(title: Text(zh ? "傳送檔案？" : "Send files?"),
                  message: Text((zh ? "目的工作階段：" : "Destination: ") + request.title + "\n" +
                    request.files.map { String($0.lastPathComponent.unicodeScalars.map { CharacterSet.controlCharacters.contains($0) ? "�" : String($0) }.joined()) }.joined(separator: "\n") + "\n" +
                    (zh ? "複製至遠端 Guest Agent 指定位置；保留原檔。" : "Copies to the guest agent's destination; originals are retained.")),
                  primaryButton: .default(Text(zh ? "傳送" : "Send")) {
                      guard model.selectedSessionID == request.session.sessionID,
                            request.session.connectionGeneration == request.generation,
                            request.session.state == .connected else {
                          dropError = zh ? "工作階段已變更，請重新拖放。" : "Session changed; drop the files again."
                          return
                      }
                      fileTransfer.start(request)
                  }, secondaryButton: .cancel())
        }
        .onChange(of: fileTransfer.targetIsConnected) { _, connected in
            if !connected { fileTransfer.cancel() }
        }
        .onDisappear { fileTransfer.cancel() }
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.willCloseNotification)) { note in
            if let window = note.object as? NSWindow, window === model.repairOwner {
                model.closeRepairUtilities()
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didResignActiveNotification)) { _ in
            model.releaseKeysOnAll()
        }
    }

    /// 只疊放遠端畫面；工具列與狀態列在 ZStack 外，僅顯示選取的 session。
    /// 不可用 `.id`／opacity 卸載背景 Metal 畫面：CocoaSpice 會因此卡住共用 spice thread。
    private var sessionWorkspace: some View {
        VStack(spacing: 0) {
            if model.showsTabBar {
                SessionTabBar()
            }
            if let error = model.welcomeError {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(error.userMessage(language: model.settings.language))
                        .foregroundStyle(.red)
                    Spacer(minLength: 8)
                    Button {
                        model.welcomeError = nil
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                    }
                    .buttonStyle(.borderless)
                    .help(L10n.string(.close, language: model.settings.language))
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
            }
            if let selected = model.session {
                SessionToolbarView(controller: selected)
            }
            ZStack {
                ForEach(model.sessions) { session in
                    RemoteSessionView(
                        controller: session,
                        isActive: session.sessionID == model.selectedSessionID
                    )
                    .zIndex(session.sessionID == model.selectedSessionID ? 1 : 0)
                    .allowsHitTesting(session.sessionID == model.selectedSessionID)
                    .accessibilityHidden(session.sessionID != model.selectedSessionID)
                }
            }
            // The transfer slot is part of the Viewer's persistent status bar,
            // NOT a guest canvas overlay. The slot is reserved even while idle.
            if let selected = model.session {
                SessionStatusBar(controller: selected, transferAccessory: AnyView(transferDock))
            }
        }
    }

    // Reserve an identical slot in the Viewer status bar in every phase.
    // Details are opened only by the user and dismiss without cancelling.
    private var transferDock: some View {
        Button {
            transferDetailsPresented.toggle()
        } label: {
            HStack(spacing: 6) {
                Image(systemName: dropError != nil ? "exclamationmark.triangle" : "arrow.up.doc")
                    .foregroundStyle(dropError != nil ? Color.red : Color.primary)
                switch fileTransfer.phase {
                case .preparing:
                    Text(zh ? "準備中" : "Preparing")
                case .sending:
                    Text("\(Int(fileTransfer.fraction * 100))%")
                        .monospacedDigit()
                    TimelineView(.periodic(from: .now, by: 1)) { _ in
                        Text(transferRateLabel)
                            .monospacedDigit()
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                case .cancelling:
                    Text(zh ? "取消中" : "Cancelling")
                case .succeeded:
                    Text(zh ? "已完成" : "Completed").foregroundStyle(.green)
                case .failed:
                    Text(zh ? "失敗" : "Failed").foregroundStyle(.red)
                case .cancelled:
                    Text(zh ? "已取消" : "Cancelled")
                case .idle:
                    Text(dropError != nil ? (zh ? "傳輸錯誤" : "Transfer error")
                                          : (zh ? "檔案傳輸" : "File transfer"))
                }
                Spacer(minLength: 0)
                Image(systemName: transferDetailsPresented ? "chevron.down" : "chevron.up")
                    .font(.caption.weight(.semibold))
            }
            .font(.caption)
            .lineLimit(1)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .help(zh ? "傳輸資訊（不佔用遠端畫面）" : "File transfer details")
        .accessibilityLabel(Text(transferDetailsPresented ? (zh ? "收合傳輸資訊" : "Minimize transfer details")
                                                           : (zh ? "展開傳輸資訊" : "Expand transfer details")))
        .popover(isPresented: $transferDetailsPresented, arrowEdge: .top) {
            transferDetails
        }
    }

    private var transferDetails: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(zh ? "檔案傳輸" : "File transfer").font(.headline)
                Spacer()
                Button {
                    transferDetailsPresented = false
                } label: {
                    Image(systemName: "chevron.down")
                }
                .buttonStyle(.borderless)
                .help(zh ? "收合傳輸資訊" : "Minimize transfer details")
            }
            if let dropError {
                HStack {
                    Text(dropError)
                        .foregroundStyle(.red)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 4)
                    Button(zh ? "關閉" : "Close") { self.dropError = nil }
                }
            }
            if fileTransfer.phase != .idle { transferBar }
            else if dropError == nil {
                Text(zh ? "將檔案拖入遠端工作階段以傳送。" : "Drop files onto a remote session to send them.")
                    .foregroundStyle(.secondary)
            }
        }
        .padding(12)
        .frame(width: 360)
    }

    private var transferBar: some View {
        HStack(alignment: .center, spacing: 8) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 5) {
                    Image(systemName: "arrow.up.doc")
                    Text(fileTransfer.title).lineLimit(1)
                }
                .font(.caption.weight(.semibold))
                switch fileTransfer.phase {
                case .preparing:
                    HStack {
                        Text(zh ? "準備複製…" : "Preparing files…")
                        ProgressView().controlSize(.small)
                    }
                case .sending:
                    HStack(spacing: 6) {
                        Text(zh ? "傳輸中" : "Sending")
                        Spacer(minLength: 0)
                        Text("\(Int(fileTransfer.fraction * 100))%")
                            .monospacedDigit()
                    }
                    ProgressView(value: fileTransfer.fraction)
                    TimelineView(.periodic(from: .now, by: 1)) { _ in
                        Text(transferRateLabel)
                            .monospacedDigit()
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                case .cancelling:
                    Text(zh ? "取消中…" : "Cancelling…")
                case .succeeded:
                    Text(zh ? "傳輸成功" : "Transfer completed").foregroundStyle(.green)
                case .failed:
                    Text(zh ? "傳輸失敗：來源或遠端 Agent 不可用／傳輸被拒絕" : "Transfer failed: file or guest agent unavailable / transfer rejected")
                        .foregroundStyle(.red)
                        .fixedSize(horizontal: false, vertical: true)
                case .cancelled:
                    Text(zh ? "已取消" : "Cancelled")
                case .idle: EmptyView()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .allowsHitTesting(false)
            if fileTransfer.busy {
                Button(zh ? "取消" : "Cancel") { fileTransfer.cancel() }
                    .disabled(fileTransfer.phase == .cancelling)
            } else {
                Button(zh ? "關閉" : "Close") { fileTransfer.clear() }
            }
        }
        .padding(.vertical, 4)
    }

    private var transferRateLabel: String {
        if fileTransfer.total > 0 && fileTransfer.sent >= fileTransfer.total {
            return zh ? "等待遠端確認…" : "Waiting for guest…"
        }
        switch fileTransfer.rateStatus {
        case .measuring:
            return zh ? "計算速度…" : "Measuring…"
        case .waiting:
            return zh ? "0 KB/s · 等待資料" : "0 KB/s · Waiting for data"
        case .rate(let bytesPerSecond):
            let formatter = ByteCountFormatter()
            formatter.countStyle = .decimal
            formatter.allowedUnits = [.useKB, .useMB, .useGB]
            return formatter.string(fromByteCount: Int64(bytesPerSecond.rounded())) + "/s"
        }
    }

    private func handleDrop(_ providers: [NSItemProvider]) -> Bool {
        guard !providers.isEmpty, providers.count <= 32 else {
            dropError = zh ? "每次最多 32 個檔案。" : "Drop up to 32 files at a time."
            return false
        }
        guard !loadingDrop else { return false }
        loadingDrop = true
        // Snapshot the destination before asynchronous provider loading.
        let destination = model.session
        let generation = destination?.connectionGeneration
        let collector = DropURLCollector(count: providers.count) { urls in
            Task { @MainActor in
                loadingDrop = false
                guard let urls else {
                    dropError = zh ? "無法讀取拖放項目。" : "Cannot read dropped item."
                    return
                }
                processDrop(urls, destination: destination, generation: generation)
            }
        }
        for (index, provider) in providers.enumerated() {
            _ = provider.loadObject(ofClass: URL.self) { url, _ in collector.receive(url, at: index) }
        }
        return true
    }

    private func processDrop(_ urls: [URL], destination: SessionController?, generation: UUID?) {
        switch FileDropPolicy.classify(urls) {
        case .connections(let files):
            model.open(urls: files)
        case .files(let files):
            guard !fileTransfer.busy, pendingTransfer == nil,
                  let destination, let generation, destination.state == .connected,
                  destination.agent.isConnected,
                  model.selectedSessionID == destination.sessionID,
                  destination.connectionGeneration == generation else {
                dropError = zh ? "請先建立連線並確保 Guest Agent 可用；或等目前傳輸完成。" : "Connect to a guest with its agent available, or wait for the current transfer."
                return
            }
            let title = destination.profile?.title ?? "SPICE"
            let address = destination.profile?.remoteAddress.map { " (" + $0 + ")" } ?? ""
            do {
                let sources = try FileTransferBatch.inspect(files)
                pendingTransfer = TransferConfirmation(session: destination, generation: generation,
                    sources: sources, title: title + address)
            } catch {
                dropError = zh ? "僅支援普通檔案（每批最多 8 GiB），不支援資料夾或符號連結。" : "Regular files only, up to 8 GiB per batch; folders and symbolic links are unsupported."
            }
        case .invalid:
            dropError = zh ? "請分開拖放 .vv 連線檔和一般檔案。" : "Drop .vv connection files separately from ordinary files."
        }
    }

}

/// 兩個以上連線時顯示的分頁列；關閉分頁不會動到其他連線。
struct SessionTabBar: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        HStack(spacing: 4) {
            ForEach(model.sessions) { session in
                SessionTabItem(
                    title: SessionTabPolicy.tabTitle(
                        profileTitle: session.profile?.title ?? "",
                        fallback: "SPICE"
                    ),
                    isSelected: session.sessionID == model.selectedSessionID,
                    language: model.settings.language,
                    onSelect: { model.selectSession(session.sessionID) },
                    onClose: { model.closeSession(session.sessionID) }
                )
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(.bar)
    }
}

private struct SessionTabItem: View {
    let title: String
    let isSelected: Bool
    let language: AppLanguage
    let onSelect: () -> Void
    let onClose: () -> Void

    var body: some View {
        HStack(spacing: 6) {
            Button(title, action: onSelect)
                .buttonStyle(.plain)
                .lineLimit(1)
            Button(action: onClose) {
                Image(systemName: "xmark")
                    .font(.caption.weight(.semibold))
            }
            .buttonStyle(.borderless)
            .help(L10n.string(.close, language: language))
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(isSelected ? Color.accentColor.opacity(0.18) : Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
        .overlay(
            RoundedRectangle(cornerRadius: 8)
                .strokeBorder(isSelected ? Color.accentColor.opacity(0.45) : Color.clear)
        )
    }
}

struct WelcomeView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let language = model.settings.language
        VStack(spacing: 20) {
            Image(nsImage: NSApp.applicationIconImage)
                .resizable()
                .interpolation(.high)
                .frame(width: 96, height: 96)
            Text("Mac Remote Viewer")
                .font(.largeTitle.weight(.semibold))
            Text(L10n.string(.welcomeSubtitle, language: language))
                .multilineTextAlignment(.center)
                .foregroundStyle(.secondary)
                .frame(maxWidth: 420)
            Button(L10n.string(.openVVEllipsis, language: language)) {
                model.chooseFile()
            }
            .keyboardShortcut(.defaultAction)
            if let error = model.welcomeError {
                Text(error.userMessage(language: language))
                    .foregroundStyle(.red)
                    .frame(maxWidth: 480)
            }
            Text(L10n.string(.welcomeLimitation, language: language))
                .font(.footnote)
                .foregroundStyle(.secondary)
                .frame(maxWidth: 480)
                .multilineTextAlignment(.center)
        }
        .padding(40)
    }
}
