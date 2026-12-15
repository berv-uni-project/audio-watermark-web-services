import 'dart:async';

import 'package:audio_watermark/api/generated/audio_watermark_api.dart';
import 'package:audio_watermark/auth/auth_service.dart';
import 'package:audio_watermark/data/app_failure.dart';
import 'package:audio_watermark/data/watermark_repository.dart';
import 'package:audio_watermark/state/job_poller.dart';
import 'package:audio_watermark/state/extract_flow.dart';
import 'package:audio_watermark/state/providers.dart';
import 'package:audio_watermark/ui/embed_screen.dart';
import 'package:audio_watermark/ui/extract_screen.dart';
import 'package:audio_watermark/ui/history_screen.dart';
import 'package:audio_watermark/ui/sign_in_screen.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'support/fakes.dart';

class _Repo implements WatermarkRepository {
  CapacityResponse capacityResult = capacity();
  JobResponse finalJob = job(status: 'finished', downloadUrl: 'https://x/y');
  JobListResponse? history;
  Completer<void>? uploadGate;
  Object? uploadError;
  final uploads = <UploadKind>[];

  @override
  Future<String> upload(UploadKind kind, PickedFile file) async {
    uploads.add(kind);
    await uploadGate?.future;
    final error = uploadError;
    if (error != null) {
      uploadError = null;
      throw error;
    }
    return 'k';
  }

  @override
  Future<CapacityResponse> estimateCapacity(CapacityRequest request) async =>
      capacityResult;

  @override
  Future<JobResponse> createJob({
    required String idempotencyKey,
    required CreateJobJobsPostRequest$Request request,
  }) async => job();

  @override
  Future<JobResponse> getJob(String id) async => finalJob;

  @override
  Future<JobListResponse> listJobs({int? limit, int? offset}) async =>
      history ?? const JobListResponse(items: [], limit: 50, offset: 0);
}

Future<void> _pump(
  WidgetTester tester,
  Widget screen, {
  required _Repo repo,
  FakeFileService? files,
  FakeAuthService? auth,
}) async {
  await tester.binding.setSurfaceSize(const Size(500, 1600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authServiceProvider.overrideWithValue(auth ?? FakeAuthService()),
        repositoryProvider.overrideWithValue(repo),
        fileServiceProvider.overrideWithValue(files ?? FakeFileService()),
        networkStatusProvider.overrideWithValue(FakeNetworkStatus()),
        pollingConfigProvider.overrideWithValue(
          PollingConfig(delay: (_) async {}),
        ),
      ],
      child: MaterialApp(home: Scaffold(body: screen)),
    ),
  );
  await tester.pump();
}

Future<void> _fillEmbedForm(WidgetTester tester) async {
  await tester.tap(find.text('Choose audio file'));
  await tester.pumpAndSettle();
  await tester.enterText(find.widgetWithText(TextField, 'Text to hide'), 'hi');
  await tester.enterText(
    find.widgetWithText(TextField, 'Watermark key'),
    'secret',
  );
  await tester.pump();
}

FilledButton _embedButton(WidgetTester tester) => tester.widget<FilledButton>(
  find.widgetWithText(FilledButton, 'Embed watermark'),
);

