import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/generated/audio_watermark_api.dart';
import '../data/app_failure.dart';
import 'providers.dart';

class JobHistoryState {
  const JobHistoryState({
    this.jobs = const [],
    this.isLoading = false,
    this.failure,
  });

  final List<JobResponse> jobs;
  final bool isLoading;
  final AppFailure? failure;
}

/// The user's previous Jobs. A failed refresh keeps the list that was already loaded.
class JobHistory extends Notifier<JobHistoryState> {
  static const pageSize = 50;

  @override
  JobHistoryState build() => const JobHistoryState();

  Future<void> refresh() async {
    if (state.isLoading) {
      return;
    }
    state = JobHistoryState(jobs: state.jobs, isLoading: true);
    try {
      final page = await ref
          .read(repositoryProvider)
          .listJobs(limit: pageSize, offset: 0);
      if (!ref.mounted) {
        return;
      }
      state = JobHistoryState(jobs: page.items);
    } on Object catch (e) {
      if (!ref.mounted) {
        return;
      }
      state = JobHistoryState(
        jobs: state.jobs,
        failure: AppFailure.fromException(e),
      );
    }
  }
}
