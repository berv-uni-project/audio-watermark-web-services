import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'auth_tokens.dart';

/// Persistence for the token set. Production code uses [SecureTokenStore].
abstract interface class TokenStore {
  /// Returns the stored tokens, or null when none are stored or the value is unreadable.
  Future<AuthTokens?> read();

  Future<void> write(AuthTokens tokens);

  Future<void> clear();
}

/// Keeps tokens in the platform secure storage (Android Keystore, iOS Keychain).
class SecureTokenStore implements TokenStore {
  SecureTokenStore({FlutterSecureStorage? storage})
    : _storage = storage ?? const FlutterSecureStorage();

  static const storageKey = 'auth.tokens';

  final FlutterSecureStorage _storage;

  @override
  Future<AuthTokens?> read() async {
    final value = await _storage.read(key: storageKey);
    if (value == null) {
      return null;
    }
    try {
      return AuthTokens.decode(value);
    } on FormatException {
      await clear();
      return null;
    }
  }

  @override
  Future<void> write(AuthTokens tokens) =>
      _storage.write(key: storageKey, value: tokens.encode());

  @override
  Future<void> clear() => _storage.delete(key: storageKey);
}
