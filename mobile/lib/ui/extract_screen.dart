import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../api/generated/audio_watermark_api.dart';
import '../data/app_failure.dart';
import '../data/file_service.dart';
import '../state/extract_flow.dart';
import '../state/providers.dart';
import 'common.dart';

/// Pick audio, create an extract Job and show the Payload, status and BER (Requirement 11.7).
class ExtractScreen extends ConsumerStatefulWidget {
  const ExtractScreen({super.key});

  @override
  ConsumerState<ExtractScreen> createState() => _ExtractScreenState();
}

class _ExtractScreenState extends ConsumerState<ExtractScreen> {
  final _key = TextEditingController();
  PickedAudio? _audio;
  String _profile = 'standard';
  PayloadType _expected = PayloadType.text;
  AppFailure? _pickFailure;

  @override
  void dispose() {
    _key.dispose();
    super.dispose();
  }

  void _push() {
    ref
        .read(extractFlowProvider.notifier)
        .updateInputs(
          ExtractInputs(
            audio: _audio?.file,
            watermarkKey: _key.text,
            profile: _profile,
            expected: _expected,
          ),
        );
  }

  Future<void> _pickAudio() async {
    try {
      final picked = await ref.read(fileServiceProvider).pickAudio();
      if (picked == null || !mounted) {
        return;
      }
      setState(() {
        _audio = picked;
        _pickFailure = null;
      });
      _push();
    } on Object catch (e) {
      if (mounted) {
        setState(() => _pickFailure = AppFailure.fromException(e));
      }
    }
  }

  static String _expectedLabel(PayloadType type) => switch (type) {
    PayloadType.text => 'Text',
    PayloadType.image => 'Image',
    PayloadType.reference => 'Reference',
  };

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(extractFlowProvider);
    final flow = ref.read(extractFlowProvider.notifier);
    final outcome = s.outcome;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (s.isOffline) const OfflineBanner(),
        OutlinedButton.icon(
          onPressed: s.isBusy ? null : _pickAudio,
          icon: const Icon(Icons.audiotrack),
          label: SpokenLabel(
            label: _audio == null
                ? 'Choose audio file'
                : 'Audio file ${_audio!.file.name}. Choose another file',
            child: Text(
              _audio == null ? 'Choose audio file' : _audio!.file.name,
            ),
          ),
        ),
        const SizedBox(height: 16),
        SegmentedButton<PayloadType>(
          segments: [
            for (final type in PayloadType.values)
              ButtonSegment(value: type, label: Text(_expectedLabel(type))),
          ],
          selected: {_expected},
          onSelectionChanged: s.isBusy
              ? null
              : (v) {
                  setState(() => _expected = v.first);
                  _push();
                },
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _key,
          enabled: !s.isBusy,
          obscureText: true,
          autocorrect: false,
          enableSuggestions: false,
          decoration: const InputDecoration(
            labelText: 'Watermark key',
            border: OutlineInputBorder(),
          ),
          onChanged: (_) => _push(),
        ),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          initialValue: _profile,
          decoration: const InputDecoration(
            labelText: 'Robustness profile',
            border: OutlineInputBorder(),
          ),
          items: [
            for (final p in robustnessProfiles)
              DropdownMenuItem(value: p, child: Text(p)),
          ],
          onChanged: s.isBusy
              ? null
              : (p) {
                  if (p != null) {
                    setState(() => _profile = p);
                    _push();
                  }
                },
        ),
        if (_pickFailure != null) ...[
          const SizedBox(height: 12),
          FailureBanner(
            failure: _pickFailure!,
            onDismiss: () => setState(() => _pickFailure = null),
          ),
        ],
        if (s.failure != null) ...[
          const SizedBox(height: 12),
          FailureBanner(
            failure: s.failure!,
            onRetry: s.canRetry ? flow.retry : null,
            onDismiss: flow.dismissFailure,
          ),
        ],
        const SizedBox(height: 16),
        FilledButton(
          onPressed: s.canExtract ? flow.submit : null,
          child: const Text('Extract watermark'),
        ),
        if (s.isBusy) ...[
          const SizedBox(height: 16),
          ProgressPanel(label: _stageLabel(s)),
        ],
        if (outcome != null) ...[
          const SizedBox(height: 16),
          ExtractResultCard(outcome: outcome),
        ],
      ],
    );
  }

  static String _stageLabel(ExtractFlowState s) => switch (s.stage) {
    ExtractStage.uploading => 'Uploading audio',
    ExtractStage.creatingJob => 'Creating the job',
    ExtractStage.processing =>
      s.job == null
          ? 'Processing'
          : 'Job ${jobStatusLabel(s.job!.status).toLowerCase()}',
    _ => '',
  };
}

/// The extracted Payload (text, image or stored Reference_Mode image), status and BER.
class ExtractResultCard extends StatelessWidget {
  const ExtractResultCard({super.key, required this.outcome});

  final ExtractOutcome outcome;

  @override
  Widget build(BuildContext context) {
    final o = outcome;
    final ber = o.ber;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Semantics(
          container: true,
          liveRegion: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Verification status: ${o.status ?? 'unknown'}',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              Text(
                ber == null
                    ? 'BER: not available'
                    : 'BER: ${(ber * 100).toStringAsFixed(2)} %',
              ),
              const SizedBox(height: 12),
              ..._payload(context),
            ],
          ),
        ),
      ),
    );
  }

  List<Widget> _payload(BuildContext context) {
    final o = outcome;
    if (o.text != null) {
      return [
        const Text('Text'),
        SelectableText(o.text!, style: Theme.of(context).textTheme.bodyLarge),
      ];
    }
    if (o.referenceId != null) {
      return [
        Text('Reference ID: ${o.referenceId}'),
        const SizedBox(height: 8),
        if (o.imageUrl != null)
          Semantics(
            label: 'Stored image',
            image: true,
            child: Image.network(
              o.imageUrl!,
              errorBuilder: (_, _, _) =>
                  const Text('The stored image could not be loaded.'),
            ),
          )
        else
          const Text(
            'The stored image is shown only when the status is verified.',
          ),
      ];
    }
    if (o.imageWidth != null) {
      return [
        Text(
          'Image found: ${o.imageWidth}x${o.imageHeight}'
          '${o.imageMode == null ? '' : ', ${o.imageMode}'}',
        ),
      ];
    }
    return [const Text('No Payload was found in this audio.')];
  }
}
