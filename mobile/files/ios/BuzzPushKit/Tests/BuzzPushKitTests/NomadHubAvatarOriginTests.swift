import Foundation
import XCTest

@testable import BuzzPushKit

final class NomadHubAvatarOriginTests: XCTestCase {
  func testOutsideAvatarStartsNoDownload() throws {
    let scope = try XCTUnwrap(
      BuzzNotificationCacheScope(
        community: PushLeaseCommunity(
          id: "community", name: "Test", relayUrl: "wss://relay.example", pubkey: "account",
          policies: [], notificationSessionID: "session")))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let loader = BuzzNotificationAvatarLoader(
      directory: directory, privateKey: { _ in nil }, isCurrent: { _ in true })
    var requests: [URL] = []
    loader.startDownload = { request, _, _, completion in
      if let url = request.url { requests.append(url) }
      completion(.failure(URLError(.cancelled)))
    }
    for source in [
      "https://elsewhere.example/avatar.png",
      "https://127.0.0.1/avatar.png",
      "https://dwwgwmfqqjotj.cloudfront.net.example/avatar.png",
      "http://dwwgwmfqqjotj.cloudfront.net/avatar.png",
    ] {
      loader.load(source: source, scope: scope) { _ in }
    }
    XCTAssertTrue(requests.isEmpty)
  }
}
