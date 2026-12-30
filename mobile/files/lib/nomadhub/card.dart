import 'package:buzz/features/channels/timeline_message.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:hooks_riverpod/hooks_riverpod.dart';

const _screen = MethodChannel('nomadhub/card');
int debugCardChecks = 0, debugCardBytes = 0;

// First run: an unimplemented button must fail the signed-event tests.
Widget? cardButton(WidgetRef ref, TimelineMessage row, String channel,
    {required bool live, bool thread = false, List<String>? debugBots}) => null;
