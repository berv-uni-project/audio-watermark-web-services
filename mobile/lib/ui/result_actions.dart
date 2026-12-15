import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../data/app_failure.dart';
import '../data/watermark_repository.dart';
import '../state/providers.dart';
import 'common.dart';

/// Download and share buttons for a finished embed Job (Requirement 11.6).
class ResultActions extends ConsumerStatefulWidget {
  const ResultActions({
    super.key,
    required this.downloadUrl,
    required this.fileName,
  });

  final String? downloadUrl;
  final String fileName;

  @override
  ConsumerState<ResultActions> createState() => _ResultActionsState();
}

class _ResultActionsState extends ConsumerState<ResultActions> {
  bool _busy = false;
  AppFailure? _failure;
  String? _done;
  PickedFile? _file;
  Future<void> Function(PickedFile)? _lastAction;
  String _lastDone = 'Done.';

  Future<void> _run(
    Future<void> Function(PickedFile) action,
    String done,
  ) async {
    final url = widget.downloadUrl;
    if (url == null) {
      return;
    }
    _lastAction = action;
    _lastDone = done;
    setState(() {
      _busy = true;
      _failure = null;
      _done = null;
    });
    try {
      final service = ref.read(fileServiceProvider);
      // Keep the downloaded bytes so a second action or a retry does not fetch again.
      _file ??= await service.download(Uri.parse(url), name: widget.fileName);
      await action(_file!);
      if (mounted) {
        _done = done;
      }
    } on Object catch (e) {
      if (mounted) {
        _failure = AppFailure.fromException(e);
      }
    } finally {
      if (mounted) {
        setState(() => _busy = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final service = ref.read(fileServiceProvider);
    final enabled = widget.downloadUrl != null && !_busy;
    void download() => _run(service.save, 'Saved ${widget.fileName}.');
    void share() => _run(service.share, 'Shared ${widget.fileName}.');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: FilledButton.icon(
                onPressed: enabled ? download : null,
                icon: const Icon(Icons.download),
                label: SpokenLabel(
                  label: 'Download ${widget.fileName}',
                  child: const Text('Download'),
                ),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: enabled ? share : null,
                icon: const Icon(Icons.share),
                label: SpokenLabel(
                  label: 'Share ${widget.fileName}',
                  child: const Text('Share'),
                ),
              ),
            ),
          ],
        ),
        if (_busy)
          const Padding(
            padding: EdgeInsets.only(top: 8),
            child: LinearProgressIndicator(),
          ),
        if (_done != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Semantics(liveRegion: true, child: Text(_done!)),
          ),
        if (_failure != null)
          FailureBanner(
            failure: _failure!,
            onRetry: _failure!.isRetryable && _lastAction != null
                ? () => _run(_lastAction!, _lastDone)
                : null,
          ),
      ],
    );
  }
}
