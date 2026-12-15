import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../api/generated/audio_watermark_api.dart';
import '../state/providers.dart';
import 'common.dart';

/// The user's previous Jobs with status and creation time (Requirement 11.8).
class HistoryScreen extends ConsumerStatefulWidget {
  const HistoryScreen({super.key});

  @override
  ConsumerState<HistoryScreen> createState() => _HistoryScreenState();
}

class _HistoryScreenState extends ConsumerState<HistoryScreen> {
  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      if (mounted) {
        ref.read(jobHistoryProvider.notifier).refresh();
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(jobHistoryProvider);
    final notifier = ref.read(jobHistoryProvider.notifier);
    return RefreshIndicator(
      onRefresh: notifier.refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          if (s.failure != null)
            FailureBanner(
              failure: s.failure!,
              onRetry: s.failure!.isRetryable ? notifier.refresh : null,
            ),
          if (s.isLoading && s.jobs.isEmpty)
            const Center(child: CircularProgressIndicator()),
          if (!s.isLoading && s.failure == null && s.jobs.isEmpty)
            const Center(child: Text('No jobs yet.')),
          for (final job in s.jobs) _JobTile(job: job),
        ],
      ),
    );
  }
}

class _JobTile extends StatelessWidget {
  const _JobTile({required this.job});

  final JobResponse job;

  @override
  Widget build(BuildContext context) {
    final kind = job.jobType == JobType.embed ? 'Embed' : 'Extract';
    final status = jobStatusLabel(job.status);
    final created = formatDateTime(job.createdAt);
    return Card(
      child: ListTile(
        leading: Icon(
          job.jobType == JobType.embed ? Icons.upload : Icons.download,
        ),
        title: Text('$kind, $status'),
        subtitle: Text(
          job.status == JobStatus.failed && job.errorMessage != null
              ? '$created\n${job.errorMessage}'
              : created,
        ),
        isThreeLine: job.status == JobStatus.failed && job.errorMessage != null,
      ),
    );
  }
}
