import XCTest
@testable import MacRemoteViewerCore

final class KeyboardMappingTests: XCTestCase {
    func testCommandVAndCRemainBalancedWhenAppKitDropsKeyUp() {
        for (macKey, scancode) in [(9, 0x2F), (8, 0x2E)] {
            var pressed = Set<Int>()
            func event(down: Bool, repeated: Bool = false, command: Bool = true) -> [KeyEvent] {
                KeyboardMapping.keyEvents(macKeyCode: macKey, isDown: down, isRepeat: repeated,
                    control: false, option: false, shift: false, command: command,
                    pressedScancodes: &pressed)
            }
            XCTAssertEqual(event(down: true), [
                KeyEvent(pressed: true, scancode: 0x15B),
                KeyEvent(pressed: true, scancode: scancode),
                KeyEvent(pressed: false, scancode: scancode)
            ])
            XCTAssertEqual(pressed, [0x15B])
            XCTAssertTrue(event(down: true, repeated: true).isEmpty)
            // Drop letter keyUp completely, release Command only.
            XCTAssertEqual(KeyboardMapping.flagsChangedEvents(macKeyCode: 55, control: false,
                option: false, shift: false, command: false, pressedScancodes: &pressed),
                [KeyEvent(pressed: false, scancode: 0x15B)])
            XCTAssertTrue(pressed.isEmpty)
            // A delayed keyUp must not emit a second release.
            XCTAssertTrue(event(down: false, command: false).isEmpty)
            // The same letter must still work normally after the chord.
            XCTAssertEqual(event(down: true, command: false),
                           [KeyEvent(pressed: true, scancode: scancode)])
            XCTAssertEqual(event(down: false, command: false),
                           [KeyEvent(pressed: false, scancode: scancode)])
            XCTAssertTrue(pressed.isEmpty)
        }
    }

    func testOrdinaryHoldAndControlChordPreserveGuestRepeatAndKeyUp() {
        var pressed = Set<Int>()
        func event(down: Bool, repeated: Bool = false) -> [KeyEvent] {
            KeyboardMapping.keyEvents(macKeyCode: 9, isDown: down, isRepeat: repeated,
                control: true, option: false, shift: true, command: false,
                pressedScancodes: &pressed)
        }
        XCTAssertEqual(event(down: true), [
            KeyEvent(pressed: true, scancode: 0x1D),
            KeyEvent(pressed: true, scancode: 0x2A),
            KeyEvent(pressed: true, scancode: 0x2F)
        ])
        XCTAssertTrue(event(down: true, repeated: true).isEmpty)
        XCTAssertTrue(pressed.contains(0x2F))
        XCTAssertEqual(event(down: false), [KeyEvent(pressed: false, scancode: 0x2F)])
        XCTAssertEqual(KeyboardMapping.releaseAll(pressedScancodes: &pressed), [
            KeyEvent(pressed: false, scancode: 0x1D),
            KeyEvent(pressed: false, scancode: 0x2A)
        ])
        XCTAssertTrue(pressed.isEmpty)
    }

    func testDeletionKeysPulseOncePerMacRepeatAndStopOnRelease() {
        for (macKey, scancode) in [(51, 0x0E), (117, 0x153)] {
            var pressed = Set<Int>()
            let click = [KeyEvent(pressed: true, scancode: scancode),
                         KeyEvent(pressed: false, scancode: scancode)]
            func event(down: Bool, repeated: Bool = false) -> [KeyEvent] {
                KeyboardMapping.keyEvents(macKeyCode: macKey, isDown: down, isRepeat: repeated,
                    control: false, option: false, shift: false, command: false,
                    pressedScancodes: &pressed)
            }
            XCTAssertTrue(event(down: true, repeated: true).isEmpty) // no original press
            XCTAssertEqual(event(down: true), click)
            XCTAssertTrue(event(down: true).isEmpty) // duplicate nonrepeat down
            for _ in 0..<3 { XCTAssertEqual(event(down: true, repeated: true), click) }
            XCTAssertTrue(event(down: false).isEmpty)
            XCTAssertTrue(event(down: true, repeated: true).isEmpty)
            XCTAssertTrue(pressed.isEmpty)
        }
    }

