import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../api/generated/audio_watermark_api.dart';
import '../data/app_failure.dart';
import '../data/file_service.dart';
import '../state/embed_flow.dart';
import '../state/providers.dart';
import 'capacity_card.dart';
import 'common.dart';
import 'result_actions.dart';

enum _Kind { text, image, reference }

/// Pick audio and a Payload, check capacity, embed, and follow the Job.
class EmbedScreen extends ConsumerStatefulWidget {
  const EmbedScreen({super.key});

  @override
  ConsumerState<EmbedScreen> createState() => _EmbedScreenState();
}

class _EmbedScreenState extends ConsumerState<EmbedScreen> {
  final _text = TextEditingController();
  final _key = TextEditingController();
  final _textFocus = FocusNode();

  PickedAudio? _audio;
  PickedImage? _image;
  _Kind _kind = _Kind.text;
  ImageMode _imageMode = ImageMode.gray8;
  String _profile = 'standard';
  AppFailure? _pickFailure;

  @override
  void dispose() {
    _text.dispose();
    _key.dispose();
    _textFocus.dispose();
    super.dispose();
  }

  EmbedPayload? _payload() => switch (_kind) {
    _Kind.text => _text.text.isEmpty ? null : TextPayload(_text.text),
    _Kind.image =>
      _image == null
          ? null
          : ImagePayload(
              file: _image!.file,
              width: _image!.width,
              height: _image!.height,
              imageMode: _imageMode,
            ),
    _Kind.reference =>
      _image == null ? null : ReferencePayload(file: _image!.file),
  };

  /// Sends the form to the flow. With [estimate], asks for capacity when the form is complete.
  void _push({bool estimate = false}) {
    final flow = ref.read(embedFlowProvider.notifier);
    flow.updateInputs(
      EmbedInputs(
        audio: _audio?.file,
        audioDurationS: _audio?.durationS,
        sampleRate: _audio?.sampleRate,
        payload: _payload(),
        watermarkKey: _key.text,
        profile: _profile,
      ),
    );
    if (estimate && ref.read(embedFlowProvider).inputs.isComplete) {
      flow.estimateCapacity();
    }
  }

  Future<T?> _guard<T>(Future<T?> Function() pick) async {
    try {
      final value = await pick();
      if (mounted) {
        setState(() => _pickFailure = null);
      }
      return value;
    } on Object catch (e) {
      if (mounted) {
        setState(() => _pickFailure = AppFailure.fromException(e));
      }
      return null;
    }
  }

  Future<void> _pickAudio() async {
    final picked = await _guard(ref.read(fileServiceProvider).pickAudio);
    if (picked == null || !mounted) {
      return;
    }
    setState(() => _audio = picked);
    _push(estimate: true);
  }

  Future<void> _pickImage() async {
    final picked = await _guard(ref.read(fileServiceProvider).pickImage);
    if (picked == null || !mounted) {
      return;
    }
    setState(() => _image = picked);
    _push(estimate: true);
  }

  void _setKind(_Kind kind) {
    setState(() => _kind = kind);
    _push(estimate: true);
  }

  void _setImageMode(ImageMode mode) {
    setState(() => _imageMode = mode);
    _push(estimate: true);
  }

  void _setProfile(String profile) {
    setState(() => _profile = profile);
    _push(estimate: true);
  }