void main() {
  group('sign-in screen', () {
    testWidgets('starts hosted sign-in', (tester) async {
      final auth = FakeAuthService();
      await _pump(tester, const SignInScreen(), repo: _Repo(), auth: auth);
      await tester.tap(find.text('Sign in'));
      await tester.pump();
      expect(auth.signIns, 1);
    });

    testWidgets('asks to sign in again after a failed refresh', (tester) async {
      await _pump(
        tester,
        const SignInScreen(status: AuthStatus.signInRequired),
        repo: _Repo(),
      );
      expect(find.textContaining('Sign in again'), findsOneWidget);
    });
  });

  group('embed screen', () {
    testWidgets('shows capacity and enables embed when the Payload fits', (
      tester,
    ) async {
      await _pump(tester, const EmbedScreen(), repo: _Repo());
      expect(_embedButton(tester).onPressed, isNull);
      await _fillEmbedForm(tester);
      await tester.tap(find.text('Check capacity'));
      await tester.pumpAndSettle();
      expect(find.text('The Payload fits'), findsOneWidget);
      expect(find.textContaining('Minimum audio duration: 3 s'), findsOne);
      expect(_embedButton(tester).onPressed, isNotNull);
    });

    testWidgets('disables embed and offers four alternatives when it does '
        'not fit', (tester) async {
      final repo = _Repo()..capacityResult = capacity(fits: false);
      await _pump(tester, const EmbedScreen(), repo: repo);
      await _fillEmbedForm(tester);
      await tester.tap(find.text('Check capacity'));
      await tester.pumpAndSettle();
      expect(find.text('The Payload does not fit'), findsOneWidget);
      expect(
        find.textContaining('Minimum audio duration: 2 min 30 s'),
        findsOneWidget,
      );
      expect(_embedButton(tester).onPressed, isNull);
      expect(find.text('Choose a longer audio file'), findsOneWidget);
      expect(find.text('Use a shorter text'), findsOneWidget);
      expect(find.text('Use a different robustness profile'), findsOneWidget);
      expect(find.text('Use Reference_Mode'), findsOneWidget);
    });

    testWidgets('embeds and offers download and share', (tester) async {
      final files = FakeFileService();
      await _pump(tester, const EmbedScreen(), repo: _Repo(), files: files);
      await _fillEmbedForm(tester);
      await tester.tap(find.text('Check capacity'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Embed watermark'));
      await tester.pumpAndSettle();
      expect(find.text('Watermarked audio is ready'), findsOneWidget);
      await tester.tap(find.text('Download'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Share'));
      await tester.pumpAndSettle();
      expect(files.saved, ['watermarked-job-1.wav']);
      expect(files.shared, ['watermarked-job-1.wav']);
      expect(files.downloads, 1);
    });
  });

  group('embed screen upload step', () {
    testWidgets('shows upload progress and locks the form while uploading', (
      tester,
    ) async {
      final repo = _Repo()..uploadGate = Completer<void>();
      await _pump(tester, const EmbedScreen(), repo: repo);
      await _fillEmbedForm(tester);
      await tester.tap(find.text('Check capacity'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Embed watermark'));
      await tester.pump();
      await tester.pump();
      expect(find.text('Uploading files'), findsOneWidget);
      expect(find.byType(LinearProgressIndicator), findsOneWidget);
      expect(_embedButton(tester).onPressed, isNull);
      repo.uploadGate!.complete();
      await tester.pumpAndSettle();
      expect(find.text('Uploading files'), findsNothing);
      expect(find.text('Watermarked audio is ready'), findsOneWidget);
      expect(repo.uploads, [UploadKind.audio]);
    });

    testWidgets('shows the API message and retries a failed upload', (
      tester,
    ) async {
      final repo = _Repo()
        ..uploadError = AppFailure.fromApi(
          413,
          message: 'Audio is over the size limit.',
        );
      await _pump(tester, const EmbedScreen(), repo: repo);
      await _fillEmbedForm(tester);
      await tester.tap(find.text('Check capacity'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Embed watermark'));
      await tester.pumpAndSettle();
      expect(find.text('Audio is over the size limit.'), findsOneWidget);
      expect(find.text('Retry'), findsNothing);
      expect(find.text('Watermarked audio is ready'), findsNothing);

      repo.uploadError = const AppFailure(FailureKind.network, 'Offline-ish.');
      await tester.tap(find.text('Dismiss'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Embed watermark'));
      await tester.pumpAndSettle();
      expect(find.text('Offline-ish.'), findsOneWidget);
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();
      expect(find.text('Watermarked audio is ready'), findsOneWidget);
    });
  });

  group('extract screen', () {
    testWidgets('shows the text, status and BER', (tester) async {
      final repo = _Repo()
        ..finalJob = job(
          status: 'finished',
          jobType: 'extract',
          result: {
            'extract_status': 'verified',
            'ber_estimate': 0.0125,
            'text': 'hello',
          },
        );
      await _pump(tester, const ExtractScreen(), repo: repo);
      await tester.tap(find.text('Choose audio file'));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.widgetWithText(TextField, 'Watermark key'),
        'secret',
      );
      await tester.pump();
      await tester.tap(find.text('Extract watermark'));
      await tester.pumpAndSettle();
      expect(find.text('Verification status: verified'), findsOneWidget);
      expect(find.text('BER: 1.25 %'), findsOneWidget);
      expect(find.text('hello'), findsOneWidget);
    });
  });

  group('extract result card', () {
    Future<void> show(WidgetTester tester, ExtractOutcome outcome) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(body: ExtractResultCard(outcome: outcome)),
        ),
      );
    }

    testWidgets('shows a text Payload with status and BER', (tester) async {
      await show(
        tester,
        const ExtractOutcome(status: 'verified', ber: 0, text: 'hi there'),
      );
      expect(find.text('Verification status: verified'), findsOneWidget);
      expect(find.text('BER: 0.00 %'), findsOneWidget);
      expect(find.text('hi there'), findsOneWidget);
    });

    testWidgets('shows image dimensions and mode for an image Payload', (
      tester,
    ) async {
      await show(
        tester,
        const ExtractOutcome(
          status: 'verified',
          ber: 0.05,
          imageWidth: 8,
          imageHeight: 4,
          imageMode: 'gray8',
        ),
      );
      expect(find.text('Image found: 8x4, gray8'), findsOneWidget);
      expect(find.text('BER: 5.00 %'), findsOneWidget);
    });

    testWidgets('shows the stored image for a verified Reference_Mode result', (
      tester,
    ) async {
      await show(
        tester,
        const ExtractOutcome(
          status: 'verified',
          referenceId: 'ref-1',
          imageUrl: 'https://example.invalid/i.png',
        ),
      );
      expect(find.text('Reference ID: ref-1'), findsOneWidget);
      expect(find.byType(Image), findsOneWidget);
    });

    testWidgets('hides the stored image when the status is not verified', (
      tester,
    ) async {
      await show(
        tester,
        const ExtractOutcome(status: 'unverified', referenceId: 'ref-1'),
      );
      expect(find.text('Reference ID: ref-1'), findsOneWidget);
      expect(find.byType(Image), findsNothing);
      expect(
        find.text(
          'The stored image is shown only when the status is verified.',
        ),
        findsOneWidget,
      );
    });

    testWidgets('says so when no Payload or BER is available', (tester) async {
      await show(tester, const ExtractOutcome());
      expect(find.text('Verification status: unknown'), findsOneWidget);
      expect(find.text('BER: not available'), findsOneWidget);
      expect(find.text('No Payload was found in this audio.'), findsOneWidget);
    });
  });

  testWidgets('history lists jobs with status and creation time', (
    tester,
  ) async {
    final repo = _Repo()
      ..history = JobListResponse(
        items: [
          job(status: 'finished'),
          job(status: 'failed', id: 'j2'),
        ],
        limit: 50,
        offset: 0,
      );
    await _pump(tester, const HistoryScreen(), repo: repo);
    await tester.pumpAndSettle();
    expect(find.text('Embed, Finished'), findsOneWidget);
    expect(find.text('Embed, Failed'), findsOneWidget);
  });
}
