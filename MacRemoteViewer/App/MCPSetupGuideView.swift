import AppKit
import SwiftUI

struct MCPSetupGuideView: View {
    let language: AppLanguage
    let guide: MCPSetupGuide
    @State private var expanded: Bool
    @State private var client: MCPSetupGuide.Client
    @State private var copied: MCPSetupGuide.Snippet.ID?

    init(language: AppLanguage,
         executablePath: String? = Bundle.main.executableURL?.path,
         initiallyExpanded: Bool = false,
         client: MCPSetupGuide.Client = .codex) {
        self.language = language
        self.guide = MCPSetupGuide(executablePath: executablePath)
        _expanded = State(initialValue: initiallyExpanded)
        _client = State(initialValue: client)
    }

    var body: some View {
        DisclosureGroup(isExpanded: $expanded) {
            VStack(alignment: .leading, spacing: 12) {
                Text(L10n.string(.mcpGuideIntro, language: language))
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                Picker(L10n.string(.mcpGuideClient, language: language), selection: $client) {
                    ForEach(MCPSetupGuide.Client.allCases) { choice in
                        Text(choice.rawValue).tag(choice)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .accessibilityIdentifier("mcp.setup.client")

                Text(L10n.string(client.steps, language: language))
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(guide.snippets(for: client)) { snippet in
                    snippetCard(snippet)
                }

                Text(L10n.string(.mcpGuidePrivacy, language: language))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) { documentationLinks }
                        .fixedSize(horizontal: true, vertical: false)
                    VStack(alignment: .leading, spacing: 5) { documentationLinks }
                }
                .font(.footnote)
            }
            .padding(.vertical, 8)
        } label: {
            Label(L10n.string(.mcpGuideTitle, language: language), systemImage: "terminal")
        }
        .accessibilityIdentifier("mcp.setup.guide")
        .onChange(of: client) { _, _ in copied = nil }
    }

    @ViewBuilder private var documentationLinks: some View {
        Link(L10n.string(.mcpGuideFull, language: language), destination: MCPSetupGuide.detailedGuide)
        ForEach(client.docs) { doc in
            Link(L10n.string(.mcpGuideOfficial, language: language, doc.id), destination: doc.url)
        }
    }

    private func snippetCard(_ snippet: MCPSetupGuide.Snippet) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(snippet.title).font(.subheadline.weight(.semibold))
                    Text(snippet.destination)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                }
                Spacer()
                Button {
                    if Self.copy(snippet) { copied = snippet.id }
                } label: {
                    Label(L10n.string(copied == snippet.id ? .mcpGuideCopied : .mcpGuideCopy,
                                     language: language),
                          systemImage: copied == snippet.id ? "checkmark" : "doc.on.doc")
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .accessibilityIdentifier("mcp.setup.copy." + snippet.id.rawValue)
            }

            ScrollView(.horizontal) {
                Text(snippet.text)
                    .font(.system(.caption, design: .monospaced))
                    .foregroundStyle(.primary)
                    .fixedSize(horizontal: true, vertical: false)
                    .textSelection(.enabled)
                    .padding(7)
            }
            .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 5))
            .accessibilityIdentifier("mcp.setup.snippet." + snippet.id.rawValue)
        }
    }

    /// Only an explicit button click writes to the general clipboard.
    @MainActor @discardableResult static func copy(_ snippet: MCPSetupGuide.Snippet, pasteboard: NSPasteboard = .general) -> Bool {
        pasteboard.clearContents()
        return pasteboard.setString(snippet.text, forType: .string)
    }
}

/// Opt-in packaged integration preview. Always uses a synthetic path and a
/// private pasteboard; never touches the user's general clipboard.
@MainActor
enum MCPSetupGuidePreview {
    static func capture() throws -> URL {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("mrv-mcp-guide-" + UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        var complete = false
        defer { if !complete { try? FileManager.default.removeItem(at: directory) } }
        let probePasteboard = NSPasteboard.withUniqueName()
        defer { probePasteboard.releaseGlobally() }
        let path = MCPSetupGuide.defaultExecutable
        let guide = MCPSetupGuide(executablePath: path)
        for (client, language, width) in [
            (MCPSetupGuide.Client.codex, AppLanguage.zhHant, CGFloat(640)),
            (.cursor, .zhHant, 640), (.claude, .zhHant, 520), (.codex, .english, 520)
        ] {
            for snippet in guide.snippets(for: client) {
                guard MCPSetupGuideView.copy(snippet, pasteboard: probePasteboard),
                      probePasteboard.string(forType: .string) == snippet.text else {
                    throw CocoaError(.fileWriteUnknown)
                }
            }
            let preview = VStack(alignment: .leading, spacing: 12) {
                Text(L10n.string(.settingsDiagnostics, language: language))
                    .font(.headline)
                    .foregroundStyle(.secondary)
                MCPSetupGuideView(language: language, executablePath: path,
                                  initiallyExpanded: true, client: client)
            }
            .padding(20)
            .frame(width: width, alignment: .leading)
            .background(Color(nsColor: .windowBackgroundColor))
            .environment(\.colorScheme, .light)
            // Cache a native host, not ImageRenderer: the system segmented
            // control and links are backed by AppKit and otherwise render as placeholders.
            let host = NSHostingView(rootView: preview)
            let panel = NSWindow(contentRect: .zero, styleMask: [.borderless], backing: .buffered, defer: false)
            panel.isReleasedWhenClosed = false
            panel.appearance = NSAppearance(named: .aqua)
            panel.contentView = host
            host.layoutSubtreeIfNeeded()
            panel.setContentSize(NSSize(width: width, height: ceil(host.fittingSize.height)))
            host.layoutSubtreeIfNeeded()
            host.display()
            let bounds = host.bounds
            guard bounds.width >= 500, bounds.height >= 160,
                  let bitmap = host.bitmapImageRepForCachingDisplay(in: bounds) else {
                throw CocoaError(.fileWriteUnknown)
            }
            host.cacheDisplay(in: bounds, to: bitmap)
            guard let png = bitmap.representation(using: .png, properties: [:]) else {
                throw CocoaError(.fileWriteUnknown)
            }
            panel.close()
            let file = directory.appendingPathComponent(client.rawValue.lowercased() + "-" + language.rawValue + ".png")
            try png.write(to: file, options: .withoutOverwriting)
        }
        complete = true
        return directory
    }
}
