import 'dart:async';
import 'dart:typed_data';

import 'package:audio_watermark/api/generated/audio_watermark_api.dart';
import 'package:audio_watermark/auth/auth_service.dart';
import 'package:audio_watermark/data/file_service.dart';
import 'package:audio_watermark/data/network_status.dart';
import 'package:audio_watermark/data/watermark_repository.dart';

class FakeAuthService implements AuthService {
  Object? error;
  String token = 'token-1';

  int signIns = 0;
  @override
  AuthStatus status = AuthStatus.signedIn;

  @override
  Stream<AuthStatus> get statusChanges => const Stream.empty();

  @override
  Future<void> restore() async {}

  @override
  Future<void> signIn() async => signIns++;

  @override
  Future<String> getValidAccessToken() async {
    final e = error;
    if (e != null) {
      throw e;
    }
    return token;
  }

  @override
  Future<void> signOut() async {}
}

class FakeNetworkStatus implements NetworkStatus {
  bool _online = true;
  final _controller = StreamController<bool>.broadcast();

  void setOnline(bool value) {
    _online = value;
    _controller.add(value);
  }

  @override
  Future<bool> get isOnline async => _online;

  @override
  Stream<bool> get onlineChanges => _controller.stream;
}

PickedFile pickedFile(String name) =>
    PickedFile(name: name, bytes: Uint8List.fromList([1, 2, 3]));

Map<String, Object?> jobJson({
  String id = 'job-1',
  String status = 'queued',
  String? errorCode,
  String? errorMessage,
  String jobType = 'embed',
  Map<String, Object?>? result,
  String? downloadUrl,
}) => {
  'id': id,
  'job_type': jobType,
  'status': status,
  'status_url': '/jobs/$id',
  'payload_type': 'text',
  'mode': 'embedded',
  'profile': 'standard',
  'algorithm_id': 'ss-v1',
  'algorithm_version': 1,
  'error_code': ?errorCode,
  'error_message': ?errorMessage,
  'result': ?result,
  'download_url': ?downloadUrl,
  'created_at': '2026-01-01T00:00:00Z',
};

JobResponse job({
  String status = 'queued',
  String id = 'job-1',
  String jobType = 'embed',
  Map<String, Object?>? result,
  String? downloadUrl,
}) => JobResponse.fromJson(
  jobJson(
    id: id,
    status: status,
    jobType: jobType,
    result: result,
    downloadUrl: downloadUrl,
  ),
);
CapacityResponse capacity({bool fits = true}) => CapacityResponse(
  profile: 'standard',
  durationS: 30,
  capacityBits: 1000,
  requiredBits: fits ? 100 : 5000,
  fits: fits,
  minDurationS: fits ? 3 : 150,
);

class FakeFileService implements FileService {
  PickedAudio? audio = PickedAudio(file: pickedFile('song.wav'), durationS: 30);
  PickedImage? image = PickedImage(
    file: pickedFile('logo.png'),
    width: 64,
    height: 64,
  );
  final saved = <String>[];
  final shared = <String>[];
  var downloads = 0;

  @override
  Future<PickedAudio?> pickAudio() async => audio;

  @override
  Future<PickedImage?> pickImage() async => image;

  @override
  Future<PickedFile> download(Uri url, {required String name}) async {
    downloads++;
    return pickedFile(name);
  }

  @override
  Future<void> save(PickedFile file) async => saved.add(file.name);

  @override
  Future<void> share(PickedFile file) async => shared.add(file.name);
}
