import 'package:connectivity_plus/connectivity_plus.dart';

/// Whether the device has a network connection. The state layer depends on this interface,
/// so tests use a fake.
abstract interface class NetworkStatus {
  /// True when at least one network interface is up.
  Future<bool> get isOnline;

  /// Emits the new value whenever connectivity changes.
  Stream<bool> get onlineChanges;
}

/// [NetworkStatus] backed by `connectivity_plus`. It reports the interface state, not whether
/// the server is reachable, so the repository's transport errors still matter.
class ConnectivityPlusNetworkStatus implements NetworkStatus {
  ConnectivityPlusNetworkStatus([Connectivity? connectivity])
    : _connectivity = connectivity ?? Connectivity();

  final Connectivity _connectivity;

  @override
  Future<bool> get isOnline async =>
      _hasConnection(await _connectivity.checkConnectivity());

  @override
  Stream<bool> get onlineChanges =>
      _connectivity.onConnectivityChanged.map(_hasConnection).distinct();

  static bool _hasConnection(List<ConnectivityResult> results) =>
      results.any((r) => r != ConnectivityResult.none);
}
