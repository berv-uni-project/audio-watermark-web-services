import 'package:audio_watermark/api/generated/audio_watermark_api.dart';
import 'package:audio_watermark/data/app_failure.dart';
import 'package:audio_watermark/state/extract_flow.dart';
import 'package:audio_watermark/state/job_poller.dart';
import 'package:audio_watermark/state/providers.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'embed_flow_test.dart' show FakeRepository;
import 'support/fakes.dart';

ExtractInputs inputs() =>
    ExtractInputs(audio: pickedFile('a.wav'), watermarkKey: 'secret-key-1');

void main() {
  late FakeRepository repository;
  late FakeNetworkStatus network;
  late ProviderContainer container;
  var ids = 0;

  ExtractFlow flow() => container.read(extractFlowProvider.notifier);
  ExtractFlowState state() => container.read(extractFlowProvider);

  setUp(() {
    repository = FakeRepository()
      ..jobStates.addAll([
        job(jobType: 'extract'),
        job(
          status: 'finished',
          jobType: 'extract',
          result: {
            'extract_status': 'verified',
            'ber_estimate': 0.02,
            'text': 'hello',
          },
        ),
      ]);
    network = FakeNetworkStatus();
    ids = 0;
    container = ProviderContainer(
      overrides: [
        repositoryProvider.overrideWithValue(repository),
        networkStatusProvider.overrideWithValue(network),
        idGeneratorProvider.overrideWithValue(() => 'id-${++ids}'),
        pollingConfigProvider.overrideWithValue(
          PollingConfig(delay: (_) async {}),
        ),
      ],
    );
    addTearDown(container.dispose);
    container.listen(extractFlowProvider, (_, _) {});
  });

  test('extract needs an audio file and a key', () {
    expect(state().canExtract, isFalse);
    flow().updateInputs(const ExtractInputs(watermarkKey: 'k'));
    expect(state().canExtract, isFalse);
    flow().updateInputs(inputs());
    expect(state().canExtract, isTrue);
  });

  test('submit uploads, creates the Job and exposes the outcome', () async {
    flow().updateInputs(inputs());
    await flow().submit();
    expect(repository.uploads, [UploadKind.audio]);
    expect(state().stage, ExtractStage.finished);
    final outcome = state().outcome!;
    expect(outcome.isVerified, isTrue);
    expect(outcome.ber, 0.02);
    expect(outcome.text, 'hello');
    expect(outcome.hasPayload, isTrue);
  });

  test('offline keeps the inputs and retry works after reconnecting', () async {
    final entered = inputs();
    flow().updateInputs(entered);
    network.setOnline(false);
    await Future<void>.delayed(Duration.zero);
    await flow().submit();
    expect(state().failure!.kind, FailureKind.offline);
    expect(state().inputs, same(entered));
    network.setOnline(true);
    await Future<void>.delayed(Duration.zero);
    expect(state().failure, isNull);
    await flow().submit();
    expect(state().stage, ExtractStage.finished);
  });

  test('retry after createJob fails reuses the upload and the key', () async {
    flow().updateInputs(inputs());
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
    expect(state().stage, ExtractStage.finished);
  });

  test('a non-retryable failure offers no retry', () async {
    flow().updateInputs(inputs());
    repository.failNext('upload', AppFailure.fromApi(415));
    await flow().submit();
    expect(state().failure!.kind, FailureKind.unsupportedFormat);
    expect(state().canRetry, isFalse);
  });

  test('changing the inputs drops the earlier result', () async {
    flow().updateInputs(inputs());
    await flow().submit();
    expect(state().outcome, isNotNull);
    flow().updateInputs(inputs());
    expect(state().outcome, isNull);
    expect(state().stage, ExtractStage.idle);
  });

  test('ExtractOutcome reads Reference_Mode and image results', () {
    final reference = ExtractOutcome.fromJob(
      job(
        status: 'finished',
        jobType: 'extract',
        result: {'extract_status': 'verified', 'reference_id': 'r1'},
        downloadUrl: 'https://x/i.png',
      ),
    );
    expect(reference.referenceId, 'r1');
    expect(reference.imageUrl, 'https://x/i.png');
    final image = ExtractOutcome.fromJob(
      job(
        status: 'finished',
        jobType: 'extract',
        result: {'image_width': 4, 'image_height': 2, 'image_mode': 'gray8'},
      ),
    );
    expect(image.imageWidth, 4);
    expect(image.hasPayload, isTrue);
    expect(image.isVerified, isFalse);
  });
}
