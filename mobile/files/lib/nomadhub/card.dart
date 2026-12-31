import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:buzz/features/channels/channel_identity_names_provider.dart';
import 'package:buzz/features/channels/channel_messages_provider.dart';
import 'package:buzz/features/channels/thread_replies_provider.dart';
import 'package:buzz/features/channels/timeline_message.dart';
import 'package:buzz/shared/crypto/event_signing.dart';
import 'package:buzz/shared/relay/nostr_models.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:hooks_riverpod/hooks_riverpod.dart';

import 'card_bots.dart';

const _screen = MethodChannel('nomadhub/card');
final _hex = RegExp(r'^[0-9a-f]{64}$');
final _controls = RegExp(r'[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]');
// Spaces, marks of direction and joining, and the letters that are drawn as nothing.
final _unseen = RegExp(r'[\p{Z}\p{Cc}\p{Cf}\p{Default_Ignorable_Code_Point}\u2800]', unicode: true);
var _opening = false; // a second tap before the screen is there is the same tap
@visibleForTesting int debugCardChecks = 0, debugCardBytes = 0;

// NostrEvent equality compares only ids. Bind a result to the object and all
// its signed fields, including the nested tag lists, until the feed drops it.
final _checks = Expando<({String json, bool valid})>();
bool _verified(NostrEvent event) {
  final json = jsonEncode(event.toJson());
  final last = _checks[event];
  if (last != null && last.json == json) return last.valid;
  if (kDebugMode) debugCardChecks++;
  var valid = false;
  try {
    verifiedNostrEventFromJson(json);
    valid = true;
  } catch (_) {}
  _checks[event] = (json: json, valid: valid);
  return valid;
}

typedef _Card = ({String signer, String html, int size, String sum});

_Card? _read(List<NostrEvent> events, TimelineMessage row, String channel, List<String> bots) {
  final original = events.where((e) => e.id == row.id).singleOrNull;
  if (original == null || original.kind != EventKind.streamMessage || !bots.contains(original.pubkey)) return null;
  final deleted = {
    for (final e in events)
      if (e.kind == EventKind.deletion || e.kind == EventKind.nip29DeleteEvent)
        for (final t in e.tags) if (t.length >= 2 && t.first == 'e') t[1].toLowerCase(),
  };
  if (deleted.contains(row.id)) return null;
  // Match the timeline's (created_at, id) order, including edits by an owner.
  NostrEvent? edit;
  for (final e in events) {
    if (e.kind != EventKind.streamMessageEdit || deleted.contains(e.id)) continue;
    final target = e.tags.where((t) => t.length >= 2 && t.first == 'e' && _hex.hasMatch(t[1].toLowerCase())).firstOrNull;
    if (target == null || target[1].toLowerCase() != row.id) continue;
    if (edit == null || e.createdAt > edit.createdAt ||
        (e.createdAt == edit.createdAt && e.id.compareTo(edit.id) > 0)) edit = e;
  }
  final current = edit ?? original;
  if (row.edited != (edit != null) || row.content != current.content) return null;
  late String payload;
  for (final e in [original, ?edit]) {
    if (e.pubkey != original.pubkey || e.channelId != channel ||
        e.tags.where((t) => t.firstOrNull == 'h').length != 1 ||
        e.tags.any((t) => t.firstOrNull == 'buzz:forward')) return null;
    final tag = e.tags.where((t) => t.firstOrNull == 'message-data').singleOrNull;
    if (tag == null || tag.length != 2 || tag[1].length > 32768 || utf8.encode(tag[1]).length > 32768) return null;
    payload = tag[1];
  }
  final data = jsonDecode(payload) as Map;
  if (data.length != 3 || data['schema'] != 'nomadhouse.card' || data['version'] != '1') return null;
  final p = data['payload'] as Map, heights = p['heights'] as Map;
  final size = p['size'] as int, picture = p['picture'] as String, sum = p['sha256'] as String;
  if (p.length != 6 || heights.length != 2 || (p['title'] as String).runes.length > 80 ||
      p['html'] is! String || size < 1 || size > 131072 || !_hex.hasMatch(sum) || !_hex.hasMatch(picture)) return null;
  for (final width in ['360', '720']) {
    final height = heights[width] as int;
    if (height < 120 || height > 2000) return null;
  }
  if (!current.tags.any((t) => t.firstOrNull == 'imeta' && t.contains('x $picture') && t.contains('m image/png'))) return null;
  if (!identical(row.tags, current.tags) && jsonEncode(row.tags) != jsonEncode(current.tags)) return null;
  if (!_verified(original) || (edit != null && !_verified(edit))) return null;
  return (signer: original.pubkey, html: p['html'] as String, size: size, sum: sum);
}

