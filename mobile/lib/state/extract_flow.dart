import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/generated/audio_watermark_api.dart';
import '../data/app_failure.dart';
import '../data/watermark_repository.dart';
import 'providers.dart';

/// What the user entered for an extraction. It survives failures and going offline.
class ExtractInputs {
  const ExtractInputs({
    this.audio,
    this.watermarkKey = '',
    this.profile = 'standard',
    this.expected = PayloadType.text,
  });

  final PickedFile? audio;
  final String watermarkKey;
  final String profile;

  /// The Payload type the user expects to find.
  final PayloadType expected;

  bool get isComplete => audio != null && watermarkKey.isNotEmpty;

  ExtractInputs copyWith({
    PickedFile? audio,
    String? watermarkKey,
    String? profile,
    PayloadType? expected,
  }) => ExtractInputs(
    audio: audio ?? this.audio,
    watermarkKey: watermarkKey ?? this.watermarkKey,
    profile: profile ?? this.profile,
    expected: expected ?? this.expected,
  );
}

enum ExtractStage { idle, uploading, creatingJob, processing, finished }

/// What a finished extract Job found (Requirement 11.7).
class ExtractOutcome {
  const ExtractOutcome({
    this.status,
    this.ber,
    this.text,
    this.referenceId,
    this.imageWidth,
    this.imageHeight,
    this.imageMode,
    this.imageUrl,
  });

  factory ExtractOutcome.fromJob(JobResponse job) {
    final r = job.result ?? const <String, Object?>{};
    return ExtractOutcome(
      status: r['extract_status'] as String?,
      ber: (r['ber_estimate'] as num?)?.toDouble(),
      text: r['text'] as String?,
      referenceId: r['reference_id']?.toString(),
      imageWidth: r['image_width'] as int?,
      imageHeight: r['image_height'] as int?,
      imageMode: r['image_mode'] as String?,
      imageUrl: job.downloadUrl,
    );
  }

  /// The verification status, such as `verified`.
  final String? status;

  /// Estimated bit error rate, 0 to 1.
  final double? ber;
  final String? text;
  final String? referenceId;
  final int? imageWidth;
  final int? imageHeight;
  final String? imageMode;

  /// Time-limited URL of the stored image. The API sets it only when verified.
  final String? imageUrl;

  bool get isVerified => status == 'verified';
  bool get hasPayload =>
      text != null || referenceId != null || imageWidth != null;
}

class ExtractFlowState {
  const ExtractFlowState({
    this.inputs = const ExtractInputs(),
    this.stage = ExtractStage.idle,
    this.job,
    this.failure,
    this.isOffline = false,
  });

  final ExtractInputs inputs;
  final ExtractStage stage;
  final JobResponse? job;
  final AppFailure? failure;
  final bool isOffline;

  bool get isBusy =>
      stage != ExtractStage.idle && stage != ExtractStage.finished;
  bool get canExtract => !isBusy && inputs.isComplete;
  bool get canRetry => failure != null && failure!.isRetryable && !isBusy;
  ExtractOutcome? get outcome => stage == ExtractStage.finished && job != null
      ? ExtractOutcome.fromJob(job!)
      : null;

  ExtractFlowState copyWith({
    ExtractInputs? inputs,
    ExtractStage? stage,
    JobResponse? job,
    AppFailure? failure,
    bool? isOffline,
    bool clearJob = false,
    bool clearFailure = false,
  }) => ExtractFlowState(
    inputs: inputs ?? this.inputs,
    stage: stage ?? this.stage,
    job: clearJob ? null : job ?? this.job,
    failure: clearFailure ? null : failure ?? this.failure,
    isOffline: isOffline ?? this.isOffline,
  );
}

/// State of the extract screen: upload, create the extract Job, follow it to the end.
class ExtractFlow extends Notifier<ExtractFlowState> {
  // Work that already succeeded, so a retry does not repeat it.
  String? _audioKey;
  String? _idempotencyKey;
  String? _jobId;
  bool _disposed = false;

