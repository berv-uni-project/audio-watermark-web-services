import '../api/generated/audio_watermark_api.dart';
import '../data/app_failure.dart';
import '../data/watermark_repository.dart';

/// How long and how often to poll a Job.
class PollingConfig {
  const PollingConfig({
    this.interval = const Duration(seconds: 2),
    this.maxDuration = const Duration(minutes: 10),
    this.delay = _defaultDelay,
  });

  final Duration interval;

  /// The app stops waiting after this long and offers a retry that resumes polling.
  final Duration maxDuration;

  /// Waits between polls. Tests replace it to run without real time.
  final Future<void> Function(Duration) delay;

  static Future<void> _defaultDelay(Duration d) => Future<void>.delayed(d);
}

/// Polls a Job until it is `finished`, and throws [AppFailure] when it `failed`.
class JobPoller {
  const JobPoller(this._repository, this._config);

  final WatermarkRepository _repository;
  final PollingConfig _config;

  Future<JobResponse> untilDone(
    String jobId, {
    void Function(JobResponse job)? onUpdate,
    bool Function()? isCancelled,
  }) async {
    var waited = Duration.zero;
    while (true) {
      final job = await _repository.getJob(jobId);
      if (isCancelled?.call() ?? false) {
        return job;
      }
      onUpdate?.call(job);
      switch (job.status) {
        case JobStatus.finished:
          return job;
        case JobStatus.failed:
          throw AppFailure(
            FailureKind.jobFailed,
            _failedMessage(job),
            code: job.errorCode,
          );
        case JobStatus.queued || JobStatus.started:
          break;
      }
      if (waited >= _config.maxDuration) {
        throw const AppFailure(
          FailureKind.timedOut,
          'The job is still running. Try again to keep waiting, or check Job history later.',
        );
      }
      await _config.delay(_config.interval);
      waited += _config.interval;
    }
  }

  static String _failedMessage(JobResponse job) {
    final message = job.errorMessage;
    return (message != null && message.trim().isNotEmpty)
        ? message.trim()
        : 'The job failed.';
  }
}
