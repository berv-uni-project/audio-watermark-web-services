import 'package:audio_watermark/api/generated/audio_watermark_api.dart';
import 'package:audio_watermark/data/app_failure.dart';
import 'package:audio_watermark/data/watermark_repository.dart';
import 'package:audio_watermark/state/embed_flow.dart';
import 'package:audio_watermark/state/job_poller.dart';
import 'package:audio_watermark/state/providers.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'support/fakes.dart';

class FakeRepository implements WatermarkRepository {
  final uploads = <UploadKind>[];
  final idempotencyKeys = <String>[];
  final failures = <String, List<Object>>{};
  CapacityResponse capacityResult = capacity();
  final jobStates = <JobResponse>[];
  var jobPolls = 0;
  JobListResponse? history;
  UploadKind? failUploadOf;

  void failNext(String method, Object error) =>
      (failures[method] ??= []).add(error);

  void _maybeFail(String method) {
    final queue = failures[method];
    if (queue != null && queue.isNotEmpty) {
      throw queue.removeAt(0);
    }
  }

  @override
  Future<String> upload(UploadKind kind, PickedFile file) async {
    _maybeFail('upload');
    if (kind == failUploadOf) {
      throw const AppFailure(FailureKind.network, 'unreachable');
    }
    uploads.add(kind);
    return 'key-${kind.value}';
  }

  @override
  Future<CapacityResponse> estimateCapacity(CapacityRequest request) async {
    _maybeFail('capacity');
    return capacityResult;
  }

  @override
  Future<JobResponse> createJob({
    required String idempotencyKey,
    required CreateJobJobsPostRequest$Request request,
  }) async {
    idempotencyKeys.add(idempotencyKey);
    _maybeFail('createJob');
    return job();
  }

  @override
  Future<JobResponse> getJob(String id) async {
    _maybeFail('getJob');
    final index = jobPolls < jobStates.length ? jobPolls : jobStates.length - 1;
    jobPolls++;
    return jobStates[index];
  }

  @override
  Future<JobListResponse> listJobs({int? limit, int? offset}) async {
    _maybeFail('listJobs');
    return history!;
  }
}

EmbedInputs textInputs() => EmbedInputs(
  audio: pickedFile('a.wav'),
  audioDurationS: 30,
  payload: const TextPayload('hello'),
  watermarkKey: 'secret-key-1',
);

