import 'dart:io';
import 'dart:ui' as ui;

import 'package:audio_metadata_reader/audio_metadata_reader.dart';
import 'package:file_picker/file_picker.dart';
import 'package:http/http.dart' as http;
import 'package:share_plus/share_plus.dart';

import 'app_failure.dart';
import 'watermark_repository.dart';

/// An audio file with the values the capacity estimate needs.
class PickedAudio {
  const PickedAudio({
    required this.file,
    required this.durationS,
    this.sampleRate,
  });

  final PickedFile file;
  final double durationS;
  final int? sampleRate;
}

/// An image file with its pixel size.
class PickedImage {
  const PickedImage({
    required this.file,
    required this.width,
    required this.height,
  });

  final PickedFile file;
  final int width;
  final int height;
}

/// Device features the screens use: file pickers, download and share. Tests use a fake.
///
/// Pickers return null when the user cancels. Every method throws [AppFailure] and nothing
/// else.
abstract interface class FileService {
  Future<PickedAudio?> pickAudio();

  Future<PickedImage?> pickImage();

  /// Fetches a file from a time-limited URL.
  Future<PickedFile> download(Uri url, {required String name});

  /// Lets the user choose where to save [file].
  Future<void> save(PickedFile file);

  /// Opens the system share sheet for [file].
  Future<void> share(PickedFile file);
}

/// [FileService] backed by `file_picker`, `share_plus` and `package:http`.
class DeviceFileService implements FileService {
  DeviceFileService({required this.client});

  static const audioExtensions = ['wav', 'flac', 'mp3', 'ogg', 'm4a'];
  static const imageExtensions = ['png', 'jpg', 'jpeg', 'bmp', 'gif', 'webp'];

  final http.Client client;

  @override
  Future<PickedAudio?> pickAudio() async {
    try {
      final picked = await FilePicker.pickFile(
        type: FileType.custom,
        allowedExtensions: audioExtensions,
      );
      if (picked == null) {
        return null;
      }
      final bytes = await picked.readAsBytes();
      final path = picked.path;
      final metadata = path == null ? null : readMetadata(File(path));
      final duration = metadata?.duration;
      if (duration == null || duration == Duration.zero) {
        throw const AppFailure(
          FailureKind.validation,
          'Could not read the length of this audio file. Choose another file.',
        );
      }
      return PickedAudio(
        file: PickedFile(
          name: picked.name,
          bytes: bytes,
          contentType: _audioMime(picked.name),
        ),
        durationS: duration.inMicroseconds / Duration.microsecondsPerSecond,
        sampleRate: metadata?.sampleRate,
      );
    } on Object catch (e) {
      throw AppFailure.fromException(e);
    }
  }

  @override
  Future<PickedImage?> pickImage() async {
    try {
      final picked = await FilePicker.pickFile(
        type: FileType.custom,
        allowedExtensions: imageExtensions,
      );
      if (picked == null) {
        return null;
      }
      final bytes = await picked.readAsBytes();
      final codec = await ui.instantiateImageCodec(bytes);
      final frame = await codec.getNextFrame();
      final width = frame.image.width;
      final height = frame.image.height;
      frame.image.dispose();
      codec.dispose();
      return PickedImage(
        file: PickedFile(
          name: picked.name,
          bytes: bytes,
          contentType: _imageMime(picked.name),
        ),
        width: width,
        height: height,
      );
    } on Object catch (e) {
      throw AppFailure.fromException(e);
    }
  }

  @override
  Future<PickedFile> download(Uri url, {required String name}) async {
    try {
      // The URL is pre-signed. Do not add the bearer token.
      final response = await client.get(url);
      if (response.statusCode < 200 || response.statusCode >= 300) {
        throw AppFailure(
          FailureKind.uploadFailed,
          'Downloading $name failed. Try again.',
          statusCode: response.statusCode,
        );
      }
      return PickedFile(
        name: name,
        bytes: response.bodyBytes,
        contentType: response.headers['content-type'],
      );
    } on Object catch (e) {
      throw AppFailure.fromException(e);
    }
  }

  @override
  Future<void> save(PickedFile file) async {
    try {
      await FilePicker.saveFile(
        fileName: file.name,
        bytes: file.bytes,
        mimeType: file.contentType ?? 'application/octet-stream',
      );
    } on Object catch (e) {
      throw AppFailure.fromException(e);
    }
  }

  @override
  Future<void> share(PickedFile file) async {
    try {
      await SharePlus.instance.share(
        ShareParams(
          files: [
            XFile.fromData(
              file.bytes,
              name: file.name,
              mimeType: file.contentType,
            ),
          ],
        ),
      );
    } on Object catch (e) {
      throw AppFailure.fromException(e);
    }
  }

  static String? _audioMime(String name) => switch (_extension(name)) {
    'wav' => 'audio/wav',
    'flac' => 'audio/flac',
    'mp3' => 'audio/mpeg',
    'ogg' => 'audio/ogg',
    'm4a' => 'audio/mp4',
    _ => null,
  };

  static String? _imageMime(String name) => switch (_extension(name)) {
    'png' => 'image/png',
    'jpg' || 'jpeg' => 'image/jpeg',
    'bmp' => 'image/bmp',
    'gif' => 'image/gif',
    'webp' => 'image/webp',
    _ => null,
  };

  static String _extension(String name) =>
      name.contains('.') ? name.split('.').last.toLowerCase() : '';
}
