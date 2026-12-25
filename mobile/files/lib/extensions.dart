import 'package:buzz_extension_api/buzz_extension_api.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

/// NomadHub's extensions, in navigation order. This file replaces upstream's
/// empty registry, its build-time extension seam.
List<BuzzExtension> buzzExtensions() => const [_Dashboard()];

final _dashboard = Uri.parse('https://admin.nomadhouse.ai');

final class _Dashboard extends BuzzExtension {
  const _Dashboard();

  @override
  String get id => 'nomadhouse.dashboard';

  @override
  List<ExtensionDestination> destinations(ExtensionHost host) => const [
    ExtensionDestination(
      id: 'dashboard',
      label: 'Дашборд',
      icon: Icons.dashboard_outlined,
      builder: _page,
    ),
  ];
}

Widget _page(BuildContext context) => const _DashboardPage();

/// Opens the dashboard in the system's browser tab, which has its own sign-in,
/// and leaves. The button stays only when the tab did not open.
class _DashboardPage extends StatefulWidget {
  const _DashboardPage();

  @override
  State<_DashboardPage> createState() => _DashboardPageState();
}

class _DashboardPageState extends State<_DashboardPage> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _open());
  }

  Future<void> _open() async {
    var opened = false;
    try {
      opened = await launchUrl(_dashboard, mode: LaunchMode.inAppBrowserView);
    } catch (error) {
      debugPrint('Dashboard did not open: $error');
    }
    if (!opened || !mounted) return;
    // Removed, not popped: something else may have opened on top meanwhile.
    final route = ModalRoute.of(context);
    if (route != null && route.isActive) route.navigator?.removeRoute(route);
  }

  @override
  Widget build(BuildContext context) => Center(
    child: FilledButton(
      onPressed: _open,
      child: const Text('Открыть дашборд'),
    ),
  );
}