void main() {
  late FakeRepository repository;
  late FakeNetworkStatus network;
  late ProviderContainer container;
  var ids = 0;

  EmbedFlow flow() => container.read(embedFlowProvider.notifier);
  EmbedFlowState state() => container.read(embedFlowProvider);

  setUp(() {
    repository = FakeRepository()
      ..jobStates.addAll([
        job(),
        job(status: 'started'),
        job(status: 'finished'),
      ]);
    network = FakeNetworkStatus();
    ids = 0;
    container = ProviderContainer(
      overrides: [
        repositoryProvider.overrideWithValue(repository),
        networkStatusProvider.overrideWithValue(network),
        idGeneratorProvider.overrideWithValue(() => 'id-${++ids}'),
        pollingConfigProvider.overrideWithValue(
          PollingConfig(
            interval: const Duration(seconds: 1),
            maxDuration: const Duration(seconds: 5),
            delay: (_) async {},
          ),
        ),
      ],
    );
    addTearDown(container.dispose);
    container.listen(embedFlowProvider, (_, _) {});
  });

  test('embed is enabled only when the Payload fits', () async {
    flow().updateInputs(textInputs());
    expect(state().canEmbed, isFalse);

    repository.capacityResult = capacity(fits: false);
    await flow().estimateCapacity();
    expect(state().capacity!.fits, isFalse);
    expect(state().capacity!.minDurationS, 150);
    expect(state().canEmbed, isFalse);
    await flow().submit();
    expect(repository.uploads, isEmpty);

    repository.capacityResult = capacity();
    await flow().estimateCapacity();
    expect(state().canEmbed, isTrue);
  });

  test('submit uploads, creates the Job and polls to finished', () async {
    flow().updateInputs(
      EmbedInputs(
        audio: pickedFile('a.wav'),
        audioDurationS: 30,
        payload: ImagePayload(
          file: pickedFile('i.png'),
          width: 8,
          height: 8,
          imageMode: ImageMode.gray8,
        ),
        watermarkKey: 'secret-key-1',
      ),
    );
    await flow().estimateCapacity();
    final seenStatuses = <JobStatus>[];
    container.listen(embedFlowProvider, (_, next) {
      final j = next.job;
      if (j != null &&
          (seenStatuses.isEmpty || seenStatuses.last != j.status)) {
        seenStatuses.add(j.status);
      }
    });

    await flow().submit();

    expect(repository.uploads, [UploadKind.audio, UploadKind.image]);
    expect(state().stage, EmbedStage.finished);
    expect(state().job!.status, JobStatus.finished);
    expect(seenStatuses, [
      JobStatus.queued,
      JobStatus.started,
      JobStatus.finished,
    ]);
  });

  test('Reference_Mode uploads a reference image', () async {
    flow().updateInputs(
      EmbedInputs(
        audio: pickedFile('a.wav'),
        audioDurationS: 30,
        payload: ReferencePayload(file: pickedFile('i.png')),
        watermarkKey: 'secret-key-1',
      ),
    );
    await flow().estimateCapacity();
    await flow().submit();
    expect(repository.uploads, [UploadKind.audio, UploadKind.referenceImage]);
  });

  test('offline keeps the inputs and retry works after reconnecting', () async {
    final inputs = textInputs();
    flow().updateInputs(inputs);
    network.setOnline(false);
    await Future<void>.delayed(Duration.zero);
    expect(state().isOffline, isTrue);

    await flow().estimateCapacity();
    expect(state().failure!.kind, FailureKind.offline);
    expect(state().inputs, same(inputs));
    expect(state().canRetry, isTrue);

    network.setOnline(true);
    await Future<void>.delayed(Duration.zero);
    expect(state().isOffline, isFalse);
    expect(state().failure, isNull);
    expect(state().inputs, same(inputs));

    await flow().retry();
    expect(state().capacity, isNotNull);
  });

  test(
    'retry after an upload failure does not repeat finished uploads',
    () async {
      flow().updateInputs(
        EmbedInputs(
          audio: pickedFile('a.wav'),
          audioDurationS: 30,
          payload: ReferencePayload(file: pickedFile('i.png')),
          watermarkKey: 'secret-key-1',
        ),
      );
      await flow().estimateCapacity();
      repository.failUploadOf = UploadKind.referenceImage;

      await flow().submit();
      expect(state().failure!.kind, FailureKind.network);
      expect(repository.uploads, [UploadKind.audio]);

      repository.failUploadOf = null;
      await flow().retry();
      expect(repository.uploads, [UploadKind.audio, UploadKind.referenceImage]);
      expect(state().stage, EmbedStage.finished);
    },
  );
  test(
    'retry after createJob fails reuses uploads and the idempotency key',
    () async {
      flow().updateInputs(textInputs());
      await flow().estimateCapacity();
      repository.failNext(
        'createJob',
        const AppFailure(FailureKind.server, 'down', statusCode: 503),
      );

      await flow().submit();
      expect(state().failure!.kind, FailureKind.server);
      expect(state().canRetry, isTrue);

      await flow().retry();
      expect(repository.uploads, [UploadKind.audio]);
      expect(repository.idempotencyKeys, ['id-1', 'id-1']);
      expect(state().stage, EmbedStage.finished);
    },
  );

  test('a polling failure resumes polling without a second Job', () async {
    flow().updateInputs(textInputs());
    await flow().estimateCapacity();
    repository.failNext(
      'getJob',
      const AppFailure(FailureKind.network, 'unreachable'),
    );

    await flow().submit();
    expect(state().failure!.kind, FailureKind.network);
    await flow().retry();

    expect(repository.idempotencyKeys, hasLength(1));
    expect(state().stage, EmbedStage.finished);
  });

  test(
    'a failed Job shows its message and a new submit makes a new Job',
    () async {
      repository.jobStates
        ..clear()
        ..add(
          JobResponse.fromJson(
            jobJson(
              status: 'failed',
              errorCode: 'insufficient_capacity',
              errorMessage: 'Audio is too short.',
            ),
          ),
        );
      flow().updateInputs(textInputs());
      await flow().estimateCapacity();

      await flow().submit();
      expect(state().failure!.message, 'Audio is too short.');
      expect(state().failure!.code, 'insufficient_capacity');
      expect(state().canRetry, isFalse);

      repository.jobStates
        ..clear()
        ..add(job(status: 'finished'));
      repository.jobPolls = 0;
      await flow().submit();
      expect(repository.idempotencyKeys, ['id-1', 'id-2']);
      expect(state().stage, EmbedStage.finished);
    },
  );

  test('polling gives up after the maximum duration and can resume', () async {
    repository.jobStates
      ..clear()
      ..add(job(status: 'started'));
    flow().updateInputs(textInputs());
    await flow().estimateCapacity();

    await flow().submit();
    expect(state().failure!.kind, FailureKind.timedOut);
    expect(state().canRetry, isTrue);

    repository.jobStates
      ..clear()
      ..add(job(status: 'finished'));
    repository.jobPolls = 0;
    await flow().retry();
    expect(state().stage, EmbedStage.finished);
  });

  test(
    'changing the inputs drops the capacity result and the failure',
    () async {
      flow().updateInputs(textInputs());
      await flow().estimateCapacity();
      expect(state().capacity, isNotNull);
      flow().updateInputs(textInputs().copyWith(profile: 'robust'));
      expect(state().capacity, isNull);
      expect(state().canEmbed, isFalse);
    },
  );

  group('job history', () {
    test('keeps the loaded list when a refresh fails', () async {
      repository.history = JobListResponse(
        items: [job(status: 'finished')],
        limit: 50,
        offset: 0,
      );
      final history = container.read(jobHistoryProvider.notifier);
      await history.refresh();
      expect(container.read(jobHistoryProvider).jobs, hasLength(1));

      repository.failNext(
        'listJobs',
        const AppFailure(FailureKind.network, 'unreachable'),
      );
      await history.refresh();
      final result = container.read(jobHistoryProvider);
      expect(result.jobs, hasLength(1));
      expect(result.failure!.kind, FailureKind.network);
    });
  });
}
