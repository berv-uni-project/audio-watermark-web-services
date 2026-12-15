import 'package:flutter/services.dart' show appFlavor;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'auth/auth_service.dart';
import 'auth/oauth_client.dart';
import 'auth/token_store.dart';
import 'config/app_config.dart';
import 'data/file_service.dart';
import 'data/watermark_repository.dart';
import 'state/providers.dart';
import 'ui/app_theme.dart';
import 'ui/home_screen.dart';
import 'ui/sign_in_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  AppConfig? config;
  ConfigurationException? error;
  try {
    config = AppConfig.fromEnvironment(flavor: appFlavor);
  } on ConfigurationException catch (e) {
    error = e;
  }
  if (config == null) {
    runApp(MainApp(error: error));
    return;
  }
  final client = http.Client();
  final auth = DefaultAuthService(
    oauthClient: AppAuthOAuthClient(config),
    tokenStore: SecureTokenStore(),
  );
  await auth.restore();
  runApp(
    ProviderScope(
      overrides: [
        authServiceProvider.overrideWithValue(auth),
        repositoryProvider.overrideWithValue(
          HttpWatermarkRepository(
            baseUrl: Uri.parse(config.apiBaseUrl),
            auth: auth,
            client: client,
          ),
        ),
        fileServiceProvider.overrideWithValue(
          DeviceFileService(client: client),
        ),
      ],
      child: MainApp(config: config),
    ),
  );
}

/// Root widget. Shows the configuration error, or the sign-in or home screen by auth status.
class MainApp extends StatelessWidget {
  const MainApp({super.key, this.config, this.error});

  final AppConfig? config;
  final ConfigurationException? error;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Audio Watermark',
      theme: buildLightTheme(),
      darkTheme: buildDarkTheme(),
      themeMode: ThemeMode.system,
      home: error != null
          ? Scaffold(
              body: Center(
                child: Text(error!.message, textAlign: TextAlign.center),
              ),
            )
          : _AuthGate(title: 'Audio Watermark (${config!.flavor.name})'),
    );
  }
}

class _AuthGate extends ConsumerWidget {
  const _AuthGate({required this.title});

  final String title;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final auth = ref.watch(authServiceProvider);
    return StreamBuilder<AuthStatus>(
      stream: auth.statusChanges,
      initialData: auth.status,
      builder: (context, snapshot) {
        final status = snapshot.data ?? auth.status;
        if (status == AuthStatus.signedIn) {
          return const HomeScreen();
        }
        return SignInScreen(status: status, title: title);
      },
    );
  }
}
