import 'package:flutter/foundation.dart';

/// Build flavours. The name matches the `--flavor` value and the config file in `config/`.
enum AppFlavor {
  dev,
  staging,
  prod;

  static AppFlavor parse(String? value) {
    for (final flavor in AppFlavor.values) {
      if (flavor.name == value) {
        return flavor;
      }
    }
    throw ConfigurationException(
      'Unknown flavor "$value". Build with --flavor dev, staging or prod.',
    );
  }
}

/// Thrown when build-time configuration is missing or invalid.
class ConfigurationException implements Exception {
  const ConfigurationException(this.message);

  final String message;

  @override
  String toString() => 'ConfigurationException: $message';
}

/// Per-environment settings supplied at build time with
/// `--dart-define-from-file=config/<flavor>.json` (or individual `--dart-define` values).
///
/// Only public values belong here. The Auth0 application is a public PKCE client, so there is
/// no client secret. Never add one to the config files or to the bundle.
@immutable
class AppConfig {
  const AppConfig({
    required this.flavor,
    required this.apiBaseUrl,
    required this.auth0Domain,
    required this.auth0ClientId,
    required this.auth0Audience,
    required this.auth0RedirectUri,
  });

  /// Reads the values compiled in with `--dart-define`. Throws [ConfigurationException] when
  /// a value is missing or malformed.
  factory AppConfig.fromEnvironment({required String? flavor}) {
    return AppConfig.fromValues(
      flavor: flavor,
      apiBaseUrl: const String.fromEnvironment('API_BASE_URL'),
      auth0Domain: const String.fromEnvironment('AUTH0_DOMAIN'),
      auth0ClientId: const String.fromEnvironment('AUTH0_CLIENT_ID'),
      auth0Audience: const String.fromEnvironment('AUTH0_AUDIENCE'),
      auth0RedirectUri: const String.fromEnvironment('AUTH0_REDIRECT_URI'),
    );
  }

  /// Validates raw values. Separate from [AppConfig.fromEnvironment] so it can be tested.
  factory AppConfig.fromValues({
    required String? flavor,
    required String apiBaseUrl,
    required String auth0Domain,
    required String auth0ClientId,
    required String auth0Audience,
    required String auth0RedirectUri,
  }) {
    final parsedFlavor = AppFlavor.parse(flavor);
    final missing = <String, String>{
      'API_BASE_URL': apiBaseUrl,
      'AUTH0_DOMAIN': auth0Domain,
      'AUTH0_CLIENT_ID': auth0ClientId,
      'AUTH0_AUDIENCE': auth0Audience,
      'AUTH0_REDIRECT_URI': auth0RedirectUri,
    }.entries.where((e) => e.value.trim().isEmpty).map((e) => e.key).toList();
    if (missing.isNotEmpty) {
      throw ConfigurationException(
        'Missing build-time values: ${missing.join(', ')}. '
        'Pass --dart-define-from-file=config/${parsedFlavor.name}.json.',
      );
    }

    final api = Uri.tryParse(apiBaseUrl);
    if (api == null ||
        !api.hasAuthority ||
        !_isAllowedScheme(api, parsedFlavor)) {
      throw ConfigurationException(
        'API_BASE_URL must be an https URL (http is allowed only for dev): $apiBaseUrl',
      );
    }
    if (auth0Domain.contains('/') || auth0Domain.contains(':')) {
      throw const ConfigurationException(
        'AUTH0_DOMAIN must be a bare host name, for example tenant.eu.auth0.com.',
      );
    }

    return AppConfig(
      flavor: parsedFlavor,
      apiBaseUrl: apiBaseUrl.endsWith('/')
          ? apiBaseUrl.substring(0, apiBaseUrl.length - 1)
          : apiBaseUrl,
      auth0Domain: auth0Domain,
      auth0ClientId: auth0ClientId,
      auth0Audience: auth0Audience,
      auth0RedirectUri: auth0RedirectUri,
    );
  }

  final AppFlavor flavor;
  final String apiBaseUrl;
  final String auth0Domain;
  final String auth0ClientId;
  final String auth0Audience;
  final String auth0RedirectUri;

  /// Issuer URL used for OpenID discovery.
  String get auth0Issuer => 'https://$auth0Domain/';

  static bool _isAllowedScheme(Uri uri, AppFlavor flavor) =>
      uri.scheme == 'https' ||
      (uri.scheme == 'http' && flavor == AppFlavor.dev);
}
