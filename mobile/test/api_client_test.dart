import 'dart:convert';

import 'package:audio_watermark/api/generated/audio_watermark_api.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

// Checks that the generated client (Requirement 11.2) speaks the wire format of
// docs/openapi.yaml. The transport is package:http's in-memory client; the generated request
// encoding and response decoding run unchanged.

const _jobJson = <String, Object?>{
  'id': '3f1c2b9e-0000-4000-8000-000000000001',
  'job_type': 'embed',
  'status': 'queued',
  'status_url': '/jobs/3f1c2b9e-0000-4000-8000-000000000001',
  'payload_type': 'text',
  'mode': 'embedded',
  'profile': 'standard',
  'algorithm_id': 'ss',
  'algorithm_version': 1,
  'created_at': '2026-01-02T03:04:05Z',
};

AudioWatermarkApi _api(MockClientHandler handler) => AudioWatermarkApi(
  MockClient(handler),
  baseUrl: Uri.parse('https://api.example.test/'),
);

http.Response _json(Object body, int status) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json'},
);

void main() {
  test(
    'createJob encodes the embed body and decodes a 201 JobResponse',
    () async {
      late http.Request sent;
      final api = _api((request) async {
        sent = request;
        return _json(_jobJson, 201);
      });

      final result = await api.jobs.createJobJobsPost(
        idempotencyKey: 'key-1',
        body: const EmbedRequest$Request(
          payloadType: PayloadType.text,
          audioKey: 'uploads/a.wav',
          watermarkKey: 'secret-key',
          text: 'hello',
        ),
      );

      expect(sent.method, 'POST');
      expect(sent.url.toString(), 'https://api.example.test/jobs');
      expect(sent.headers['Idempotency-Key'], 'key-1');
      final body = jsonDecode(sent.body) as Map<String, Object?>;
      expect(body['job_type'], 'embed');
      expect(body['payload_type'], 'text');
      expect(body['audio_key'], 'uploads/a.wav');
      expect(body['text'], 'hello');

      final job = switch (result) {
        CreateJobJobsPost201(:final value) => value,
        _ => fail('expected 201, got $result'),
      };
      expect(job.status, JobStatus.queued);
      expect(job.jobType, JobType.embed);
      expect(job.algorithmVersion, 1);
      expect(job.createdAt, DateTime.utc(2026, 1, 2, 3, 4, 5));
    },
  );

  test(
    'error statuses decode into their typed ErrorResponse variant',
    () async {
      final api = _api(
        (_) async =>
            _json({'code': 'unauthorized', 'message': 'Missing token'}, 401),
      );

      final result = await api.jobs.getJobJobsJobIdGet(jobId: 'abc');

      final error = switch (result) {
        GetJobJobsJobIdGet401(:final value) => value,
        _ => fail('expected 401, got $result'),
      };
      expect(error.code, 'unauthorized');
      expect(error.message, 'Missing token');
    },
  );
}