// Refuse excess output inside the decoder, before it can accumulate.
class _Limited implements Sink<List<int>> {
  _Limited(int size) : bytes = Uint8List(size);
  final Uint8List bytes;
  int used = 0;
  @override
  void add(List<int> chunk) {
    if (kDebugMode) debugCardBytes += chunk.length; // the refused chunk too
    if (used + chunk.length > bytes.length) throw const FormatException();
    bytes.setRange(used, used + chunk.length, chunk);
    used += chunk.length;
  }
  @override
  void close() {}
}

String _unpack(_Card card) {
  final packed = base64Decode(card.html);
  if (packed.length < 18 || packed[0] != 31 || packed[1] != 139 || base64Encode(packed) != card.html) {
    throw const FormatException();
  }
  final out = _Limited(card.size);
  final input = gzip.decoder.startChunkedConversion(out);
  for (var i = 0; i < packed.length; i += 64) {
    input.add(Uint8List.sublistView(packed, i, i + 64 < packed.length ? i + 64 : packed.length));
  }
  input.close();
  if (out.used != card.size || ByteData.sublistView(packed).getUint32(packed.length - 4, Endian.little) != card.size ||
      sha256.convert(out.bytes).toString() != card.sum) throw const FormatException();
  return utf8.decode(out.bytes);
}

Widget? cardButton(WidgetRef ref, TimelineMessage row, String channel,
    {required bool live, bool thread = false, List<String>? debugBots}) {
  final bots = kDebugMode && debugBots != null ? debugBots : cardBots;
  // In a thread somebody else's row must not even ask the relay for the replies.
  if (!live || defaultTargetPlatform != TargetPlatform.iOS || bots.isEmpty || (thread && !bots.contains(row.pubkey)) ||
      !row.tags.any((t) => t.firstOrNull == 'message-data')) return null;
  final feed = channelMessagesProvider(channel);
  _Card? read(bool watch) {
    try {
      final state = watch ? ref.watch(feed) : ref.read(feed);
      if (state.hasError || !ref.read(feed.notifier).hasLoadedHistory) return null;
      var events = state.requireValue;
      if (thread) {
        final replies = threadReplySourcesProvider(ThreadRepliesArgs(channelId: channel, rootId: row.rootId ?? row.id));
        final sources = watch ? ref.watch(replies) : ref.read(replies);
        if (!sources.relay.hasValue || sources.relay.hasError) return null;
        events = mergeThreadEventLists([...threadReplyLists(sources), events]);
      }
      return _read(events, row, channel, bots);
    } catch (_) {
      return null;
    }
  }

  if (read(true) == null) return null;
  final context = ref.context;
  return TextButton(
    child: const Row(mainAxisSize: MainAxisSize.min, children: [
      Icon(Icons.play_arrow_outlined), Flexible(child: Text('Открыть живую карточку')),
    ]),
    onPressed: () async {
      if (_opening) return;
      _opening = true;
      try {
        final card = read(false)!;
        final name = ref.read(channelIdentityNamesProvider(channel)).labelFor(card.signer); // as the feed shows it
        final clean = name.replaceAll(_unseen, '').isEmpty ? card.signer : name.replaceAll(_controls, '').trim();
        if (await _screen.invokeMethod<bool>('open', {
          'html': _unpack(card), 'bot': String.fromCharCodes(clean.runes.take(40)),
          'dark': Theme.of(context).brightness == Brightness.dark,
        }) == true) return;
      } catch (_) {} finally { _opening = false; }
      if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Карточка не открылась. Числа — на картинке в сообщении.')),
      );
    },
  );
}
