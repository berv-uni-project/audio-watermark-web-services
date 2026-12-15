import 'package:audio_watermark/auth/auth_service.dart';
import 'package:audio_watermark/config/app_config.dart';
import 'package:audio_watermark/main.dart';
import 'package:audio_watermark/state/providers.dart';
import 'package:audio_watermark/ui/app_theme.dart';
import 'package:audio_watermark/ui/embed_screen.dart';
import 'package:audio_watermark/ui/extract_screen.dart';
import 'package:audio_watermark/ui/result_actions.dart';
import 'package:audio_watermark/ui/sign_in_screen.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'support/fakes.dart';

AppConfig _config() => AppConfig.fromValues(
  flavor: 'dev',
  apiBaseUrl: 'http://10.0.2.2:8000',
  auth0Domain: 'tenant.auth0.com',
  auth0ClientId: 'client',
  auth0Audience: 'aud',
  auth0RedirectUri: 'com.audiowatermark.audiowatermark.dev://callback',
);

Future<void> _pumpApp(WidgetTester tester) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authServiceProvider.overrideWithValue(
          FakeAuthService()..status = AuthStatus.signedOut,
        ),
      ],
      child: MainApp(config: _config()),
    ),
  );
}

Future<void> _pumpScreen(WidgetTester tester, Widget screen) async {
  await tester.binding.setSurfaceSize(const Size(500, 1600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authServiceProvider.overrideWithValue(FakeAuthService()),
        fileServiceProvider.overrideWithValue(FakeFileService()),
        networkStatusProvider.overrideWithValue(FakeNetworkStatus()),
      ],
      child: MaterialApp(home: Scaffold(body: screen)),
    ),
  );
  await tester.pump();
}

void main() {
  group('themes', () {
    testWidgets('app offers light and dark themes and follows the system', (
      tester,
    ) async {
      await _pumpApp(tester);
      final app = tester.widget<MaterialApp>(find.byType(MaterialApp));
      expect(app.themeMode, ThemeMode.system);
      expect(app.theme!.brightness, Brightness.light);
      expect(app.darkTheme!.brightness, Brightness.dark);
      expect(buildLightTheme().colorScheme.brightness, Brightness.light);
      expect(buildDarkTheme().colorScheme.brightness, Brightness.dark);
    });

    testWidgets('uses the light theme when the system is light', (
      tester,
    ) async {
      tester.platformDispatcher.platformBrightnessTestValue = Brightness.light;
      addTearDown(tester.platformDispatcher.clearAllTestValues);
      await _pumpApp(tester);
      final context = tester.element(find.byType(SignInScreen));
      expect(Theme.of(context).brightness, Brightness.light);
    });

    testWidgets('uses the dark theme when the system is dark', (tester) async {
      tester.platformDispatcher.platformBrightnessTestValue = Brightness.dark;
      addTearDown(tester.platformDispatcher.clearAllTestValues);
      await _pumpApp(tester);
      final context = tester.element(find.byType(SignInScreen));
      expect(Theme.of(context).brightness, Brightness.dark);
    });
  });

  group('semantics', () {
    testWidgets('sign-in button is a labelled button', (tester) async {
      final handle = tester.ensureSemantics();
      await _pumpScreen(tester, const SignInScreen());
      expect(
        tester.getSemantics(find.widgetWithText(FilledButton, 'Sign in')),
        matchesSemantics(
          label: 'Sign in',
          isButton: true,
          isEnabled: true,
          hasEnabledState: true,
          hasTapAction: true,
          hasFocusAction: true,
          isFocusable: true,
        ),
      );
      handle.dispose();
    });

    testWidgets('picked file name is announced and the button stays '
        'tappable', (tester) async {
      final handle = tester.ensureSemantics();
      await _pumpScreen(tester, const ExtractScreen());
      await tester.tap(find.text('Choose audio file'));
      await tester.pumpAndSettle();
      final label = find.bySemanticsLabel(RegExp('Choose another file'));
      expect(label, findsOneWidget);
      final node = tester.getSemantics(label);
      expect(node.label, startsWith('Audio file '));
      expect(
        node,
        isSemantics(
          isButton: true,
          isEnabled: true,
          hasTapAction: true,
          hasFocusAction: true,
        ),
      );
      handle.dispose();
    });

    testWidgets('embed form controls have labels', (tester) async {
      final handle = tester.ensureSemantics();
      await _pumpScreen(tester, const EmbedScreen());
      expect(find.bySemanticsLabel('Choose audio file'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('Text to hide')), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('Watermark key')), findsOneWidget);
      expect(
        find.bySemanticsLabel(RegExp('Robustness profile')),
        findsOneWidget,
      );
      expect(find.bySemanticsLabel('Embed watermark'), findsOneWidget);
      handle.dispose();
    });

    testWidgets('extract form controls have labels', (tester) async {
      final handle = tester.ensureSemantics();
      await _pumpScreen(tester, const ExtractScreen());
      expect(find.bySemanticsLabel('Choose audio file'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('Watermark key')), findsOneWidget);
      expect(find.bySemanticsLabel('Extract watermark'), findsOneWidget);
      handle.dispose();
    });

    testWidgets('download and share name the file', (tester) async {
      final handle = tester.ensureSemantics();
      await _pumpScreen(
        tester,
        const ResultActions(downloadUrl: 'https://x/y', fileName: 'a.wav'),
      );
      expect(find.bySemanticsLabel('Download a.wav'), findsOneWidget);
      expect(find.bySemanticsLabel('Share a.wav'), findsOneWidget);
      handle.dispose();
    });
  });
}
