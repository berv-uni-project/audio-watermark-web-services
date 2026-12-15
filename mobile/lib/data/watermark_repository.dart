import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../api/generated/audio_watermark_api.dart';
import '../auth/auth_service.dart';
import 'app_failure.dart';

/// A file chosen by the user, held in memory.
class PickedFile {
  const PickedFile({required this.name, required this.bytes, this.contentType});

  final String name;
  final Uint8List bytes;
  final String? contentType;

  int get size => bytes.length;
}

/// What the app needs from the API. Every method throws [AppFailure] and nothing else.
abstract interface class WatermarkRepository {
  /// Asks for a pre-signed URL, then PUTs [file] to it. Returns the storage key.
  Future<String> upload(UploadKind kind, PickedFile file);

  Future<CapacityResponse> estimateCapacity(CapacityRequest request);

  /// [idempotencyKey] makes a repeat return the first Job, so a retry after a lost
  /// response does not create a second one.
  Future<JobResponse> createJob({
    required String idempotencyKey,
    required CreateJobJobsPostRequest$Request request,
  });

  Future<JobResponse> getJob(String id);

  Future<JobListResponse> listJobs({int? limit, int? offset});
}

/// [WatermarkRepository] over the generated client. It depends on [AuthService] only through
/// the interface and fetches a fresh token for every call.
class HttpWatermarkRepository implements WatermarkRepository {
  HttpWatermarkRepository({
    required this.baseUrl,
    required this.auth,
    required this.client,
    this.uploadTimeout = const Duration(minutes: 10),
  });

  final Uri baseUrl;
  final AuthService auth;
  final http.Client client;

  /// Upper bound for one PUT to the object store.
  final Duration uploadTimeout;

  Future<T> _call<T>(Future<T> Function(AudioWatermarkApi api) body) async {
    try {
      final token = await auth.getValidAccessToken();
      final api = AudioWatermarkApi(
        client,
        baseUrl: baseUrl,
        prepareRequest: (request, _) =>
            request.headers['Authorization'] = 'Bearer $token',
      );
      return await body(api);
    } on Object catch (e) {
      throw AppFailure.fromException(e);
    }
  }

  @override
  Future<String> upload(UploadKind kind, PickedFile file) async {
    final target = await _call(
      (api) async => ApiResults.upload(
        await api.uploads.createUploadUploadsPost(
          body: UploadRequest(
            kind: kind,
            size: file.size,
            contentType: file.contentType,
            filename: file.name,
          ),
        ),
      ),
    );
    try {
      // The pre-signed URL carries its own authorisation. Send the headers the API gave
      // back unchanged and never add the bearer token.
      final response = await client
          .put(
            Uri.parse(target.uploadUrl),
            headers: target.headers,
            body: file.bytes,
          )
          .timeout(uploadTimeout);
      if (response.statusCode < 200 || response.statusCode >= 300) {
        throw AppFailure(
          FailureKind.uploadFailed,
          'Uploading ${file.name} failed. Try again.',
          statusCode: response.statusCode,
        );
      }
    } on Object catch (e) {
      throw AppFailure.fromException(e);
    }
    return target.key;
  }

  @override
  Future<CapacityResponse> estimateCapacity(CapacityRequest request) => _call(
    (api) async => ApiResults.capacity(
      await api.capacity.estimateCapacityCapacityPost(body: request),
    ),
  );

  @override
  Future<JobResponse> createJob({
    required String idempotencyKey,
    required CreateJobJobsPostRequest$Request request,
  }) => _call(
    (api) async => ApiResults.createJob(
      await api.jobs.createJobJobsPost(
        idempotencyKey: idempotencyKey,
        body: request,
      ),
    ),
  );

  @override
  Future<JobResponse> getJob(String id) => _call(
    (api) async =>
        ApiResults.getJob(await api.jobs.getJobJobsJobIdGet(jobId: id)),
  );

  @override
  Future<JobListResponse> listJobs({int? limit, int? offset}) => _call(
    (api) async => ApiResults.listJobs(
      await api.jobs.listJobsJobsGet(limit: limit, offset: offset),
    ),
  );
}
