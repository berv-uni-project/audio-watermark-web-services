import 'dart:async';
import 'dart:io' show SocketException;

import 'package:http/http.dart' as http;

import '../api/generated/audio_watermark_api.dart';
import '../auth/auth_tokens.dart';

/// Why a request failed, in terms the UI can act on.
enum FailureKind {
  /// The device reports no connection. Set by the state layer, never by the repository.
  offline,

  /// A transport error: the server could not be reached or the connection dropped.
  network,
  signInRequired,

  /// A token refresh failed for a transient reason. The session is kept.
  authUnavailable,
  forbidden,
  notFound,
  tooLarge,
  unsupportedFormat,
  validation,
  rateLimited,
  server,
  uploadFailed,

  /// The Worker marked the Job `failed`. The same Job would fail again.
  jobFailed,

  /// The Job was still running when the app stopped waiting. Polling can resume.
  timedOut,
  unexpectedResponse,
}

/// A failed request. [message] is the API's own message when it sent one (Requirement 11.9).
class AppFailure implements Exception {
  const AppFailure(
    this.kind,
    this.message, {
    this.code,
    this.statusCode,
    this.fieldErrors = const {},
  });

  /// Maps a transport or auth exception. API error bodies go through [AppFailure.fromApi].
  factory AppFailure.fromException(Object error) {
    return switch (error) {
      AppFailure() => error,
      SignInRequiredException() => const AppFailure(
        FailureKind.signInRequired,
        'Please sign in to continue.',
      ),
      AuthUnavailableException() => const AppFailure(
        FailureKind.authUnavailable,
        'Could not refresh your session. Check your connection and try again.',
      ),
      http.ClientException(:final message) when _httpStatus(message) != null =>
        AppFailure.fromApi(_httpStatus(message)!),
      SocketException() ||
      http.ClientException() ||
      TimeoutException() => const AppFailure(
        FailureKind.network,
        'Could not reach the server. Check your connection and try again.',
      ),
      FormatException() || StateError() || TypeError() => const AppFailure(
        FailureKind.unexpectedResponse,
        'The server sent a response the app could not read.',
      ),
      _ => const AppFailure(
        FailureKind.unexpectedResponse,
        'Something went wrong. Try again.',
      ),
    };
  }

  /// Maps an HTTP status and the error body the API sent, if any.
  factory AppFailure.fromApi(
    int status, {
    String? code,
    String? message,
    Map<String, String> fieldErrors = const {},
  }) {
    final kind = switch (status) {
      401 => FailureKind.signInRequired,
      403 => FailureKind.forbidden,
      404 => FailureKind.notFound,
      413 => FailureKind.tooLarge,
      415 => FailureKind.unsupportedFormat,
      422 => FailureKind.validation,
      429 => FailureKind.rateLimited,
      >= 500 => FailureKind.server,
      _ => FailureKind.unexpectedResponse,
    };
    final apiMessage = (message != null && message.trim().isNotEmpty)
        ? message.trim()
        : null;
    return AppFailure(
      kind,
      apiMessage ?? _defaultMessage(kind),
      code: code,
      statusCode: status,
      fieldErrors: fieldErrors,
    );
  }

  final FailureKind kind;
  final String message;

  /// Stable machine code from the API, such as `insufficient_capacity`.
  final String? code;
  final int? statusCode;

  /// Field name to message, for validation errors.
  final Map<String, String> fieldErrors;

  /// Whether trying the same request again can succeed without the user changing anything.
  bool get isRetryable => switch (kind) {
    FailureKind.offline ||
    FailureKind.network ||
    FailureKind.authUnavailable ||
    FailureKind.rateLimited ||
    FailureKind.server ||
    FailureKind.uploadFailed ||
    FailureKind.timedOut ||
    FailureKind.unexpectedResponse => true,
    _ => false,
  };

  /// True when the user has to sign in before anything else works.
  bool get needsSignIn => kind == FailureKind.signInRequired;

  /// Returns a copy with another [kind], keeping the rest.
  AppFailure copyWithKind(FailureKind kind, String message) => AppFailure(
    kind,
    message,
    code: code,
    statusCode: statusCode,
    fieldErrors: fieldErrors,
  );

  @override
  String toString() => 'AppFailure($kind, $statusCode, $code)';
}

