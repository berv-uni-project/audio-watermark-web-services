import 'package:material_ui/material_ui.dart';

import '../api/generated/audio_watermark_api.dart';
import 'common.dart';

/// Whether the Payload fits and the minimum audio duration needed (Requirement 11.3).
class CapacityCard extends StatelessWidget {
  const CapacityCard({super.key, required this.capacity});

  final CapacityResponse capacity;

  @override
  Widget build(BuildContext context) {
    final fits = capacity.fits;
    final scheme = Theme.of(context).colorScheme;
    final summary = fits ? 'The Payload fits' : 'The Payload does not fit';
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Semantics(
          container: true,
          liveRegion: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Icon(
                    fits ? Icons.check_circle : Icons.error,
                    color: fits ? scheme.primary : scheme.error,
                  ),
                  const SizedBox(width: 8),
                  Text(summary, style: Theme.of(context).textTheme.titleMedium),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                'Minimum audio duration: ${formatDuration(capacity.minDurationS)}',
              ),
              Text('Your audio: ${formatDuration(capacity.durationS)}'),
              Text(
                'Needs ${capacity.requiredBits} bits, '
                'capacity ${capacity.capacityBits} bits '
                '(${capacity.profile} profile)',
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// The four ways to make a Payload fit (Requirement 11.5).
class CapacityAlternatives extends StatelessWidget {
  const CapacityAlternatives({
    super.key,
    required this.isImage,
    required this.onLongerAudio,
    required this.onLowerImage,
    required this.onOtherProfile,
    required this.onReferenceMode,
  });

  /// True when the Payload is an image. Otherwise the second choice reads "shorter text".
  final bool isImage;
  final VoidCallback onLongerAudio;
  final VoidCallback onLowerImage;
  final VoidCallback onOtherProfile;
  final VoidCallback onReferenceMode;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
            child: Text(
              'Ways to make it fit',
              style: Theme.of(context).textTheme.titleSmall,
            ),
          ),
          ListTile(
            leading: const Icon(Icons.audiotrack),
            title: const Text('Choose a longer audio file'),
            onTap: onLongerAudio,
          ),
          ListTile(
            leading: const Icon(Icons.image),
            title: Text(
              isImage
                  ? 'Use a lower image mode or a smaller image'
                  : 'Use a shorter text',
            ),
            onTap: onLowerImage,
          ),
          ListTile(
            leading: const Icon(Icons.shield),
            title: const Text('Use a different robustness profile'),
            onTap: onOtherProfile,
          ),
          ListTile(
            leading: const Icon(Icons.link),
            title: const Text('Use Reference_Mode'),
            subtitle: const Text(
              'The service stores the image and embeds only its ID.',
            ),
            onTap: onReferenceMode,
          ),
        ],
      ),
    );
  }
}
