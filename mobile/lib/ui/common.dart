import 'package:material_ui/material_ui.dart';

import '../api/generated/audio_watermark_api.dart';
import '../data/app_failure.dart';

/// Robustness_Profiles the API offers.
const robustnessProfiles = ['light', 'standard', 'robust'];

String imageModeLabel(ImageMode mode) => switch (mode) {
  ImageMode.field1bit => '1-bit (black and white)',
  ImageMode.palette => 'Palette (up to 256 colours)',
  ImageMode.gray8 => '8-bit greyscale',
};

/// Rounds up to whole seconds, so a file of this length is long enough.
String formatDuration(num seconds) {
  final total = seconds.ceil();
  if (total < 60) {
    return '$total s';
  }
  final minutes = total ~/ 60;
  final rest = total % 60;
  return rest == 0 ? '$minutes min' : '$minutes min $rest s';
}

String formatDateTime(DateTime time) {
  final t = time.toLocal();
  String two(int v) => v.toString().padLeft(2, '0');
  return '${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}';
}

/// Shows the API's message for a failed request and offers a retry (Requirement 11.9).
class FailureBanner extends StatelessWidget {
  const FailureBanner({
    super.key,
    required this.failure,
    this.onRetry,
    this.onDismiss,
  });

  final AppFailure failure;
  final VoidCallback? onRetry;
  final VoidCallback? onDismiss;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      liveRegion: true,
      child: Card(
        color: scheme.errorContainer,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                failure.message,
                style: TextStyle(color: scheme.onErrorContainer),
              ),
              if (onRetry != null || onDismiss != null)
                Row(
                  mainAxisAlignment: MainAxisAlignment.end,
                  children: [
                    if (onDismiss != null)
                      TextButton(
                        onPressed: onDismiss,
                        child: const Text('Dismiss'),
                      ),
                    if (onRetry != null)
                      TextButton(
                        onPressed: onRetry,
                        child: const Text('Retry'),
                      ),
                  ],
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Tells the user the device has no connection. Their inputs stay (Requirement 11.10).
class OfflineBanner extends StatelessWidget {
  const OfflineBanner({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      liveRegion: true,
      child: Card(
        color: scheme.tertiaryContainer,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: [
              Icon(Icons.cloud_off, color: scheme.onTertiaryContainer),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  'You are offline. Your inputs are kept.',
                  style: TextStyle(color: scheme.onTertiaryContainer),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Indeterminate progress with a text label.
class ProgressPanel extends StatelessWidget {
  const ProgressPanel({super.key, required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      label: label,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const LinearProgressIndicator(),
          const SizedBox(height: 8),
          Text(label),
        ],
      ),
    );
  }
}

/// Replaces the screen-reader text of [child] with [label] (Requirement 11.14).
///
/// Put it inside a button's `child` or `label`. The button keeps its own tap and focus
/// actions, and the label says what the button does and what it holds now. Use it where
/// the visible text is a file name or a short form.
class SpokenLabel extends StatelessWidget {
  const SpokenLabel({super.key, required this.label, required this.child});

  final String label;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Semantics(label: label, excludeSemantics: true, child: child);
  }
}

String jobStatusLabel(JobStatus status) => switch (status) {
  JobStatus.queued => 'Queued',
  JobStatus.started => 'Processing',
  JobStatus.finished => 'Finished',
  JobStatus.failed => 'Failed',
};
