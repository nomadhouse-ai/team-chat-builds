import 'dart:async';
import 'dart:convert';

import 'package:buzz/features/channels/message_content.dart';
import 'package:buzz/features/channels/voice_note_attachment.dart';
import 'package:buzz/shared/relay/media_auth.dart';
import 'package:buzz/shared/relay/media_image.dart';
import 'package:buzz/shared/theme/theme.dart';
import 'package:buzz/shared/widgets/avatar_image.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:hooks_riverpod/hooks_riverpod.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _relay = 'https://relay.example';
const _cdn = 'https://dwwgwmfqqjotj.cloudfront.net';
const _other = 'https://elsewhere.example';
const _relayImage = '$_relay/media/photo.png';
const _relayVideo = '$_relay/media/video.mp4';
const _outsideImage = '$_other/photo.png';
const _outsideVideo = '$_other/video.mp4';

final _png = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAA'
  'AAYAAjCB0C8AAAAASUVORK5CYII=',
);

MediaGetAuthService _auth() => MediaGetAuthService(baseUrl: _relay, nsec: null);

Future<void> _show(
  WidgetTester tester,
  List<Uri> requests,
  Widget widget,
) async {
  final client = MockClient((request) async {
    requests.add(request.url);
    return http.Response('', 404);
  });
  addTearDown(client.close);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        mediaGetAuthServiceProvider.overrideWithValue(_auth()),
        mediaHttpClientProvider.overrideWithValue(client),
      ],
      child: MaterialApp(
        theme: AppTheme.light(),
        home: AppMarkdownTheme(child: Scaffold(body: widget)),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _doesNotFetch(String url) async {
  final requests = <Uri>[];
  final client = MockClient((request) async {
    requests.add(request.url);
    return http.Response('', 404);
  });
  addTearDown(client.close);
  final provider = MediaImageProvider(url: url, auth: _auth(), client: client);
  await expectLater(
    provider.loadEncodedBytes(cancel: Completer<void>().future),
    throwsA(anything),
  );
  expect(requests, isEmpty);
}

void main() {
  setUp(MediaImageProvider.debugResetCooldowns);

  testWidgets('nomadhub: an outside picture stays a link', (tester) async {
    final requests = <Uri>[];
    await _show(
      tester,
      requests,
      const MessageContent(content: '![photo]($_outsideImage)', bubble: true),
    );
    expect(requests, isEmpty);
    expect(find.text(_outsideImage), findsOneWidget);
  });

  testWidgets('nomadhub: an outside video and its poster stay unloaded', (
    tester,
  ) async {
    final requests = <Uri>[];
    await _show(
      tester,
      requests,
      const MessageContent(
        content: '![movie]($_outsideVideo)',
        tags: [
          ['imeta', 'url $_outsideVideo', 'm video/mp4', 'image $_outsideImage'],
        ],
        bubble: true,
      ),
    );
    expect(requests, isEmpty);
    expect(find.text(_outsideVideo), findsOneWidget);
  });

  testWidgets('nomadhub: a relay video cannot load an outside imeta poster', (
    tester,
  ) async {
    final requests = <Uri>[];
    await _show(
      tester,
      requests,
      const MessageContent(
        content: '![movie]($_relayVideo)',
        tags: [
          ['imeta', 'url $_relayVideo', 'm video/mp4', 'image $_outsideImage'],
        ],
        bubble: true,
      ),
    );
    expect(requests, isEmpty);
    expect(find.text(_outsideImage), findsOneWidget);
    expect(
      find.byKey(const ValueKey('message-media-video-preview:$_relayVideo')),
      findsOneWidget,
    );
  });

  testWidgets('nomadhub: an outside voice note is a link', (tester) async {
    const voice = '$_other/voice-note.m4a';
    final requests = <Uri>[];
    await _show(
      tester,
      requests,
      const MessageContent(
        content: '[$voice]($voice)',
        tags: [
          ['imeta', 'url $voice', 'm audio/mp4', 'duration 1'],
        ],
      ),
    );
    expect(requests, isEmpty);
    expect(find.byType(VoiceNoteAttachment), findsNothing);
    expect(find.text(voice, findRichText: true), findsWidgets);
  });

  testWidgets('nomadhub: an outside profile picture shows initials', (
    tester,
  ) async {
    final requests = <Uri>[];
    await _show(
      tester,
      requests,
      const AvatarImage(
        imageUrl: '$_other/avatar.png',
        radius: 20,
        fallback: Text('AB'),
      ),
    );
    expect(requests, isEmpty);
    expect(find.text('AB'), findsOneWidget);
  });

  test('nomadhub: refused media includes HTTPS loopback', () async {
    await _doesNotFetch('https://127.0.0.1/photo.png');
  });

  test('nomadhub: refused media includes a CDN look-alike', () async {
    await _doesNotFetch('$_cdn.elsewhere.example/photo.png');
  });

  test('nomadhub: refused media includes cleartext on the CDN', () async {
    await _doesNotFetch('http://dwwgwmfqqjotj.cloudfront.net/avatar.png');
  });

  test('nomadhub: relay media does not follow an outside redirect', () async {
    final client = MockClient.streaming((request, _) async {
      expect(request.url.toString(), _relayImage);
      expect(request.followRedirects, isFalse);
      return http.StreamedResponse(
        const Stream.empty(),
        302,
        headers: {'location': _outsideImage},
      );
    });
    addTearDown(client.close);
    final provider = MediaImageProvider(
      url: _relayImage,
      auth: _auth(),
      client: client,
    );
    await expectLater(
      provider.loadEncodedBytes(cancel: Completer<void>().future),
      throwsA(isA<NetworkImageLoadException>()),
    );
  });

  test('relay media and the exact HTTPS avatar CDN still load', () async {
    final requests = <String>[];
    final client = MockClient((request) async {
      requests.add(request.url.toString());
      return http.Response.bytes(_png, 200);
    });
    addTearDown(client.close);
    const urls = [_relayImage, '$_cdn/avatar.png'];
    for (final url in urls) {
      final provider = MediaImageProvider(
        url: url,
        auth: _auth(),
        client: client,
      );
      expect(
        await provider.loadEncodedBytes(cancel: Completer<void>().future),
        _png,
      );
    }
    expect(requests, urls);
  });
}
