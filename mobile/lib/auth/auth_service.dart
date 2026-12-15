import 'dart:async';

import 'auth_tokens.dart';
import 'oauth_client.dart';
import 'token_store.dart';

/// Where the user stands with sign-in.
enum AuthStatus {
  /// Stored tokens have not been read yet. Call [AuthService.restore].
  unknown,
  signedIn,
  signedOut,

  /// A refresh failed. The UI shows the sign-in prompt (Requirement 3.12).
  signInRequired,
}

/// What the rest of the app uses to get credentials. The repository layer depends on this
/// interface only, so it can be tested with a fake.
abstract interface class AuthService {
  AuthStatus get status;

  /// Emits every status change.
  Stream<AuthStatus> get statusChanges;

  /// Loads stored tokens and sets [status]. Call once at start-up.
  Future<void> restore();

  /// Opens Auth0 hosted login. Throws [SignInCancelledException] when the user backs out.
  Future<void> signIn();

  /// Returns an access token that is valid now, refreshing it silently when needed.
  ///
  /// Throws [SignInRequiredException] when the user has to sign in, and
  /// [AuthUnavailableException] when a refresh failed for a transient reason (the session is
  /// kept, so retrying later can succeed).
  Future<String> getValidAccessToken();

  /// Removes the local session.
  Future<void> signOut();
}

class DefaultAuthService implements AuthService {
  DefaultAuthService({
    required OAuthClient oauthClient,
    required TokenStore tokenStore,
    DateTime Function()? clock,
    this.refreshSkew = const Duration(seconds: 60),
  }) : _oauth = oauthClient,
       _store = tokenStore,
       _now = clock ?? DateTime.now;

  /// A token that expires within this window is refreshed before use.
  final Duration refreshSkew;

  final OAuthClient _oauth;
  final TokenStore _store;
  final DateTime Function() _now;
  final _controller = StreamController<AuthStatus>.broadcast();

  AuthStatus _status = AuthStatus.unknown;
  AuthTokens? _tokens;
  bool _loaded = false;
  Future<AuthTokens>? _refreshInFlight;

  @override
  AuthStatus get status => _status;

  @override
  Stream<AuthStatus> get statusChanges => _controller.stream;

  @override
  Future<void> restore() async {
    await _load();
    _setStatus(_tokens == null ? AuthStatus.signedOut : AuthStatus.signedIn);
  }

  @override
  Future<void> signIn() async {
    final tokens = await _oauth.signIn();
    await _store.write(tokens);
    _tokens = tokens;
    _loaded = true;
    _setStatus(AuthStatus.signedIn);
  }

  @override
  Future<String> getValidAccessToken() async {
    await _load();
    final tokens = _tokens;
    if (tokens == null) {
      _setStatus(AuthStatus.signedOut);
      throw const SignInRequiredException();
    }
    if (!tokens.isExpired(_now(), skew: refreshSkew)) {
      return tokens.accessToken;
    }
    // Concurrent callers share one refresh. Refresh tokens may rotate, so a second
    // parallel request with the old token could be rejected and end the session.
    final refreshed = await (_refreshInFlight ??= _refresh(tokens)
        .whenComplete(() => _refreshInFlight = null));
    return refreshed.accessToken;
  }

  @override
  Future<void> signOut() async {
    await _store.clear();
    _tokens = null;
    _loaded = true;
    _setStatus(AuthStatus.signedOut);
  }

  /// Stops the status stream. Call when the service is no longer used.
  Future<void> dispose() => _controller.close();

  Future<AuthTokens> _refresh(AuthTokens current) async {
    final refreshToken = current.refreshToken;
    if (refreshToken == null) {
      throw await _endSession('No refresh token is stored.');
    }
    try {
      final refreshed = await _oauth.refresh(refreshToken);
      await _store.write(refreshed);
      _tokens = refreshed;
      _setStatus(AuthStatus.signedIn);
      return refreshed;
    } on OAuthRejectedException catch (e) {
      throw await _endSession(e.message);
    } on OAuthTransientException catch (e) {
      throw AuthUnavailableException(e.message);
    }
  }

  /// Drops the dead session and asks the user to sign in again.
  Future<SignInRequiredException> _endSession(String reason) async {
    await _store.clear();
    _tokens = null;
    _setStatus(AuthStatus.signInRequired);
    return SignInRequiredException(reason);
  }

  Future<void> _load() async {
    if (_loaded) {
      return;
    }
    _tokens = await _store.read();
    _loaded = true;
  }

  void _setStatus(AuthStatus status) {
    if (_status == status) {
      return;
    }
    _status = status;
    if (!_controller.isClosed) {
      _controller.add(status);
    }
  }
}
