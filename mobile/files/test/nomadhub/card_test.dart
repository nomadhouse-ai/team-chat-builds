import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:buzz/features/channels/channel_identity_names_provider.dart';
import 'package:buzz/features/channels/channel_messages_provider.dart';
import 'package:buzz/features/channels/thread_replies_provider.dart';
import 'package:buzz/features/channels/timeline_message.dart';
import 'package:buzz/nomadhub/card.dart';
import 'package:buzz/shared/crypto/event_signing.dart';
import 'package:buzz/shared/identity_names/identity_names.dart';
import 'package:buzz/shared/profile/user_profile.dart';
import 'package:buzz/shared/relay/nostr_models.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:hooks_riverpod/hooks_riverpod.dart';

const _channel = 'room';
const _open = 'Открыть живую карточку';
const _failed = 'Карточка не открылась. Числа — на картинке в сообщении.';
const _html = '<p>Число ≤ 5</p>';
final _picture = 'c' * 64;
final _url = 'https://relay.example/media/$_picture.png';
final _button = find.text(_open);
final _calls = <MethodCall>[];
final _messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
const _screen = MethodChannel('nomadhub/card');

String _secret() {
  final random = Random.secure();
  return List.generate(32, (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
}

final _bot = _secret(), _other = _secret();
final _key = derivePublicKeyHex(_bot), _owner = derivePublicKeyHex(_other);

Map<String, dynamic> _payload([List<int>? bytes]) {
  final raw = bytes ?? utf8.encode(_html);
  return {
    'title': 'Untrusted title', 'html': base64Encode(gzip.encode(raw)),
    'size': raw.length, 'sha256': sha256.convert(raw).toString(),
    'picture': _picture, 'heights': {'360': 120, '720': 2000},
  };
}

String _data({Map<String, dynamic> fields = const {}, Map<String, dynamic> outer = const {}}) =>
    jsonEncode({'schema': 'nomadhouse.card', 'version': '1', 'payload': {..._payload(), ...fields}, ...outer});

NostrEvent _event({String? secret, NostrEvent? edit, String? data, String room = _channel,
    int? kind, int? time, bool picture = true, bool tag = true, String text = 'Sample', List<List<String>> extra = const []}) =>
    NostrEvent.fromJson(signNostrEvent(
      secretKey: secret ?? _bot, kind: kind ?? (edit == null ? 9 : 40003),
      createdAt: time ?? (edit == null ? 100 : 101),
      content: '$text\n\n![Card](<$_url>)',
      tags: [
        if (room.isNotEmpty) ['h', room],
        if (edit != null) ['e', edit.id],
        if (picture) ['imeta', 'url $_url', 'm image/png', 'x $_picture'],
        if (tag) ['message-data', data ?? _data()],
        ...extra,
      ],
    ).toMap());

NostrEvent _change(NostrEvent event, String field, String value) =>
    NostrEvent.fromJson({...event.toJson(), field: value});

NostrEvent _delete(NostrEvent event, [int kind = 5]) =>
    _event(kind: kind, tag: false, extra: [['e', event.id]]);

class _Feed extends ChannelMessagesNotifier {
  _Feed(this.events, this.loaded) : super(_channel);
  final List<NostrEvent> events;
  final bool loaded;
  @override
  bool get hasLoadedHistory => loaded;
  @override
  AsyncValue<List<NostrEvent>> build() => AsyncData(events);
  void publish(List<NostrEvent> next) => state = AsyncData(next);
}

// The app's own rules for names, over a room with the bot and one more member.
IdentityNames _names(String bot, String other) => IdentityNameSources(profiles: {
  _key: UserProfile(pubkey: _key, displayName: bot, ownerPubkey: _owner),
  _owner: UserProfile(pubkey: _owner, displayName: other, declaresAgent: true),
}).scope([_key, _owner]);

// Only the event sources and the native receiver are fixtures.
Future<_Feed> _show(WidgetTester tester, NostrEvent original, {
  NostrEvent? edit, List<NostrEvent>? channel, List<NostrEvent>? thread,
  bool loaded = true, bool live = true, bool dark = false, List<String>? bots,
  String? author, VoidCallback? pictureTap, IdentityNames? names, VoidCallback? asked,
}) async {
  final shown = edit ?? original;
  final row = TimelineMessage(id: original.id, pubkey: author ?? original.pubkey,
    createdAt: original.createdAt, content: shown.content, tags: shown.tags,
    edited: edit != null, rootId: original.threadReference.rootId);
  final feed = _Feed(channel ?? [original, ?edit], loaded);
  final args = ThreadRepliesArgs(channelId: _channel, rootId: row.rootId ?? row.id);
  await tester.pumpWidget(ProviderScope(
    key: UniqueKey(),
    overrides: [
      channelMessagesProvider(_channel).overrideWith(() => feed),
      channelIdentityNamesProvider(_channel).overrideWithValue(names ?? _names('Bot\n\u202e' + 'a' * 50, 'Other')),
      if (thread != null) threadReplySourcesProvider(args).overrideWith((ref) {
        asked?.call();
        return (relay: AsyncData(thread), live: const <NostrEvent>[], local: const <NostrEvent>[]);
      }),
    ],
    child: MaterialApp(theme: dark ? ThemeData.dark() : ThemeData.light(),
      home: Scaffold(body: Consumer(builder: (context, ref, _) => Column(children: [
        GestureDetector(onTap: pictureTap, child: const Text('picture')),
        ?cardButton(ref, row, _channel, live: live, thread: thread != null, debugBots: bots ?? [_key]),
      ])))),
  ));
  return feed;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    _calls.clear();
    _messenger.setMockMethodCallHandler(_screen, (call) async {
      _calls.add(call);
      return true;
    });
  });
  tearDown(() => _messenger.setMockMethodCallHandler(_screen, null));
  final ios = TargetPlatformVariant.only(TargetPlatform.iOS);

  test('only card.dart can call the native screen in the assembled app', () {
    final callers = Directory('lib').listSync(recursive: true, followLinks: false)
        .whereType<File>().where((file) => file.path.endsWith('.dart') &&
            RegExp('''['"]nomadhub/card['"]''').hasMatch(file.readAsStringSync()));
    expect(callers.map((file) => file.path), ['lib/nomadhub/card.dart']);
  });

  testWidgets('feed: the picture keeps its tap, only the button opens the screen', (tester) async {
    var taps = 0;
    final original = _event();
    final checks = debugCardChecks, bytes = debugCardBytes;
    final feed = await _show(tester, original, dark: true, author: _owner, pictureTap: () => taps++);
    expect(_button, findsOneWidget);
    expect(tester.getTopLeft(_button).dy, greaterThan(tester.getTopLeft(find.text('picture')).dy));
    await tester.tap(find.text('picture'));
    expect(taps, 1);
    feed.publish([original, _event(kind: 7, tag: false)]);
    await tester.pump();
    expect(debugCardBytes, bytes);
    expect(_calls, isEmpty);
    await tester.tap(_button);
    await tester.pump();
    expect(_calls.single.method, 'open');
    expect(_calls.single.arguments, {'html': _html, 'bot': 'Bot' + 'a' * 37, 'dark': true});
    expect(debugCardChecks - checks, 1);
    expect(debugCardBytes - bytes, utf8.encode(_html).length);
  }, variant: ios);

  testWidgets('Android never offers a card', (tester) async {
    await _show(tester, _event());
    expect(_button, findsNothing);
    expect(_calls, isEmpty);
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  testWidgets('no preview, missing event, empty list, agent flag or attributed author', (tester) async {
    final original = _event();
    final checks = debugCardChecks;
    await _show(tester, original, live: false);
    expect(_button, findsNothing);
    await _show(tester, original, loaded: false);
    expect(_button, findsNothing);
    await _show(tester, original, channel: []);
    expect(_button, findsNothing);
    await _show(tester, original, bots: []);
    expect(_button, findsNothing);
    await _show(tester, _event(secret: _other));
    expect(_button, findsNothing);
    await _show(tester, _event(secret: _other, extra: [['actor', _key]]), author: _key);
    expect(_button, findsNothing);
    expect(debugCardChecks, checks);
    await _show(tester, original);
    expect(_button, findsOneWidget);
  }, variant: ios);

  testWidgets('verify id, signature and key on both events, even for an unchanged id', (tester) async {
    final original = _event(), edit = _event(edit: original);
    final checks = debugCardChecks;
    await _show(tester, original, edit: edit);
    expect(_button, findsOneWidget);
    expect(debugCardChecks - checks, 2);
    for (final field in {'id': 'a' * 64, 'sig': 'b' * 128, 'pubkey': _owner, 'content': 'changed'}.entries) {
      await _show(tester, _change(original, field.key, field.value), bots: [_key, _owner]);
      expect(_button, findsNothing, reason: 'message ' + field.key);
      await _show(tester, original, edit: _change(edit, field.key, field.value), bots: [_key, _owner]);
      expect(_button, findsNothing, reason: 'edit ' + field.key);
    }
    await _show(tester, _change(original, 'sig', 'b' * 128), edit: edit);
    expect(_button, findsNothing, reason: 'a good edit cannot vouch for the original');
    await _show(tester, original, edit: edit, channel: [original]);
    expect(_button, findsNothing, reason: 'the edited row lost its edit');
  }, variant: ios);

  testWidgets('channel, forwards, deletion markers and effective edit order', (tester) async {
    final original = _event();
    final owner = _event(edit: original, secret: _other);
    final last = _event(edit: original, time: 102);
    await _show(tester, original, edit: last, channel: [last, original, owner]);
    expect(_button, findsOneWidget);
    final tie = _event(edit: original);
    await _show(tester, original, edit: tie, channel: [tie, owner, original]);
    expect(_button, tie.id.compareTo(owner.id) > 0 ? findsOneWidget : findsNothing);
    await _show(tester, original, edit: owner, bots: [_key, _owner]);
    expect(_button, findsNothing, reason: 'even a trusted owner cannot edit a card');
    await _show(tester, original, edit: last, channel: [original, last, _delete(last)]);
    expect(_button, findsNothing);
    for (final kind in [5, 9005]) {
      await _show(tester, original, channel: [original, _delete(original, kind)]);
      expect(_button, findsNothing);
    }
    for (final bad in [
      _event(room: ''), _event(room: 'other'), _event(kind: 1),
      _event(extra: [['h', 'other']]), _event(extra: [['buzz:forward', '1', '{}']]),
    ]) {
      await _show(tester, bad);
      expect(_button, findsNothing);
      await _show(tester, bad, edit: _event(edit: bad));
      expect(_button, findsNothing, reason: 'an edit cannot repair its origin');
    }
    for (final bad in [
      _event(edit: original, room: 'other'), _event(edit: original, room: ''),
      _event(edit: original, extra: [['buzz:forward', '1', '{}']]),
      _event(edit: original, tag: false), _event(edit: _event(time: 50)),
    ]) {
      await _show(tester, original, edit: bad);
      expect(_button, findsNothing);
    }
  }, variant: ios);

  testWidgets('thread: merge reply history with live channel edits and deletions', (tester) async {
    final reply = _event(extra: [['e', 'd' * 64, '', 'reply']]);
    final edit = _event(edit: reply, data: _data(fields: _payload(utf8.encode('edited'))));
    final checks = debugCardChecks;
    final feed = await _show(tester, reply, edit: edit, channel: [edit], thread: [reply]);
    expect(_button, findsOneWidget);
    await tester.tap(_button);
    await tester.pump();
    expect(_calls.single.arguments['html'], 'edited');
    expect(_calls.single.arguments['dark'], false);
    expect(debugCardChecks - checks, 2);
    feed.publish([edit, _delete(reply)]);
    await tester.pump();
    expect(_button, findsNothing);
    await _show(tester, reply, channel: [reply], thread: [_delete(reply)]);
    expect(_button, findsNothing);
  }, variant: ios);

  testWidgets('thread: a stranger with a card asks the relay for nothing', (tester) async {
    var asked = 0;
    final reply = [['e', 'd' * 64, '', 'reply']];
    final foreign = _event(secret: _other, extra: reply), own = _event(extra: reply);
    await _show(tester, foreign, thread: [foreign], asked: () => asked++);
    expect(_button, findsNothing);
    expect(asked, 0);
    await _show(tester, own, thread: [own], asked: () => asked++);
    expect(_button, findsOneWidget);
    expect(asked, 1);
  }, variant: ios);

  testWidgets('a row that still shows the text before the edit has no button', (tester) async {
    final original = _event(), edit = _event(edit: original, text: 'Other words');
    await _show(tester, original, edit: edit);
    expect(_button, findsOneWidget);
    await _show(tester, original, edit: NostrEvent.fromJson({...edit.toJson(), 'content': original.content}),
      channel: [original, edit]);
    expect(_button, findsNothing);
  }, variant: ios);

  testWidgets('the name is the one of the feed, and one that cannot be seen is no name', (tester) async {
    Future<String> title(IdentityNames names) async {
      _calls.clear();
      await _show(tester, _event(), names: names);
      await tester.tap(_button);
      await tester.pump();
      return _calls.single.arguments['bot'] as String;
    }
    expect(await title(_names('Same', 'Other')), 'Same');
    final twins = _names('Same', 'Same');
    expect(twins.labelFor(_key), isNot('Same'));
    expect(await title(twins), twins.labelFor(_key));
    for (final empty in ['\u200b', '\u2060\u200d', '\u3164', '\u115f\u1160\uffa0', '\u2800', '\u034f', '\ufe0f', '\u{e0041}', '\u202e\n']) {
      expect(await title(_names(empty, 'Other')), _key.substring(0, 40), reason: jsonEncode(empty));
    }
    expect(await title(_names('Бот 🍋', 'Other')), 'Бот 🍋');
  }, variant: ios);

  testWidgets('a second tap while the card opens is the same tap', (tester) async {
    final there = Completer<bool>();
    _messenger.setMockMethodCallHandler(_screen, (call) {
      _calls.add(call);
      return there.future;
    });
    await _show(tester, _event());
    await tester.tap(_button);
    await tester.pump();
    await tester.tap(_button);
    await tester.pump();
    expect(_calls, hasLength(1));
    there.complete(true);
    await tester.pump();
    expect(find.text(_failed), findsNothing);
    await tester.tap(_button);
    await tester.pump();
    expect(_calls, hasLength(2), reason: 'it can be opened again');
  }, variant: ios);

  testWidgets('a tap before the next frame reads the feed again', (tester) async {
    final original = _event(), edit = _event(edit: original);
    for (final replacement in <List<NostrEvent>>[
      [], [original, edit, _delete(original)], [original, edit, _event(edit: original, secret: _other, time: 103)],
      [original, _change(edit, 'sig', 'a' * 128)], [_change(original, 'sig', 'b' * 128), edit],
      [original, _event(edit: original, tag: false)], [original, _event(edit: original, room: 'elsewhere')],
      [original, _event(edit: original, data: _data(fields: _payload(utf8.encode('different'))))],
    ]) {
      final feed = await _show(tester, original, edit: edit);
      final press = tester.widget<TextButton>(find.byType(TextButton)).onPressed!;
      feed.publish(replacement);
      press();
      await tester.pump();
      expect(_calls, isEmpty);
    }
  }, variant: ios);

  testWidgets('one two-part tag, exact fields, UTF-8 budget and picture before signature work', (tester) async {
    final data = _data();
    final missing = _payload()..remove('title');
    final checks = debugCardChecks;
    final bad = <String, NostrEvent>{
      'no tag': _event(tag: false),
      'no picture': _event(picture: false),
      'two tags': _event(extra: [['message-data', data]]),
      'second empty tag': _event(extra: [['message-data']]),
      'third part': _event(tag: false, extra: [['message-data', data, 'more']]),
      'not JSON': _event(data: '{'),
      'not an object': _event(data: '[]'),
      '1 MB': _event(data: 'x' * (1 << 20)),
      'one byte over': _event(data: data.padRight(32769)),
      'over in bytes only': _event(data: _data(fields: {'html': 'ж' * 17000})),
      for (final entry in <String, Map<String, dynamic>>{
        'new schema': {'schema': 'other'}, 'new version': {'version': '2'},
        'numeric version': {'version': 1}, 'sibling': {'open': true},
        'not a payload': {'payload': []}, 'null payload': {'payload': null},
        'missing title': {'payload': missing},
      }.entries) entry.key: _event(data: _data(outer: entry.value)),
      for (final entry in <String, Map<String, dynamic>>{
        'extra field': {'open': true}, 'not text': {'title': 1}, 'long title': {'title': 'a' * 81},
        'not html': {'html': 1}, 'zero': {'size': 0}, 'fraction': {'size': 1.5},
        'over 128 KB': {'size': 131073}, 'bad sum': {'sha256': 'A' * 64},
        'short sum': {'sha256': 'c' * 63}, 'picture url': {'picture': _url},
        'another picture': {'picture': 'a' * 64},
        'third height': {'heights': {'360': 120, '720': 300, '900': 300}},
        'missing height': {'heights': {'360': 120}},
        for (final height in ['400', 119, 2001, 400.5, null])
          'height $height': {'heights': {'360': 120, '720': height}},
      }.entries) entry.key: _event(data: _data(fields: entry.value)),
    };
    for (final entry in bad.entries) {
      await _show(tester, entry.value);
      expect(_button, findsNothing, reason: entry.key);
    }
    expect(debugCardChecks, checks);
    await _show(tester, _event(data: data.padRight(32768)));
    expect(_button, findsOneWidget);
    await _show(tester, _event(data: _data(fields: {'title': '🍋' * 80})));
    expect(_button, findsOneWidget);
  }, variant: ios);

  testWidgets('strict gzip, length, digest and UTF-8; expansion stops at the claim', (tester) async {
    final raw = utf8.encode(_html);
    final packed = gzip.encode(raw);
    final maximum = 'x' * 131072;
    await _show(tester, _event(data: _data(fields: _payload(utf8.encode(maximum)))));
    await tester.tap(_button);
    await tester.pump();
    expect(_calls.single.arguments['html'], maximum);
    _calls.clear();
    final bomb = base64Encode(gzip.encode(Uint8List(17 << 20)));
    expect(bomb.length, lessThan(24 * 1024));
    for (final entry in <String, Map<String, dynamic>>{
      'another sum': {'sha256': 'a' * 64}, 'shorter': {'size': raw.length - 1},
      'longer': {'size': raw.length + 1}, 'bad base64': {'html': '<p>'},
      'plain': {'html': base64Encode(raw)}, 'zlib': {'html': base64Encode(zlib.encode(raw))},
      'cut': {'html': base64Encode(packed.sublist(0, packed.length - 9))},
      'missing trailer byte': {'html': base64Encode(packed.sublist(0, packed.length - 1))},
      'second member': {'html': base64Encode([...packed, ...packed])},
      'not UTF-8': _payload([0xff, 0xfe, 0xfd]), '17 MB': {'html': bomb, 'size': 131072},
    }.entries) {
      final before = debugCardBytes;
      await _show(tester, _event(data: _data(fields: entry.value)));
      expect(_button, findsOneWidget, reason: entry.key);
      expect(debugCardBytes, before);
      await tester.tap(_button);
      await tester.pump();
      expect(_calls, isEmpty, reason: entry.key);
      expect(find.text(_failed), findsOneWidget, reason: entry.key);
      // What was unpacked, taken or refused: the claim and the one piece (64 KB) that went over it.
      expect(debugCardBytes - before, lessThanOrEqualTo((entry.value['size'] as int? ?? raw.length) + 65536), reason: entry.key);
    }
  }, variant: ios);

  testWidgets('native refusal or error leaves the picture and only a fixed line', (tester) async {
    for (final throws in [false, true]) {
      _messenger.setMockMethodCallHandler(_screen, (call) async {
        if (throws) throw PlatformException(code: 'private', message: _html);
        return false;
      });
      await _show(tester, _event());
      await tester.tap(_button);
      await tester.pump();
      expect(find.text(_failed), findsOneWidget);
      expect(find.text('picture'), findsOneWidget);
      expect(find.textContaining('Untrusted'), findsNothing);
      expect(find.textContaining(_html), findsNothing);
      expect(tester.takeException(), isNull);
    }
  }, variant: ios);
}
