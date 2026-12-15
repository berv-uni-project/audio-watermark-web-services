import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/generated/audio_watermark_api.dart';
import '../data/app_failure.dart';
import '../data/watermark_repository.dart';
import 'providers.dart';

/// The Payload the user wants to hide.
sealed class EmbedPayload {
  const EmbedPayload();
}

class TextPayload extends EmbedPayload {
  const TextPayload(this.text);

  final String text;
}

/// An image embedded in the audio.
class ImagePayload extends EmbedPayload {
  const ImagePayload({
    required this.file,
    required this.width,
    required this.height,
    required this.imageMode,
  });

  final PickedFile file;
  final int width;
  final int height;
  final ImageMode imageMode;
}

/// Reference_Mode: the image is stored by the service and only its identifier is embedded.
class ReferencePayload extends EmbedPayload {
  const ReferencePayload({required this.file});

  final PickedFile file;
}

/// Everything the user entered. It survives failures and going offline (Requirement 11.10).
class EmbedInputs {
  const EmbedInputs({
    this.audio,
    this.audioDurationS,
    this.sampleRate,
    this.payload,
    this.watermarkKey = '',
    this.profile = 'standard',
  });

  final PickedFile? audio;

  /// Length of the audio in seconds, read by the picker.
  final double? audioDurationS;
  final int? sampleRate;
  final EmbedPayload? payload;
  final String watermarkKey;
  final String profile;

  bool get isComplete =>
      audio != null &&
      audioDurationS != null &&
      payload != null &&
      watermarkKey.isNotEmpty;

  EmbedInputs copyWith({
    PickedFile? audio,
    double? audioDurationS,
    int? sampleRate,
    EmbedPayload? payload,
    String? watermarkKey,
    String? profile,
  }) => EmbedInputs(
    audio: audio ?? this.audio,
    audioDurationS: audioDurationS ?? this.audioDurationS,
    sampleRate: sampleRate ?? this.sampleRate,
    payload: payload ?? this.payload,
    watermarkKey: watermarkKey ?? this.watermarkKey,
    profile: profile ?? this.profile,
  );
}

enum EmbedStage {
  /// Waiting for the user.
  idle,
  estimatingCapacity,
  uploading,
  creatingJob,

  /// The Job is `queued` or `started`.
  processing,
  finished,
}

class EmbedFlowState {
  const EmbedFlowState({
    this.inputs = const EmbedInputs(),
    this.stage = EmbedStage.idle,
    this.capacity,
    this.job,
    this.failure,
    this.isOffline = false,
  });

  final EmbedInputs inputs;
  final EmbedStage stage;
  final CapacityResponse? capacity;
  final JobResponse? job;

  /// The last failure. The inputs are still there, and [EmbedFlow.retry] repeats the step.
  final AppFailure? failure;
  final bool isOffline;

  bool get isBusy => stage != EmbedStage.idle && stage != EmbedStage.finished;

  /// The embed action is enabled only when the Payload fits (Requirement 11.3).
  bool get canEmbed =>
      !isBusy && (capacity?.fits ?? false) && inputs.isComplete;

  bool get canRetry => failure != null && failure!.isRetryable && !isBusy;

  EmbedFlowState copyWith({
    EmbedInputs? inputs,
    EmbedStage? stage,
    CapacityResponse? capacity,
    JobResponse? job,
    AppFailure? failure,
    bool? isOffline,
    bool clearCapacity = false,
    bool clearJob = false,
    bool clearFailure = false,
  }) => EmbedFlowState(
    inputs: inputs ?? this.inputs,
    stage: stage ?? this.stage,
    capacity: clearCapacity ? null : capacity ?? this.capacity,
    job: clearJob ? null : job ?? this.job,
    failure: clearFailure ? null : failure ?? this.failure,
    isOffline: isOffline ?? this.isOffline,
  );
}

enum _Step { capacity, submit }

/// State of the embed screen: inputs, capacity estimate, uploads, Job progress and failures.
class EmbedFlow extends Notifier<EmbedFlowState> {
  _Step? _pending;

  // Work that already succeeded, so a retry does not repeat it.
  String? _audioKey;
  String? _payloadKey;
  String? _idempotencyKey;
  String? _jobId;
  bool _disposed = false;

  @override
  EmbedFlowState build() {
    _disposed = false;
    ref.onDispose(() => _disposed = true);
    final network = ref.read(networkStatusProvider);
    final sub = network.onlineChanges.listen(_onOnlineChanged);
    ref.onDispose(sub.cancel);
    network.isOnline.then(_onOnlineChanged, onError: (Object _) {});
    return const EmbedFlowState();
  }

  void _onOnlineChanged(bool online) {
    if (_disposed) {
      return;
    }
    final failure = state.failure;
    final backOnline = online && failure?.kind == FailureKind.offline;
    state = state.copyWith(isOffline: !online, clearFailure: backOnline);
  }

  /// Replaces the inputs. Results that depended on the old inputs are dropped.
  void updateInputs(EmbedInputs inputs) {
    if (state.isBusy) {
      return;
    }
    final old = state.inputs;
    if (!identical(old.audio, inputs.audio)) {
      _audioKey = null;
    }
    if (!_samePayloadFile(old.payload, inputs.payload)) {
      _payloadKey = null;
    }
    _idempotencyKey = null;
    _jobId = null;
    _pending = null;
    state = state.copyWith(
      inputs: inputs,
      stage: EmbedStage.idle,
      clearCapacity: true,
      clearJob: true,
      clearFailure: true,
    );
  }

  /// Clears the failure message without changing anything else.
  void dismissFailure() => state = state.copyWith(clearFailure: true);

