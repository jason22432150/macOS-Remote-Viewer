import Foundation
import CoreGraphics

public struct RemoteFrame: Sendable, Equatable {
    public var width: Int
    public var height: Int

    public init(width: Int, height: Int) {
        self.width = width
        self.height = height
    }
}

/// An acknowledgement from the local display worker, not from the guest.
public struct SpiceResolutionReceipt: Sendable, Equatable {
    public enum Outcome: String, Sendable, Codable { case waitingDisplay, queued, rejected }
    public enum Rejection: String, Sendable, Codable { case missingMainChannel, agentDisconnected, queueRejected }
    public let outcome: Outcome
    public let rejection: Rejection?
    public let channelID: Int?
    public let monitorID: Int?
    public let agentConnected: Bool?
    public let monitorsCapable: Bool?

    public init(outcome: Outcome, rejection: Rejection? = nil, channelID: Int? = nil, monitorID: Int? = nil,
                agentConnected: Bool? = nil, monitorsCapable: Bool? = nil) {
        self.outcome = outcome
        self.rejection = rejection
        self.channelID = channelID.flatMap { (0...65535).contains($0) ? $0 : nil }
        self.monitorID = monitorID.flatMap { (0...65535).contains($0) ? $0 : nil }
        self.agentConnected = agentConnected
        self.monitorsCapable = monitorsCapable
    }
}

enum ResolutionDeliveryStage: String, Sendable, Codable {
    case requested, waitingDisplay, queued, rejected, guestReportedTarget
}

struct ResolutionDeliveryReport: Sendable, Equatable {
    let frame: RemoteFrame
    let attempt: Int
    var stage: ResolutionDeliveryStage = .requested
    var receipt: SpiceResolutionReceipt?
}

public struct MouseEvent: Sendable, Equatable {
    public enum Kind: Sendable, Equatable {
        case move
        case down
        case up
        case scroll
    }

    public var kind: Kind
    public var point: CGPoint
    /// 目前按下的全部按鍵（SPICE／CSInput mask）。
    public var buttonMask: UInt32
    /// down／up 時剛變化的那一顆按鍵；move／scroll 為 0。
    public var button: UInt32
    public var scrollDelta: CGFloat
    /// Opt-in Shift+wheel emulation, not a native SPICE horizontal wheel event.
    public var scrollIsHorizontal: Bool
    /// Native event delta for server-mode motion; nil for synthetic or legacy callers.
    public var relativeDelta: CGPoint?

    public init(
        kind: Kind,
        point: CGPoint,
        buttonMask: UInt32 = 0,
        button: UInt32 = 0,
        scrollDelta: CGFloat = 0,
        relativeDelta: CGPoint? = nil,
        scrollIsHorizontal: Bool = false
    ) {
        self.kind = kind
        self.point = point
        self.buttonMask = buttonMask
        self.button = button
        self.scrollDelta = scrollDelta
        self.scrollIsHorizontal = scrollIsHorizontal
        self.relativeDelta = relativeDelta
    }
}

public struct KeyEvent: Sendable, Equatable {
    public var pressed: Bool
    public var scancode: Int
    public var isPause: Bool

    public init(pressed: Bool, scancode: Int, isPause: Bool = false) {
        self.pressed = pressed
        self.scancode = scancode
        self.isPause = isPause
    }
}

/// Diagnostic stages, not event data. No coordinates, key values, button
/// identities, guest data, host names, or timing measurements are recorded.
public enum PointerDiagnosticStage: String, CaseIterable, Sendable {
    case canvasDown = "canvas-down", canvasUp = "canvas-up"
    case captureOnly = "capture-only", canvasBlocked = "canvas-blocked"
    case mappingUnavailable = "mapping-unavailable", routerRejected = "router-rejected"
    case routerForwarded = "router-forwarded"
    case controllerBlocked = "controller-blocked", controllerForwarded = "controller-forwarded"
    case inputAvailable = "input-available", inputUnavailable = "input-unavailable"
    case inputMissing = "input-missing", inputDisabled = "input-disabled"
    case duplicateDown = "duplicate-down", unmatchedUp = "unmatched-up"
    case invalidButton = "invalid-button"
    case nativeClientDown = "native-client-down", nativeClientUp = "native-client-up"
    case nativeServerDown = "native-server-down", nativeServerUp = "native-server-up"

    var message: String { "pointer-diagnostic " + rawValue }
}

/// Finite per-connection sample; ordinary pointer motion is never logged.
/// Deliberately do not record unlimited click activity.
struct PointerDiagnosticBudget {
    private var counts: [PointerDiagnosticStage: Int] = [:]
    mutating func record(_ stage: PointerDiagnosticStage) -> Bool {
        let count = counts[stage, default: 0]
        guard count < 4 else { return false }
        counts[stage] = count + 1
        return true
    }
}

@MainActor
public protocol SpiceEngineDelegate: AnyObject {
    func engineDidConnect()
    func engineDidDisconnect()
    func engineDidFail(_ error: SessionError)
    func engineDidUpdateDisplay(_ frame: RemoteFrame)
    func engineDidLoseDisplay()
    func engineDidRenderFrame()
    func engineDidUpdateAgent(_ capabilities: AgentCapabilities)
    func engineDidObservePointer(_ stage: PointerDiagnosticStage)
}

public extension SpiceEngineDelegate {
    func engineDidObservePointer(_ stage: PointerDiagnosticStage) {}
    func engineDidLoseDisplay() {}
    func engineDidRenderFrame() {}
}

/// UI 與 C 指標之間的邊界。UI 不持有 SpiceSession／channel。
@MainActor
public protocol SpiceEngineing: AnyObject {
    var delegate: SpiceEngineDelegate? { get set }
    func startWorker() throws
    func connect(profile: ConnectionProfile) throws
    func disconnect()
    func sendMouse(_ event: MouseEvent)
    func sendKey(_ event: KeyEvent)
    func releaseKeys()
    func sendCtrlAltDelete()
    func attachDisplayRenderer(_ renderer: AnyObject)
    /// 分頁切走時畫面會被卸載，必須先從 display 拿掉 renderer，避免指向已釋放的 Metal 視圖。
    func detachDisplayRenderer(_ renderer: AnyObject)
    func requestResolution(_ size: CGSize)
    func requestResolution(_ size: CGSize, receipt: @escaping @MainActor @Sendable (SpiceResolutionReceipt) -> Void)
    func clearPendingResolution()
    func transferFiles(_ urls: [URL], progress: @escaping @MainActor @Sendable (Int64, Int64) -> Void, completion: @escaping @MainActor @Sendable (Int) -> Void) -> (@MainActor () -> Void)?
    /// 多 session 時只讓作用中連線同步剪貼簿。
    func setClipboardSharingEnabled(_ enabled: Bool)
    var usesServerMouseMode: Bool { get }
    func requestRelativeMouseMode(_ enabled: Bool)
}

public extension SpiceEngineing {
    // Legacy/synthetic engines that cannot observe the native queue only
    // provide a local request; do not invent a receipt.
    func requestResolution(_ size: CGSize, receipt: @escaping @MainActor @Sendable (SpiceResolutionReceipt) -> Void) {
        requestResolution(size)
    }
    func clearPendingResolution() {}
    func transferFiles(_ urls: [URL], progress: @escaping @MainActor @Sendable (Int64, Int64) -> Void, completion: @escaping @MainActor @Sendable (Int) -> Void) -> (@MainActor () -> Void)? { nil }
    var usesServerMouseMode: Bool { false }
    func requestRelativeMouseMode(_ enabled: Bool) {}
}
