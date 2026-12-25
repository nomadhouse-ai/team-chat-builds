import XCTest

@testable import BuzzPushKit

final class NomadHubQuietSenderTests: XCTestCase {
  private let colleague = String(repeating: "b", count: 64)

  func testTheQuietSenderShowsNoText() {
    let shown = resolution(from: NomadHubQuietSender.pubkey, content: "private words")

    XCTAssertEqual(shown?.title, "Profile Name")
    XCTAssertEqual(shown?.body, "Ответил")
  }

  func testEverybodyElseShowsAsBefore() {
    let shown = resolution(from: colleague, content: "private words")

    XCTAssertEqual(shown?.title, "Profile Name")
    XCTAssertEqual(shown?.body, "private words")
  }

  func testAnEmptyTextStillGivesNoNotification() {
    XCTAssertNil(resolution(from: NomadHubQuietSender.pubkey, content: "  "))
  }

  private func resolution(from sender: String, content: String) -> BuzzPushResolution? {
    BuzzPushNotificationResolver.makeResolution(
      event: VerifiedNostrEvent(
        id: String(repeating: "1", count: 64), pubkey: sender, createdAt: 1, kind: 9,
        tags: [], content: content, sig: ""),
      community: PushLeaseCommunity(
        id: "community", name: "Community", relayUrl: "wss://relay.example",
        pubkey: String(repeating: "a", count: 64), policies: []),
      profile: BuzzPushCachedProfile(
        communityID: "community", relayOrigin: "https://relay.example", pubkey: sender,
        displayName: "Profile Name", pictureHash: nil, avatarPNG: nil, eventID: "profile",
        eventCreatedAt: 1, cachedAt: 1),
      channel: nil)
  }
}
