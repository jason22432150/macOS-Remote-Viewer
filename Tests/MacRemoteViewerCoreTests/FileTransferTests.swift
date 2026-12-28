import Foundation
import XCTest
@testable import MacRemoteViewerCore

final class FileTransferTests: XCTestCase {
    func testDropSeparatesConnectionsAndFiles() {
        let vv = URL(fileURLWithPath: "/tmp/a.VV")
        let file = URL(fileURLWithPath: "/tmp/b.iso")
        XCTAssertEqual(FileDropPolicy.classify([vv]), .connections([vv]))
        XCTAssertEqual(FileDropPolicy.classify([file]), .files([file]))
        XCTAssertEqual(FileDropPolicy.classify([vv, file]), .invalid)
        XCTAssertEqual(FileDropPolicy.classify([URL(string: "https://example.com/a")!]), .invalid)
    }
    func testStageLargeFileAsCopyAndRejectSymlink() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: directory) }
        let source = directory.appendingPathComponent("測試.bin")
        let data = Data(repeating: 0x5A, count: 600_000)
        try data.write(to: source)
        let staged = try FileTransferBatch.stage([source])
        defer { staged.cleanup() }
        XCTAssertEqual(try Data(contentsOf: staged.urls[0]), data)
        XCTAssertEqual(try Data(contentsOf: source), data)
        XCTAssertEqual(staged.urls[0].lastPathComponent, source.lastPathComponent)
        let link = directory.appendingPathComponent("link.bin")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: source)
        XCTAssertThrowsError(try FileTransferBatch.stage([link]))
        XCTAssertThrowsError(try FileTransferBatch.stage([directory]))
        let inspected = try FileTransferBatch.inspect([source])
        try FileManager.default.removeItem(at: source)
        try Data(repeating: 9, count: 600_000).write(to: source)
        XCTAssertThrowsError(try FileTransferBatch.stage(inspected))
    }
}