  Future<void> _lowerImage() async {
    if (_kind != _Kind.image) {
      _textFocus.requestFocus();
      return;
    }
    final choice = await showDialog<Object>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('Lower image mode or smaller image'),
        children: [
          for (final mode in ImageMode.values)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(context, mode),
              child: Text(imageModeLabel(mode)),
            ),
          SimpleDialogOption(
            onPressed: () => Navigator.pop(context, 'pick'),
            child: const Text('Choose a smaller image'),
          ),
        ],
      ),
    );
    if (choice is ImageMode) {
      _setImageMode(choice);
    } else if (choice == 'pick') {
      await _pickImage();
    }
  }

  Future<void> _otherProfile() async {
    final choice = await showDialog<String>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('Robustness profile'),
        children: [
          for (final profile in robustnessProfiles)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(context, profile),
              child: Text(profile == _profile ? '$profile (current)' : profile),
            ),
        ],
      ),
    );
    if (choice != null) {
      _setProfile(choice);
    }
  }

  Future<void> _useReferenceMode() async {
    setState(() => _kind = _Kind.reference);
    if (_image == null) {
      await _pickImage();
    } else {
      _push(estimate: true);
    }
  }

  String _stageLabel(EmbedFlowState s) => switch (s.stage) {
    EmbedStage.estimatingCapacity => 'Checking capacity',
    EmbedStage.uploading => 'Uploading files',
    EmbedStage.creatingJob => 'Creating the job',
    EmbedStage.processing =>
      s.job == null
          ? 'Processing'
          : 'Job ${jobStatusLabel(s.job!.status).toLowerCase()}',
    _ => '',
  };

  @override
  Widget build(BuildContext context) {
    final s = ref.watch(embedFlowProvider);
    final flow = ref.read(embedFlowProvider.notifier);
    final capacity = s.capacity;
    final job = s.job;
    final canCheck =
        !s.isBusy &&
        s.inputs.isComplete &&
        capacity == null &&
        s.failure == null;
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
                : 'Audio file ${_audio!.file.name}, '
                      '${formatDuration(_audio!.durationS)}. Choose another file',
            child: Text(
              _audio == null
                  ? 'Choose audio file'
                  : '${_audio!.file.name} (${formatDuration(_audio!.durationS)})',
            ),
          ),
        ),
        const SizedBox(height: 16),
        SegmentedButton<_Kind>(
          segments: const [
            ButtonSegment(value: _Kind.text, label: Text('Text')),
            ButtonSegment(value: _Kind.image, label: Text('Image')),
            ButtonSegment(value: _Kind.reference, label: Text('Reference')),
          ],
          selected: {_kind},
          onSelectionChanged: s.isBusy ? null : (v) => _setKind(v.first),
        ),
        const SizedBox(height: 12),
        if (_kind == _Kind.text)
          TextField(
            controller: _text,
            focusNode: _textFocus,
            enabled: !s.isBusy,
            maxLines: 3,
            decoration: const InputDecoration(
              labelText: 'Text to hide',
              border: OutlineInputBorder(),
            ),
            onChanged: (_) => _push(),
            onSubmitted: (_) => _push(estimate: true),
          )
        else ...[
          OutlinedButton.icon(
            onPressed: s.isBusy ? null : _pickImage,
            icon: const Icon(Icons.image),
            label: SpokenLabel(
              label: _image == null
                  ? 'Choose image'
                  : 'Image ${_image!.file.name}, ${_image!.width} by '
                        '${_image!.height} pixels. Choose another image',
              child: Text(
                _image == null
                    ? 'Choose image'
                    : '${_image!.file.name} (${_image!.width}x${_image!.height})',
              ),
            ),
          ),
          if (_kind == _Kind.image) ...[
            const SizedBox(height: 12),
            DropdownButtonFormField<ImageMode>(
              initialValue: _imageMode,
              decoration: const InputDecoration(
                labelText: 'Image mode',
                border: OutlineInputBorder(),
              ),
              items: [
                for (final mode in ImageMode.values)
                  DropdownMenuItem(
                    value: mode,
                    child: Text(imageModeLabel(mode)),
                  ),
              ],
              onChanged: s.isBusy
                  ? null
                  : (mode) => mode == null ? null : _setImageMode(mode),
            ),
          ] else
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text(
                'Reference_Mode stores the full image on the service and embeds '
                'only its ID.',
              ),
            ),
        ],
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
          onSubmitted: (_) => _push(estimate: true),
        ),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          key: ValueKey(_profile),
          initialValue: _profile,
          decoration: const InputDecoration(
            labelText: 'Robustness profile',
            border: OutlineInputBorder(),
          ),
          items: [
            for (final p in robustnessProfiles)
              DropdownMenuItem(value: p, child: Text(p)),
          ],
          onChanged: s.isBusy ? null : (p) => p == null ? null : _setProfile(p),
        ),
        if (_pickFailure != null) ...[
          const SizedBox(height: 12),
          FailureBanner(
            failure: _pickFailure!,
            onDismiss: () => setState(() => _pickFailure = null),
          ),
        ],
        const SizedBox(height: 16),
        if (canCheck)
          OutlinedButton(
            onPressed: flow.estimateCapacity,
            child: const Text('Check capacity'),
          ),
        if (capacity != null) ...[
          CapacityCard(capacity: capacity),
          if (!capacity.fits)
            CapacityAlternatives(
              isImage: _kind == _Kind.image,
              onLongerAudio: _pickAudio,
              onLowerImage: _lowerImage,
              onOtherProfile: _otherProfile,
              onReferenceMode: _useReferenceMode,
            ),
        ],
        if (s.failure != null) ...[
          const SizedBox(height: 8),
          FailureBanner(
            failure: s.failure!,
            onRetry: s.canRetry ? flow.retry : null,
            onDismiss: flow.dismissFailure,
          ),
        ],
        const SizedBox(height: 8),
        FilledButton(
          onPressed: s.canEmbed ? flow.submit : null,
          child: const Text('Embed watermark'),
        ),
        if (s.isBusy) ...[
          const SizedBox(height: 16),
          ProgressPanel(label: _stageLabel(s)),
        ],
        if (s.stage == EmbedStage.finished && job != null) ...[
          const SizedBox(height: 16),
          Text(
            'Watermarked audio is ready',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: 8),
          ResultActions(
            downloadUrl: job.downloadUrl,
            fileName: 'watermarked-${job.id}.${job.audioFormat ?? 'wav'}',
          ),
        ],
      ],
    );
  }
}
