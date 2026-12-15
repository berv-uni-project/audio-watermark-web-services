import 'dart:async';
import 'dart:io' show SocketException;

import 'package:audio_watermark/api/generated/audio_watermark_api.dart';
import 'package:audio_watermark/auth/auth_tokens.dart';
import 'package:audio_watermark/data/app_failure.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

AppFailure failureOf(void Function() body) {
  try {
    body();
  } on AppFailure catch (e) {
    return e;
  }
  throw StateError('Expected an AppFailure.');
}

void main() {
  group('ApiResults', () {
    test('shows the API message and code', () {
      final failure = failureOf(
        () => ApiResults.createJob(
          CreateJobJobsPost403(
            const ErrorResponse(code: 'forbidden_key', message: 'Key refused.'),
          ),
        ),
      );
      expect(failure.kind, FailureKind.forbidden);
      expect(failure.message, 'Key refused.');
      expect(failure.code, 'forbidden_key');
      expect(failure.isRetryable, isFalse);
    });

    test('429 and 503 are retryable', () {
      final limited = failureOf(
        () => ApiResults.capacity(
          EstimateCapacityCapacityPost429(
            const ErrorResponse(code: 'rate_limited', message: 'Slow down.'),
          ),
        ),
      );
      final down = failureOf(
        () => ApiResults.createJob(
          CreateJobJobsPost503(
            const ErrorResponse(code: 'queue_down', message: 'Try later.'),
          ),
        ),
      );
      expect(limited.kind, FailureKind.rateLimited);
      expect(limited.isRetryable, isTrue);
      expect(down.kind, FailureKind.server);
      expect(down.isRetryable, isTrue);
    });

    test('422 keeps the field messages', () {
      final failure = failureOf(
        () => ApiResults.upload(
          CreateUploadUploadsPost422(
            const ValidationErrorResponse(
              code: 'validation_error',
              message: 'Invalid request.',
              errors: [FieldError(field: 'size', message: 'Must be positive.')],
            ),
          ),
        ),
      );
      expect(failure.kind, FailureKind.validation);
      expect(failure.fieldErrors, {'size': 'Must be positive.'});
    });

    test('returns the value on success', () {
      final response = ApiResults.getJob(
        GetJobJobsJobIdGet200(
          JobResponse.fromJson({
            'id': 'j',
            'job_type': 'embed',
            'status': 'finished',
            'status_url': '/jobs/j',
            'payload_type': 'text',
            'mode': 'embedded',
            'profile': 'standard',
            'algorithm_id': 'ss-v1',
            'algorithm_version': 1,
            'created_at': '2026-01-01T00:00:00Z',
          }),
        ),
      );
      expect(response.id, 'j');
    });
  });

  group('AppFailure.fromException', () {
    test('maps transport errors to network', () {
      for (final e in <Object>[
        const SocketException('down'),
        http.ClientException('closed'),
        TimeoutException('slow'),
      ]) {
        final failure = AppFailure.fromException(e);
        expect(failure.kind, FailureKind.network);
        expect(failure.isRetryable, isTrue);
      }
    });

    test('maps the generated client status error', () {
      final failure = AppFailure.fromException(
        http.ClientException('HTTP 502'),
      );
      expect(failure.kind, FailureKind.server);
      expect(failure.statusCode, 502);
    });

    test('maps auth exceptions', () {
      expect(
        AppFailure.fromException(const SignInRequiredException()).needsSignIn,
        isTrue,
      );
      final unavailable = AppFailure.fromException(
        const AuthUnavailableException('offline'),
      );
      expect(unavailable.kind, FailureKind.authUnavailable);
      expect(unavailable.isRetryable, isTrue);
    });

    test('maps unreadable responses', () {
      expect(
        AppFailure.fromException(const FormatException('bad')).kind,
        FailureKind.unexpectedResponse,
      );
    });
  });

  group('AppFailure.fromApi status mapping', () {
    const cases = <(int, FailureKind, bool)>[
      (401, FailureKind.signInRequired, false),
      (403, FailureKind.forbidden, false),
      (404, FailureKind.notFound, false),
      (413, FailureKind.tooLarge, false),
      (415, FailureKind.unsupportedFormat, false),
      (422, FailureKind.validation, false),
      (429, FailureKind.rateLimited, true),
      (500, FailureKind.server, true),
      (503, FailureKind.server, true),
      (400, FailureKind.unexpectedResponse, true),
    ];
    for (final (status, kind, retryable) in cases) {
      test('$status maps to ${kind.name}', () {
        final failure = AppFailure.fromApi(status);
        expect(failure.kind, kind);
        expect(failure.statusCode, status);
        expect(failure.isRetryable, retryable);
        expect(failure.message, isNotEmpty);
      });
    }

    test('401 asks the user to sign in', () {
      expect(AppFailure.fromApi(401).needsSignIn, isTrue);
    });

    test('an API message replaces the default for every status', () {
      for (final (status, _, _) in cases) {
        expect(
          AppFailure.fromApi(status, message: ' Custom. ').message,
          'Custom.',
        );
      }
    });
  });

  test('empty API message falls back to a default', () {
    final failure = AppFailure.fromApi(404, message: '  ');
    expect(failure.message, isNotEmpty);
    expect(failure.kind, FailureKind.notFound);
  });
}
