import XCTest
@testable import MacRemoteViewerCore

final class CopyPasteMappingTests: XCTestCase {
    func key(_ code: Int, _ down: Bool) -> KeyEvent { .init(pressed: down, scancode: code) }
    func testCopyPasteUsesBalancedControlWithoutTappingSuper() {
        for command in [0x15B, 0x15C] {
            for letter in [0x2E, 0x2F] {
                var state = CopyPasteMapper()
                XCTAssertEqual(state.route([key(command,true)], translate: false), [])
                XCTAssertEqual(state.route([key(letter,true),key(letter,false)], translate: true),
                    [key(0x1D,true),key(letter,true),key(letter,false),key(0x1D,false)])
                XCTAssertEqual(state.route([],translate: true), [])
                XCTAssertEqual(state.route([key(command,false)], translate: false), [])
            }
        }
    }
    func testRealControlAndOtherCommandsRemainUnchanged() {
        var s = CopyPasteMapper()
        let ctrlC = [key(0x1D,true),key(0x2E,true),key(0x2E,false),key(0x1D,false)]
        XCTAssertEqual(s.route(ctrlC, translate: false),ctrlC)
        XCTAssertEqual(s.route([key(0x15C,true)],translate:false),[])
        XCTAssertEqual(s.route([key(0x1E,true),key(0x1E,false)],translate:false),
                       [key(0x15C,true),key(0x1E,true),key(0x1E,false)])
        XCTAssertEqual(s.release([key(0x15C,false)]),[key(0x15C,false)])
        XCTAssertEqual(s.route([key(0x15B,true),key(0x15B,false)],translate:false),
                       [key(0x15B,true),key(0x15B,false)])
        XCTAssertEqual(s.route([key(0x15B,true)],translate:false),[])
        XCTAssertEqual(s.release([key(0x15B,false)]),[])
        XCTAssertEqual(s.release([]),[])
    }
    func testSwitchingToOtherInputWhileHoldingCommand() {
        var s = CopyPasteMapper()
        XCTAssertEqual(s.route([key(0x15B,true)],translate:false),[])
        XCTAssertEqual(s.beforeInteraction(),[key(0x15B,true)]) // Command-click
        XCTAssertEqual(s.route([key(0x2F,true),key(0x2F,false)],translate:true),
            [key(0x15B,false),key(0x1D,true),key(0x2F,true),key(0x2F,false),key(0x1D,false)])
        XCTAssertEqual(s.route([key(0x2A,true),key(0x2E,true),key(0x2E,false)],translate:false),
            [key(0x15B,true),key(0x2A,true),key(0x2E,true),key(0x2E,false)])
        XCTAssertEqual(s.release([key(0x2A,false),key(0x15B,false)]),[key(0x2A,false),key(0x15B,false)])
    }
    func testWindowsAndLinuxShareOneModeAndMigrateLegacyValues() throws {
        let decoder = JSONDecoder()
        let windows = try decoder.decode(AppPreferences.self, from: Data("{\"guestKeyboardMode\":\"windows\"}".utf8))
        let linux = try decoder.decode(AppPreferences.self, from: Data("{\"guestKeyboardMode\":\"linux\"}".utf8))
        XCTAssertEqual(windows.guestKeyboardMode, linux.guestKeyboardMode)
        XCTAssertTrue(windows.guestKeyboardMode.remapsCommand)
        XCTAssertEqual(GuestKeyboardMode.allCases.count, 3)
        XCTAssertEqual(GuestKeyboardMode.allCases.filter(\.remapsCommand).count, 1)
    }
    func testMappingModesAndOlderSavedPreferences() throws {
        XCTAssertEqual(try JSONDecoder().decode(AppPreferences.self, from: Data("{}".utf8)).guestKeyboardMode,.off)
        for mode in GuestKeyboardMode.allCases {
            var p = AppPreferences(); p.guestKeyboardMode = mode
            XCTAssertEqual(try JSONDecoder().decode(AppPreferences.self,from: JSONEncoder().encode(p)),p)
            XCTAssertEqual(mode.remapsCommand, mode == .windowsLinux)
        }
    }
}
