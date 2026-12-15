import 'dart:math';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../auth/auth_service.dart';
import '../data/file_service.dart';
import '../data/network_status.dart';
import '../data/watermark_repository.dart';
import 'embed_flow.dart';
import 'extract_flow.dart';
import 'job_history.dart';
import 'job_poller.dart';

/// The app overrides this at start-up with the real [AuthService].
final authServiceProvider = Provider<AuthService>(
  (ref) => throw UnimplementedError('Override authServiceProvider.'),
);

/// The app overrides this with an [HttpWatermarkRepository], tests with a fake.
final repositoryProvider = Provider<WatermarkRepository>(
  (ref) => throw UnimplementedError('Override repositoryProvider.'),
);

final networkStatusProvider = Provider<NetworkStatus>(
  (ref) => ConnectivityPlusNetworkStatus(),
);

final pollingConfigProvider = Provider<PollingConfig>(
  (ref) => const PollingConfig(),
);

final jobPollerProvider = Provider<JobPoller>(
  (ref) => JobPoller(
    ref.watch(repositoryProvider),
    ref.watch(pollingConfigProvider),
  ),
);

/// Makes Idempotency-Key values.
final idGeneratorProvider = Provider<String Function()>((ref) {
  final random = Random.secure();
  return () => List.generate(
    16,
    (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0'),
  ).join();
});

final embedFlowProvider = NotifierProvider<EmbedFlow, EmbedFlowState>(
  EmbedFlow.new,
);

final jobHistoryProvider = NotifierProvider<JobHistory, JobHistoryState>(
  JobHistory.new,
);

/// The app overrides this with a [DeviceFileService], tests with a fake.
final fileServiceProvider = Provider<FileService>(
  (ref) => throw UnimplementedError('Override fileServiceProvider.'),
);

final extractFlowProvider = NotifierProvider<ExtractFlow, ExtractFlowState>(
  ExtractFlow.new,
);
