import 'package:buzz/extensions.dart';
import 'package:buzz_extension_api/buzz_extension_api.dart';
import 'package:buzz_extension_api/testing.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:plugin_platform_interface/plugin_platform_interface.dart';
import 'package:url_launcher_platform_interface/link.dart';
import 'package:url_launcher_platform_interface/url_launcher_platform_interface.dart';

class _Launcher extends UrlLauncherPlatform with MockPlatformInterfaceMixin {
  _Launcher() {
    final previous = UrlLauncherPlatform.instance;
    UrlLauncherPlatform.instance = this;
    addTearDown(() => UrlLauncherPlatform.instance = previous);
  }

  final launched = <(String, PreferredLaunchMode)>[];
  var fails = false;

  @override
  LinkDelegate? get linkDelegate => null;

  @override
  Future<bool> launchUrl(String url, LaunchOptions options) async {
    launched.add((url, options.mode));
    if (fails) throw Exception('no browser');
    return true;
  }
}

List<ExtensionDestination> _destinations() => [
  for (final extension in buzzExtensions())
    ...extension.destinations(FakeExtensionHost()),
];

/// Stands for a chat: a tap opens the destination's page over it, as the app
/// does.
Future<void> _openDashboard(WidgetTester tester) async {
  final destination = _destinations().single;
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: Builder(
          builder: (context) => TextButton(
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => Scaffold(body: destination.builder(context)),
              ),
            ),
            child: const Text('chat'),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('chat'));
  await tester.pumpAndSettle();
}

const _tab = (
  'https://admin.nomadhouse.ai',
  PreferredLaunchMode.inAppBrowserView,
);

void main() {
  test('nomadhub: the only destination is Дашборд', () {
    expect([for (final d in _destinations()) d.label], ['Дашборд']);
  });

  testWidgets('nomadhub: Дашборд opens a browser tab over the chat', (
    tester,
  ) async {
    final launcher = _Launcher();
    await _openDashboard(tester);

    expect(launcher.launched, [_tab]);
    // Nothing of ours stays between the tab and the chat.
    expect(find.text('chat'), findsOneWidget);
  });

  testWidgets('nomadhub: a tab that did not open can be tried again', (
    tester,
  ) async {
    final launcher = _Launcher()..fails = true;
    await _openDashboard(tester);
    expect(find.text('Открыть дашборд'), findsOneWidget);

    launcher.fails = false;
    await tester.tap(find.text('Открыть дашборд'));
    await tester.pumpAndSettle();

    expect(launcher.launched, [_tab, _tab]);
    expect(find.text('chat'), findsOneWidget);
  });
}