    func testDeletionRepeatStopsOnFocusLossAndKeepsControlModifierBalanced() {
        var pressed = Set<Int>()
        func event(down: Bool, repeated: Bool = false) -> [KeyEvent] {
            KeyboardMapping.keyEvents(macKeyCode: 51, isDown: down, isRepeat: repeated,
                control: true, option: false, shift: false, command: false,
                pressedScancodes: &pressed)
        }
        let click = [KeyEvent(pressed: true, scancode: 0x0E), KeyEvent(pressed: false, scancode: 0x0E)]
        XCTAssertEqual(event(down: true), [KeyEvent(pressed: true, scancode: 0x1D)] + click)
        XCTAssertEqual(event(down: true, repeated: true), click)
        XCTAssertEqual(KeyboardMapping.releaseAll(pressedScancodes: &pressed), [KeyEvent(pressed: false, scancode: 0x1D)])
        XCTAssertTrue(pressed.isEmpty)
        XCTAssertFalse(event(down: true, repeated: true).contains { $0.scancode == 0x0E })
    }

    func testFocusLossReleasesOrdinaryKeysBeforeModifiersAndIsIdempotent() {
        var pressed: Set<Int> = [0x15B, 0x2F, 0x2E, 0x1D]
        XCTAssertEqual(KeyboardMapping.releaseAll(pressedScancodes: &pressed).map(\.scancode),
                       [0x2E, 0x2F, 0x1D, 0x15B])
        XCTAssertTrue(KeyboardMapping.releaseAll(pressedScancodes: &pressed).isEmpty)
    }

    func testControlFlagsChangedSendsLeftCtrlScancode() {
        var pressed = Set<Int>()
        let down = KeyboardMapping.flagsChangedEvents(
            macKeyCode: 59,
            control: true,
            option: false,
            shift: false,
            command: false,
            pressedScancodes: &pressed
        )
        XCTAssertEqual(down, [KeyEvent(pressed: true, scancode: 0x1D)])
        XCTAssertTrue(pressed.contains(0x1D))

        let up = KeyboardMapping.flagsChangedEvents(
            macKeyCode: 59,
            control: false,
            option: false,
            shift: false,
            command: false,
            pressedScancodes: &pressed
        )
        XCTAssertEqual(up, [KeyEvent(pressed: false, scancode: 0x1D)])
        XCTAssertFalse(pressed.contains(0x1D))
    }

    func testDuplicateModifierDownIsIgnored() {
        var pressed: Set<Int> = [0x1D]
        let events = KeyboardMapping.flagsChangedEvents(
            macKeyCode: 59,
            control: true,
            option: false,
            shift: false,
            command: false,
            pressedScancodes: &pressed
        )
        XCTAssertTrue(events.isEmpty)
    }

    func testCapsLockSendsPressAndRelease() {
        var pressed = Set<Int>()
        let events = KeyboardMapping.flagsChangedEvents(
            macKeyCode: 57,
            control: false,
            option: false,
            shift: false,
            command: false,
            pressedScancodes: &pressed
        )
        XCTAssertEqual(events, [
            KeyEvent(pressed: true, scancode: 0x3A),
            KeyEvent(pressed: false, scancode: 0x3A)
        ])
        XCTAssertTrue(pressed.isEmpty)
    }

    func testSyncInsertsLeftCtrlWhenFlagsHaveControl() {
        var pressed = Set<Int>()
        let events = KeyboardMapping.syncModifiers(
            control: true,
            option: false,
            shift: false,
            command: false,
            pressedScancodes: &pressed
        )
        XCTAssertEqual(events, [KeyEvent(pressed: true, scancode: 0x1D)])
    }

    func testReleasingLeftShiftWhileRightShiftRemainsDown() {
        var pressed: Set<Int> = [0x2A, 0x36]
        let events = KeyboardMapping.flagsChangedEvents(macKeyCode: 56, control: false,
            option: false, shift: true, command: false, pressedScancodes: &pressed,
            individualModifierDown: false)
        XCTAssertEqual(events, [KeyEvent(pressed: false, scancode: 0x2A)])
        XCTAssertEqual(pressed, [0x36])
    }

    func testKeypadMappings() {
        XCTAssertEqual(KeyboardMapping.xtScancode(forMacKeyCode: 82), 0x52)
        XCTAssertEqual(KeyboardMapping.xtScancode(forMacKeyCode: 76), 0x11C)
    }

    func testLetterAUsesXTScancode() {
        XCTAssertEqual(KeyboardMapping.xtScancode(forMacKeyCode: 0), 0x1E)
    }
}
