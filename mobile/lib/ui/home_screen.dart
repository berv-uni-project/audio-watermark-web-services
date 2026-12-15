import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../state/providers.dart';
import 'embed_screen.dart';
import 'extract_screen.dart';
import 'history_screen.dart';

/// The signed-in app: Embed, Extract and Job history.
class HomeScreen extends ConsumerStatefulWidget {
  const HomeScreen({super.key});

  @override
  ConsumerState<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends ConsumerState<HomeScreen> {
  int _index = 0;

  static const _titles = ['Embed', 'Extract', 'Job history'];

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(_titles[_index]),
        actions: [
          IconButton(
            tooltip: 'Sign out',
            icon: const Icon(Icons.logout),
            onPressed: () => ref.read(authServiceProvider).signOut(),
          ),
        ],
      ),
      // IndexedStack keeps each tab's inputs while the user switches tabs.
      body: SafeArea(
        child: IndexedStack(
          index: _index,
          children: [
            const EmbedScreen(),
            const ExtractScreen(),
            // Rebuilt on every visit so the list is fresh.
            if (_index == 2) const HistoryScreen() else const SizedBox.shrink(),
          ],
        ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (i) => setState(() => _index = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.upload), label: 'Embed'),
          NavigationDestination(icon: Icon(Icons.download), label: 'Extract'),
          NavigationDestination(icon: Icon(Icons.history), label: 'History'),
        ],
      ),
    );
  }
}
