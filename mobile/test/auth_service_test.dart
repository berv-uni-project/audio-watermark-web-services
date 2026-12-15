import 'package:audio_watermark/auth/auth_service.dart';
import 'package:audio_watermark/auth/auth_tokens.dart';
import 'package:audio_watermark/auth/oauth_client.dart';
import 'package:audio_watermark/auth/token_store.dart';
import 'package:flutter_test/flutter_test.dart';

class FakeTokenStore implements TokenStore {
  AuthTokens? value;

  @override
  Future<AuthTokens?> read() async => value;

  @override
  Future<void> write(AuthTokens tokens) async => value = tokens;

  @override
  Future<void> clear() async => value = null;
}

class FakeOAuthClient implements OAuthClient {
  FakeOAuthClient(this.now);

  final DateTime now;
  Object? refreshError;
  Object? signInError;
  int refreshCalls = 0;
  String? lastRefreshToken;

  @override
  Future<AuthTokens> signIn() async {
    final error = signInError;
    if (error != null) {
      throw error;
    }
    return AuthTokens(
      accessToken: 'signed-in',
      accessTokenExpiry: now.add(const Duration(hours: 1)),
      refreshToken: 'refresh-1',
    );
  }

  @override
  Future<AuthTokens> refresh(String refreshToken) async {
    refreshCalls++;
    lastRefreshToken = refreshToken;
    await Future<void>.delayed(Duration.zero);
    final error = refreshError;
    if (error != null) {
      throw error;
    }
    return AuthTokens(
      accessToken: 'refreshed-$refreshCalls',
      accessTokenExpiry: now.add(const Duration(hours: 1)),
      refreshToken: 'refresh-2',
    );
  }
}

void main() {
  final now = DateTime.utc(2030, 1, 1, 12);
  late FakeTokenStore store;
  late FakeOAuthClient oauth;
  late DefaultAuthService service;

  AuthTokens tokens({
    required Duration expiresIn,
    String? refresh = 'refresh-0',
  }) => AuthTokens(
    accessToken: 'stored',
    accessTokenExpiry: now.add(expiresIn),
    refreshToken: refresh,
  );

  setUp(() {
    store = FakeTokenStore();
    oauth = FakeOAuthClient(now);
    service = DefaultAuthService(
      oauthClient: oauth,
      tokenStore: store,
      clock: () => now,
    );
  });

  test('signIn stores the tokens and reports signedIn', () async {
    await service.signIn();

    expect(service.status, AuthStatus.signedIn);
    expect(store.value?.refreshToken, 'refresh-1');
    expect(await service.getValidAccessToken(), 'signed-in');
  });

  test('a cancelled sign-in leaves the state unchanged', () async {
    oauth.signInError = const SignInCancelledException();

    await expectLater(
      service.signIn(),
      throwsA(isA<SignInCancelledException>()),
    );
    expect(store.value, isNull);
  });

  test(
    'returns a stored token that is still valid without refreshing',
    () async {
      store.value = tokens(expiresIn: const Duration(minutes: 10));

      expect(await service.getValidAccessToken(), 'stored');
      expect(oauth.refreshCalls, 0);
    },
  );

  test('refreshes silently when the token is expired', () async {
    store.value = tokens(expiresIn: const Duration(minutes: -1));

    expect(await service.getValidAccessToken(), 'refreshed-1');
    expect(oauth.lastRefreshToken, 'refresh-0');
    expect(store.value?.refreshToken, 'refresh-2');
    expect(service.status, AuthStatus.signedIn);
  });

  test('refreshes when the token expires within the skew', () async {
    store.value = tokens(expiresIn: const Duration(seconds: 30));

    expect(await service.getValidAccessToken(), 'refreshed-1');
  });

  test('concurrent callers share one refresh', () async {
    store.value = tokens(expiresIn: const Duration(minutes: -1));

    final results = await Future.wait([
      service.getValidAccessToken(),
      service.getValidAccessToken(),
      service.getValidAccessToken(),
    ]);

    expect(results, everyElement('refreshed-1'));
    expect(oauth.refreshCalls, 1);
  });

  test('a rejected refresh clears the session and requires sign-in', () async {
    store.value = tokens(expiresIn: const Duration(minutes: -1));
    oauth.refreshError = const OAuthRejectedException('invalid_grant');
    final statuses = <AuthStatus>[];
    service.statusChanges.listen(statuses.add);

    await expectLater(
      service.getValidAccessToken(),
      throwsA(isA<SignInRequiredException>()),
    );
    await Future<void>.delayed(Duration.zero);

    expect(service.status, AuthStatus.signInRequired);
    expect(statuses, [AuthStatus.signInRequired]);
    expect(store.value, isNull);
  });

  test('an expired token without a refresh token requires sign-in', () async {
    store.value = tokens(expiresIn: const Duration(minutes: -1), refresh: null);

    await expectLater(
      service.getValidAccessToken(),
      throwsA(isA<SignInRequiredException>()),
    );
    expect(oauth.refreshCalls, 0);
    expect(service.status, AuthStatus.signInRequired);
  });

  test('a transient refresh failure keeps the session', () async {
    store.value = tokens(expiresIn: const Duration(minutes: -1));
    oauth.refreshError = const OAuthTransientException('offline');

    await expectLater(
      service.getValidAccessToken(),
      throwsA(isA<AuthUnavailableException>()),
    );
    expect(store.value?.refreshToken, 'refresh-0');

    oauth.refreshError = null;
    expect(await service.getValidAccessToken(), 'refreshed-2');
  });

  test('no stored tokens requires sign-in', () async {
    await expectLater(
      service.getValidAccessToken(),
      throwsA(isA<SignInRequiredException>()),
    );
    expect(service.status, AuthStatus.signedOut);
  });

  test('restore reads stored tokens', () async {
    expect(service.status, AuthStatus.unknown);
    store.value = tokens(expiresIn: const Duration(hours: 1));

    await service.restore();

    expect(service.status, AuthStatus.signedIn);
  });

  test('signOut clears the stored tokens', () async {
    await service.signIn();

    await service.signOut();

    expect(store.value, isNull);
    expect(service.status, AuthStatus.signedOut);
    await expectLater(
      service.getValidAccessToken(),
      throwsA(isA<SignInRequiredException>()),
    );
  });

  test('AuthTokens round-trips through encode and decode', () {
    final original = tokens(expiresIn: const Duration(hours: 1));

    final decoded = AuthTokens.decode(original.encode());

    expect(decoded.accessToken, original.accessToken);
    expect(decoded.accessTokenExpiry, original.accessTokenExpiry);
    expect(decoded.refreshToken, original.refreshToken);
    expect(() => AuthTokens.decode('[]'), throwsFormatException);
  });
}
