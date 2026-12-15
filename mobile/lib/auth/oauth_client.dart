import 'package:flutter_appauth/flutter_appauth.dart';

import '../config/app_config.dart';
import 'auth_tokens.dart';

/// The refresh token was rejected by the authorization server (revoked, expired, reused).
class OAuthRejectedException implements Exception {
  const OAuthRejectedException(this.message);

  final String message;

  @override
  String toString() => 'OAuthRejectedException: $message';
}

/// The request failed for a reason that says nothing about the session, such as no network.
class OAuthTransientException implements Exception {
  const OAuthTransientException(this.message);

  final String message;

  @override
  String toString() => 'OAuthTransientException: $message';
}

/// Talks to Auth0. Wrapped so the auth service can be tested with a fake.
abstract interface class OAuthClient {
  /// Runs hosted login (Authorization Code with PKCE) and exchanges the code.
  ///
  /// Throws [SignInCancelledException] when the user closes the login page and
  /// [OAuthTransientException] for other failures.
  Future<AuthTokens> signIn();

  /// Exchanges [refreshToken] for new tokens. If the server does not rotate the refresh
  /// token, the returned tokens keep [refreshToken].
  ///
  /// Throws [OAuthRejectedException] when the server rejects the refresh token and
  /// [OAuthTransientException] for other failures.
  Future<AuthTokens> refresh(String refreshToken);
}

/// [OAuthClient] backed by `flutter_appauth`. AppAuth generates the PKCE verifier and
/// challenge and uses the system browser session.
class AppAuthOAuthClient implements OAuthClient {
  AppAuthOAuthClient(this._config, {FlutterAppAuth? appAuth})
    : _appAuth = appAuth ?? const FlutterAppAuth();

  /// `offline_access` makes Auth0 return a refresh token.
  static const scopes = ['openid', 'profile', 'email', 'offline_access'];

  static const _rejectingErrors = {
    FlutterAppAuthOAuthError.invalidGrant,
    FlutterAppAuthOAuthError.invalidClient,
    FlutterAppAuthOAuthError.unauthorizedClient,
  };

  final AppConfig _config;
  final FlutterAppAuth _appAuth;

  @override
  Future<AuthTokens> signIn() async {
    try {
      final response = await _appAuth.authorizeAndExchangeCode(
        AuthorizationTokenRequest(
          _config.auth0ClientId,
          _config.auth0RedirectUri,
          issuer: _config.auth0Issuer,
          scopes: scopes,
          additionalParameters: {'audience': _config.auth0Audience},
        ),
      );
      return _toTokens(response, previousRefreshToken: null);
    } on FlutterAppAuthUserCancelledException {
      throw const SignInCancelledException();
    } on OAuthTransientException {
      rethrow;
    } on Exception catch (e) {
      throw OAuthTransientException('Sign-in failed: ${e.runtimeType}');
    }
  }

  @override
  Future<AuthTokens> refresh(String refreshToken) async {
    try {
      final response = await _appAuth.token(
        TokenRequest(
          _config.auth0ClientId,
          _config.auth0RedirectUri,
          issuer: _config.auth0Issuer,
          refreshToken: refreshToken,
          scopes: scopes,
        ),
      );
      return _toTokens(response, previousRefreshToken: refreshToken);
    } on FlutterAppAuthPlatformException catch (e) {
      final error = e.platformErrorDetails.error;
      if (_rejectingErrors.contains(error)) {
        throw OAuthRejectedException('Refresh token rejected: $error');
      }
      throw OAuthTransientException('Token refresh failed: ${e.code}');
    } on OAuthRejectedException {
      rethrow;
    } on Exception catch (e) {
      throw OAuthTransientException('Token refresh failed: ${e.runtimeType}');
    }
  }

  AuthTokens _toTokens(
    TokenResponse response, {
    required String? previousRefreshToken,
  }) {
    final accessToken = response.accessToken;
    final expiry = response.accessTokenExpirationDateTime;
    if (accessToken == null || expiry == null) {
      // A 200 response without an access token means the grant is unusable.
      throw const OAuthRejectedException('Token response has no access token.');
    }
    return AuthTokens(
      accessToken: accessToken,
      accessTokenExpiry: expiry,
      refreshToken: response.refreshToken ?? previousRefreshToken,
      idToken: response.idToken,
    );
  }
}
