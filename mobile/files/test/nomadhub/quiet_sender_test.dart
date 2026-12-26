import 'dart:io';

import 'package:buzz/shared/push/nomadhub_quiet_sender.dart';
import 'package:buzz/shared/push/push_wake_resolver.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/push_wake_fixture.dart';

// Allows for a busy test runner.
const _timeouts = PushWakeTimeouts(
  request: Duration(seconds: 15),
  metadata: Duration(seconds: 10),
  total: Duration(seconds: 30),
);

void main() {
  late Directory directory;
  late PushWakeFixture fixture;
  final realSender = nomadHubQuietSender;

  setUp(() {
    directory = Directory.systemTemp.createTempSync('push-wake-');
    fixture = PushWakeFixture(directory);
  });
  tearDown(() {
    nomadHubQuietSender = realSender;
    directory.deleteSync(recursive: true);
  });

  /// The notifications of one wake, as `{sender's name: text}`.
  Future<Map<String, String>> notified(String quietText) async {
    final relay = fixture.addCommunity();
    final dm = relay.dmChannel();
    final quiet = relay.person('Quiet');
    final colleague = relay.person('Colleague');
    nomadHubQuietSender = quiet.pubkey;
    relay.message(dm, quiet, quietText);
    relay.message(dm, colleague, 'hello there');
    final result = await fixture.wake(timeouts: _timeouts);
    return {for (final n in result.notifications) n.title: n.body};
  }

  test('nomadhub: the quiet sender\'s notification has no message text', () async {
    expect(await notified('private words'), {
      'Quiet': 'Ответил',
      'Colleague': 'hello there',
    });
  });

  // No "nomadhub:" prefix: this holds without the layer too.
  test('an empty message of the quiet sender still shows nothing', () async {
    expect(await notified('   '), {'Colleague': 'hello there'});
  });
}