  Future<void> estimateCapacity() => _run(_Step.capacity);

  /// Uploads the files, creates the embed Job and follows it to the end.
  Future<void> submit() async {
    if (!state.canEmbed) {
      return;
    }
    await _run(_Step.submit);
  }

  /// Repeats the step that failed. Finished uploads and a created Job are reused.
  Future<void> retry() async {
    final step = _pending;
    if (step == null || state.isBusy) {
      return;
    }
    await _run(step);
  }

  Future<void> _run(_Step step) async {
    if (state.isBusy || !state.inputs.isComplete) {
      return;
    }
    _pending = step;
    state = state.copyWith(clearFailure: true);
    try {
      if (!await ref.read(networkStatusProvider).isOnline) {
        state = state.copyWith(isOffline: true);
        throw const AppFailure(FailureKind.offline, _offlineMessage);
      }
      state = state.copyWith(isOffline: false);
      switch (step) {
        case _Step.capacity:
          await _estimate();
        case _Step.submit:
          await _submit();
      }
      _pending = null;
    } on Object catch (e) {
      if (_disposed) {
        return;
      }
      state = state.copyWith(
        stage: state.stage == EmbedStage.finished
            ? EmbedStage.finished
            : EmbedStage.idle,
        failure: _withOfflineNotice(AppFailure.fromException(e)),
        isOffline: state.isOffline,
      );
    }
  }

  static const _offlineMessage =
      'You are offline. Your inputs are kept. Reconnect and try again.';

  AppFailure _withOfflineNotice(AppFailure failure) =>
      failure.kind == FailureKind.network && state.isOffline
      ? failure.copyWithKind(FailureKind.offline, _offlineMessage)
      : failure;

  Future<void> _estimate() async {
    state = state.copyWith(stage: EmbedStage.estimatingCapacity);
    final inputs = state.inputs;
    final capacity = await ref
        .read(repositoryProvider)
        .estimateCapacity(
          CapacityRequest(
            profile: inputs.profile,
            audioDurationS: inputs.audioDurationS,
            sampleRate: inputs.sampleRate,
            payload: _capacityPayload(inputs.payload!),
          ),
        );
    if (_disposed) {
      return;
    }
    state = state.copyWith(stage: EmbedStage.idle, capacity: capacity);
  }

  Future<void> _submit() async {
    final repository = ref.read(repositoryProvider);
    final inputs = state.inputs;
    final payload = inputs.payload!;

    if (_jobId == null) {
      state = state.copyWith(stage: EmbedStage.uploading);
      _audioKey ??= await repository.upload(UploadKind.audio, inputs.audio!);
      _payloadKey ??= switch (payload) {
        TextPayload() => null,
        ImagePayload(:final file) => await repository.upload(
          UploadKind.image,
          file,
        ),
        ReferencePayload(:final file) => await repository.upload(
          UploadKind.referenceImage,
          file,
        ),
      };
      if (_disposed) {
        return;
      }
      state = state.copyWith(stage: EmbedStage.creatingJob);
      _idempotencyKey ??= ref.read(idGeneratorProvider)();
      final job = await repository.createJob(
        idempotencyKey: _idempotencyKey!,
        request: _embedRequest(inputs, _audioKey!, _payloadKey),
      );
      _jobId = job.id;
      if (_disposed) {
        return;
      }
      state = state.copyWith(job: job);
    }

    state = state.copyWith(stage: EmbedStage.processing);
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
      state = state.copyWith(stage: EmbedStage.finished, job: done);
    } on AppFailure catch (e) {
      if (e.kind == FailureKind.jobFailed) {
        // The same Job would fail again. A new submit starts a fresh one.
        _jobId = null;
        _idempotencyKey = null;
      }
      rethrow;
    }
  }

  static bool _samePayloadFile(EmbedPayload? a, EmbedPayload? b) =>
      switch ((a, b)) {
        (ImagePayload(file: final x), ImagePayload(file: final y)) => identical(
          x,
          y,
        ),
        (ReferencePayload(file: final x), ReferencePayload(file: final y)) =>
          identical(x, y),
        _ => false,
      };

  static CapacityPayload _capacityPayload(EmbedPayload payload) =>
      switch (payload) {
        TextPayload(:final text) => CapacityPayload(
          payloadType: PayloadType.text,
          byteLength: utf8.encode(text).length,
        ),
        ImagePayload(:final width, :final height, :final imageMode) =>
          CapacityPayload(
            payloadType: PayloadType.image,
            width: width,
            height: height,
            imageMode: imageMode,
          ),
        ReferencePayload() => const CapacityPayload(
          payloadType: PayloadType.reference,
        ),
      };

  static EmbedRequest$Request _embedRequest(
    EmbedInputs inputs,
    String audioKey,
    String? payloadKey,
  ) {
    final payload = inputs.payload!;
    return switch (payload) {
      TextPayload(:final text) => EmbedRequest$Request(
        payloadType: PayloadType.text,
        audioKey: audioKey,
        watermarkKey: inputs.watermarkKey,
        profile: inputs.profile,
        text: text,
      ),
      ImagePayload(:final imageMode) => EmbedRequest$Request(
        payloadType: PayloadType.image,
        audioKey: audioKey,
        watermarkKey: inputs.watermarkKey,
        profile: inputs.profile,
        imageKey: payloadKey,
        imageMode: imageMode,
      ),
      ReferencePayload() => EmbedRequest$Request(
        payloadType: PayloadType.reference,
        audioKey: audioKey,
        watermarkKey: inputs.watermarkKey,
        profile: inputs.profile,
        mode: EmbedRequestMode.reference,
        imageKey: payloadKey,
      ),
    };
  }
}