String _defaultMessage(FailureKind kind) => switch (kind) {
  FailureKind.signInRequired => 'Please sign in to continue.',
  FailureKind.forbidden => 'You are not allowed to do this.',
  FailureKind.notFound => 'The item was not found.',
  FailureKind.tooLarge => 'The file is too large.',
  FailureKind.unsupportedFormat => 'This file format is not supported.',
  FailureKind.validation => 'Some of the input is not valid.',
  FailureKind.rateLimited => 'Too many requests. Wait a moment and try again.',
  FailureKind.server => 'The service is unavailable right now. Try again soon.',
  _ => 'Something went wrong. Try again.',
};

int? _httpStatus(String message) {
  final match = RegExp(r'^HTTP (\d{3})$').firstMatch(message);
  return match == null ? null : int.parse(match.group(1)!);
}

/// Maps typed results of the generated client to a value or an [AppFailure].
///
/// Each function returns the success value or throws. The switches are exhaustive, so a new
/// status in the OpenAPI schema fails the build here after regeneration.
class ApiResults {
  const ApiResults._();

  static UploadResponse upload(CreateUploadUploadsPostResult result) =>
      switch (result) {
        CreateUploadUploadsPost200(:final value) => value,
        CreateUploadUploadsPost401(:final value) => _error(401, value),
        CreateUploadUploadsPost413(:final value) => _error(413, value),
        CreateUploadUploadsPost415(:final value) => _unsupported(value),
        CreateUploadUploadsPost422(:final value) => _validation(value),
        CreateUploadUploadsPost429(:final value) => _error(429, value),
      };

  static CapacityResponse capacity(EstimateCapacityCapacityPostResult result) =>
      switch (result) {
        EstimateCapacityCapacityPost200(:final value) => value,
        EstimateCapacityCapacityPost401(:final value) => _error(401, value),
        EstimateCapacityCapacityPost403(:final value) => _error(403, value),
        EstimateCapacityCapacityPost404(:final value) => _error(404, value),
        EstimateCapacityCapacityPost413(:final value) => _error(413, value),
        EstimateCapacityCapacityPost415(:final value) => _unsupported(value),
        EstimateCapacityCapacityPost422(:final value) => _validation(value),
        EstimateCapacityCapacityPost429(:final value) => _error(429, value),
      };

  static JobResponse createJob(CreateJobJobsPostResult result) =>
      switch (result) {
        CreateJobJobsPost200(:final value) => value,
        CreateJobJobsPost201(:final value) => value,
        CreateJobJobsPost401(:final value) => _error(401, value),
        CreateJobJobsPost403(:final value) => _error(403, value),
        CreateJobJobsPost404(:final value) => _error(404, value),
        CreateJobJobsPost413(:final value) => _error(413, value),
        CreateJobJobsPost415(:final value) => _unsupported(value),
        CreateJobJobsPost422(:final value) => _validation(value),
        CreateJobJobsPost429(:final value) => _error(429, value),
        CreateJobJobsPost503(:final value) => _error(503, value),
      };

  static JobResponse getJob(GetJobJobsJobIdGetResult result) =>
      switch (result) {
        GetJobJobsJobIdGet200(:final value) => value,
        GetJobJobsJobIdGet401(:final value) => _error(401, value),
        GetJobJobsJobIdGet404(:final value) => _error(404, value),
        GetJobJobsJobIdGet422() => throw const AppFailure(
          FailureKind.validation,
          'The job identifier is not valid.',
          statusCode: 422,
        ),
        GetJobJobsJobIdGet429(:final value) => _error(429, value),
      };

  static JobListResponse listJobs(ListJobsJobsGetResult result) =>
      switch (result) {
        ListJobsJobsGet200(:final value) => value,
        ListJobsJobsGet401(:final value) => _error(401, value),
        ListJobsJobsGet422(:final value) => _error(422, value),
        ListJobsJobsGet429(:final value) => _error(429, value),
      };

  static Never _error(int status, ErrorResponse body) =>
      throw AppFailure.fromApi(status, code: body.code, message: body.message);

  static Never _unsupported(UnsupportedFormatResponse body) =>
      throw AppFailure.fromApi(415, code: body.code, message: body.message);

  static Never _validation(ValidationErrorResponse body) =>
      throw AppFailure.fromApi(
        422,
        code: body.code,
        message: body.message,
        fieldErrors: {for (final e in body.errors) e.field: e.message},
      );
}
