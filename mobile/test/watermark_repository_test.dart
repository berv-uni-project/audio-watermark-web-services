import 'dart:convert';
import 'dart:io' show SocketException;

import 'package:audio_watermark/api/generated/audio_watermark_api.dart';
import 'package:audio_watermark/auth/auth_tokens.dart';
import 'package:audio_watermark/data/app_failure.dart';
import 'package:audio_watermark/data/watermark_repository.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'support/fakes.dart';

http.Response json(int status, Object body) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json'},
);

void main() {
  final base = Uri.parse('https://api.test');
  late FakeAuthService auth;
  late List<http.BaseRequest> seen;

  HttpWatermarkRepository repo(
    Future<http.Response> Function(http.Request) handler,
  ) {
    seen = [];
    return HttpWatermarkRepository(
      baseUrl: base,
      auth: auth,
      client: MockClient((request) async {
        seen.add(request);
        return handler(request);
      }),
    );
  }

  setUp(() => auth = FakeAuthService());

  test('upload requests a URL, then PUTs without the bearer token', () async {
    final repository = repo((request) async {
      if (request.url.host == 'api.test') {
        return json(200, {
          'key': 'uploads/u1/a.wav',
          'upload_url': 'https://store.test/a?sig=1',
          'method': 'PUT',
          'headers': {'Content-Type': 'audio/wav'},
          'expires_in': 300,
        });
      }
      return http.Response('', 200);
    });

    final key = await repository.upload(UploadKind.audio, pickedFile('a.wav'));

    expect(key, 'uploads/u1/a.wav');
    expect(seen, hasLength(2));
    expect(seen[0].headers['Authorization'], 'Bearer token-1');
    final put = seen[1] as http.Request;
    expect(put.method, 'PUT');
    expect(put.url.host, 'store.test');
    expect(put.headers['Authorization'], isNull);
    expect(put.headers['Content-Type'], 'audio/wav');
    expect(put.bodyBytes, [1, 2, 3]);
  });

  test('a failed PUT is an upload failure that can be retried', () async {
    final repository = repo((request) async {
      if (request.url.host == 'api.test') {
        return json(200, {
          'key': 'k',
          'upload_url': 'https://store.test/a',
          'headers': <String, String>{},
          'expires_in': 300,
        });
      }
      return http.Response('denied', 403);
    });

    await expectLater(
      repository.upload(UploadKind.audio, pickedFile('a.wav')),
      throwsA(
        isA<AppFailure>()
            .having((f) => f.kind, 'kind', FailureKind.uploadFailed)
            .having((f) => f.isRetryable, 'retryable', isTrue),
      ),
    );
  });

  test('upload shows the API message for 413', () async {
    final repository = repo(
      (_) async => json(413, {'code': 'too_large', 'message': 'Max 50 MB.'}),
    );
    await expectLater(
      repository.upload(UploadKind.audio, pickedFile('a.wav')),
      throwsA(
        isA<AppFailure>()
            .having((f) => f.kind, 'kind', FailureKind.tooLarge)
            .having((f) => f.message, 'message', 'Max 50 MB.'),
      ),
    );
  });

  test('estimateCapacity parses the response', () async {
    final repository = repo(
      (_) async => json(200, {
        'profile': 'standard',
        'duration_s': 30,
        'capacity_bits': 1000,
        'required_bits': 5000,
        'fits': false,
        'min_duration_s': 150,
      }),
    );
    final result = await repository.estimateCapacity(
      const CapacityRequest(
        audioDurationS: 30,
        payload: CapacityPayload(payloadType: PayloadType.text, byteLength: 5),
      ),
    );
    expect(result.fits, isFalse);
    expect(result.minDurationS, 150);
  });

  test('createJob sends the idempotency key and accepts 200 and 201', () async {
    final repository = repo((_) async => json(201, jobJson()));
    final result = await repository.createJob(
      idempotencyKey: 'abc',
      request: const EmbedRequest$Request(
        payloadType: PayloadType.text,
        audioKey: 'a',
        watermarkKey: '12345678',
        text: 'hi',
      ),
    );
    expect(result.id, 'job-1');
    expect(seen.single.headers['Idempotency-Key'], 'abc');
  });

  test('getJob and listJobs', () async {
    final repository = repo((request) async {
      if (request.url.path == '/jobs') {
        return json(200, {
          'items': [jobJson(status: 'finished')],
          'limit': 50,
          'offset': 0,
        });
      }
      return json(404, {'code': 'not_found', 'message': 'No such job.'});
    });
    final list = await repository.listJobs(limit: 50, offset: 0);
    expect(list.items.single.status, JobStatus.finished);
    await expectLater(
      repository.getJob('x'),
      throwsA(
        isA<AppFailure>().having((f) => f.kind, 'kind', FailureKind.notFound),
      ),
    );
  });

  test('transport errors become network failures', () async {
    final repository = repo((_) async => throw const SocketException('down'));
    await expectLater(
      repository.getJob('x'),
      throwsA(
        isA<AppFailure>().having((f) => f.kind, 'kind', FailureKind.network),
      ),
    );
  });

  test('sign-in problems from AuthService become failures', () async {
    final repository = repo((_) async => json(200, jobJson()));
    auth.error = const SignInRequiredException();
    await expectLater(
      repository.getJob('x'),
      throwsA(
        isA<AppFailure>().having((f) => f.needsSignIn, 'needsSignIn', true),
      ),
    );
    expect(seen, isEmpty);
  });
}
