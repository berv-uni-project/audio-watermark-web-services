import 'package:audio_watermark/config/app_config.dart';
import 'package:audio_watermark/main.dart';
import 'package:audio_watermark/state/providers.dart';
import 'package:audio_watermark/auth/auth_service.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'support/fakes.dart';

AppConfig _config() => AppConfig.fromValues(
  flavor: 'dev',
  apiBaseUrl: 'http://10.0.2.2:8000',
  auth0Domain: 'tenant.auth0.com',
  auth0ClientId: 'client',
  auth0Audience: 'aud',
  auth0RedirectUri: 'com.audiowatermark.audiowatermark.dev://callback',
);

void main() {
  testWidgets('shows the configuration error when build values are missing', (
    tester,
  ) async {
    await tester.pumpWidget(
      const MainApp(error: ConfigurationException('Missing build-time values')),
    );
    expect(find.textContaining('Missing build-time values'), findsOneWidget);
  });

  testWidgets('shows sign-in with the flavour when signed out', (tester) async {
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
    expect(find.text('Audio Watermark (dev)'), findsOneWidget);
    expect(find.text('Sign in'), findsOneWidget);
  });
}
