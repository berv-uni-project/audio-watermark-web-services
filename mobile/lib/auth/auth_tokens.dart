import 'dart:convert';

import 'package:flutter/foundation.dart';

/// The token set held for a signed-in user.
@immutable
class AuthTokens {
  const AuthTokens({
    required this.accessToken,
    required this.accessTokenExpiry,
    this.refreshToken,
    this.idToken,
  });

  factory AuthTokens.fromJson(Map<String, Object?> json) {
    final accessToken = json['access_token'];
    final expiry = json['access_token_expiry'];
    if (accessToken is! String || expiry is! String) {
      throw const FormatException('Stored tokens are malformed.');
    }
    return AuthTokens(
      accessToken: accessToken,
      accessTokenExpiry: DateTime.parse(expiry),
      refreshToken: json['refresh_token'] as String?,
      idToken: json['id_token'] as String?,
    );
  }

  /// Decodes the value written by [encode]. Throws [FormatException] when it is malformed.
  factory AuthTokens.decode(String value) {
    final decoded = jsonDecode(value);
    if (decoded is! Map<String, Object?>) {
      throw const FormatException('Stored tokens are malformed.');
    }
    return AuthTokens.fromJson(decoded);
  }

  final String accessToken;
  final DateTime accessTokenExpiry;
  final String? refreshToken;
  final String? idToken;

  /// True when the access token is expired or expires within [skew].
  bool isExpired(DateTime now, {Duration skew = Duration.zero}) =>
      !now.add(skew).isBefore(accessTokenExpiry);

  Map<String, Object?> toJson() => {
    'access_token': accessToken,
    'access_token_expiry': accessTokenExpiry.toUtc().toIso8601String(),
    'refresh_token': refreshToken,
    'id_token': idToken,
  };

  String encode() => jsonEncode(toJson());

  /// Never prints token values.
  @override
  String toString() => 'AuthTokens(expiry: $accessTokenExpiry)';
}

/// The user has to sign in again: nothing is stored, or the refresh token was rejected.
class SignInRequiredException implements Exception {
  const SignInRequiredException([this.message = 'Sign-in required.']);

  final String message;

  @override
  String toString() => 'SignInRequiredException: $message';
}

/// The user closed the hosted login page.
class SignInCancelledException implements Exception {
  const SignInCancelledException();

  @override
  String toString() => 'SignInCancelledException';
}

/// A token could not be obtained for a reason that does not invalidate the session, such as
/// no network. The stored tokens are kept, so the caller can retry later.
class AuthUnavailableException implements Exception {
  const AuthUnavailableException(this.message);

  final String message;

  @override
  String toString() => 'AuthUnavailableException: $message';
}
