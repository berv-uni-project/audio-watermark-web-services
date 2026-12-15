import 'dart:convert';
import 'dart:io';

import 'package:audio_watermark/config/app_config.dart';
import 'package:flutter_test/flutter_test.dart';

AppConfig build({
  String? flavor = 'staging',
  String apiBaseUrl = 'https://api.example.invalid/',
  String domain = 'tenant.auth0.com',
  String clientId = 'client',
  String audience = 'aud',
  String redirect = 'com.audiowatermark.audiowatermark.staging://callback',
}) => AppConfig.fromValues(
  flavor: flavor,
  apiBaseUrl: apiBaseUrl,
  auth0Domain: domain,
  auth0ClientId: clientId,
  auth0Audience: audience,
  auth0RedirectUri: redirect,
);

void main() {
  group('AppConfig.fromValues', () {
    test('accepts valid values and strips a trailing slash', () {
      final config = build();
      expect(config.flavor, AppFlavor.staging);
      expect(config.apiBaseUrl, 'https://api.example.invalid');
      expect(config.auth0Issuer, 'https://tenant.auth0.com/');
    });

    test('rejects an unknown or missing flavor', () {
      expect(() => build(flavor: 'qa'), throwsA(isA<ConfigurationException>()));
      expect(() => build(flavor: null), throwsA(isA<ConfigurationException>()));
    });

    test('names every missing value', () {
      expect(
        () => build(clientId: '', audience: ' '),
        throwsA(
          isA<ConfigurationException>().having(
            (e) => e.message,
            'message',
            allOf(contains('AUTH0_CLIENT_ID'), contains('AUTH0_AUDIENCE')),
          ),
        ),
      );
    });

    test('allows http only for dev', () {
      expect(
        build(flavor: 'dev', apiBaseUrl: 'http://10.0.2.2:8000').apiBaseUrl,
        'http://10.0.2.2:8000',
      );
      expect(
        () => build(flavor: 'prod', apiBaseUrl: 'http://api.example.invalid'),
        throwsA(isA<ConfigurationException>()),
      );
    });

    test('rejects an Auth0 domain with a scheme', () {
      expect(
        () => build(domain: 'https://tenant.auth0.com'),
        throwsA(isA<ConfigurationException>()),
      );
    });
  });

  group('config files', () {
    const keys = {
      'API_BASE_URL',
      'AUTH0_DOMAIN',
      'AUTH0_CLIENT_ID',
      'AUTH0_AUDIENCE',
      'AUTH0_REDIRECT_URI',
    };

    for (final flavor in AppFlavor.values) {
      test('${flavor.name}.json has exactly the public keys and no secret', () {
        final json = jsonDecode(
          File('config/${flavor.name}.json').readAsStringSync(),
        ) as Map<String, dynamic>;
        expect(json.keys.toSet(), keys);
        expect(json.keys.any((k) => k.contains('SECRET')), isFalse);
      });
    }
  });
}