  @override
  ExtractFlowState build() {
    _disposed = false;
    ref.onDispose(() => _disposed = true);
    final network = ref.read(networkStatusProvider);
    final sub = network.onlineChanges.listen(_onOnlineChanged);
    ref.onDispose(sub.cancel);
    network.isOnline.then(_onOnlineChanged, onError: (Object _) {});
    return const ExtractFlowState();
  }

  void _onOnlineChanged(bool online) {
    if (_disposed) {
      return;
    }
    final backOnline = online && state.failure?.kind == FailureKind.offline;
    state = state.copyWith(isOffline: !online, clearFailure: backOnline);
  }

  /// Replaces the inputs and drops any earlier result.
  void updateInputs(ExtractInputs inputs) {
    if (state.isBusy) {
      return;
    }
    if (!identical(state.inputs.audio, inputs.audio)) {
      _audioKey = null;
    }
    _idempotencyKey = null;
    _jobId = null;
    state = state.copyWith(
      inputs: inputs,
      stage: ExtractStage.idle,
      clearJob: true,
      clearFailure: true,
    );
  }

  void dismissFailure() => state = state.copyWith(clearFailure: true);

  Future<void> submit() async {
    if (!state.canExtract) {
      return;
    }
    await _run();
  }

  /// Repeats the step that failed. A finished upload and a created Job are reused.
  Future<void> retry() async {
    if (state.failure == null || state.isBusy || !state.inputs.isComplete) {
      return;
    }
    await _run();
  }

  Future<void> _run() async {
    state = state.copyWith(clearFailure: true);
    try {
      if (!await ref.read(networkStatusProvider).isOnline) {
        state = state.copyWith(isOffline: true);
        throw const AppFailure(FailureKind.offline, _offlineMessage);
      }
      state = state.copyWith(isOffline: false);
      await _extract();
    } on Object catch (e) {
      if (_disposed) {
        return;
      }
      var failure = AppFailure.fromException(e);
      if (failure.kind == FailureKind.network && state.isOffline) {
        failure = failure.copyWithKind(FailureKind.offline, _offlineMessage);
      }
      state = state.copyWith(stage: ExtractStage.idle, failure: failure);
    }
  }

  static const _offlineMessage =
      'You are offline. Your inputs are kept. Reconnect and try again.';

  Future<void> _extract() async {
    final repository = ref.read(repositoryProvider);
    final inputs = state.inputs;
    if (_jobId == null) {
      state = state.copyWith(stage: ExtractStage.uploading);
      _audioKey ??= await repository.upload(UploadKind.audio, inputs.audio!);
      if (_disposed) {
        return;
      }
      state = state.copyWith(stage: ExtractStage.creatingJob);
      _idempotencyKey ??= ref.read(idGeneratorProvider)();
      final job = await repository.createJob(
        idempotencyKey: _idempotencyKey!,
        request: ExtractRequest$Request(
          jobType: ExtractRequestJobType.extract,
          payloadType: inputs.expected,
          audioKey: _audioKey!,
          watermarkKey: inputs.watermarkKey,
          profile: inputs.profile,
        ),
      );
      _jobId = job.id;
      if (_disposed) {
        return;
      }
      state = state.copyWith(job: job);
    }
    state = state.copyWith(stage: ExtractStage.processing);
    try {
      final done = await ref
          .read(jobPollerProvider)
          .untilDone(
            _jobId!,
            isCancelled: () => _disposed,
            onUpdate: (job) {
              if (!_disposed) {
                state = state.copyWith(job: job);
              }
            },
          );
      if (_disposed) {
        return;
      }
      state = state.copyWith(stage: ExtractStage.finished, job: done);
    } on AppFailure catch (e) {
      if (e.kind == FailureKind.jobFailed) {
        _jobId = null;
        _idempotencyKey = null;
      }
      rethrow;
    }
  }
}
