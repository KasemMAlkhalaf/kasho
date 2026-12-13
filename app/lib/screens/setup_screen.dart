import 'package:flutter/material.dart';

import '../main.dart';
import '../state.dart';
import '../theme.dart';

/// First run: the owner or a manager signs in once to register this device
/// to a branch. After that, staff only ever type their PIN.
class SetupScreen extends StatefulWidget {
  const SetupScreen({super.key, required this.state});
  final AppState state;

  @override
  State<SetupScreen> createState() => _SetupScreenState();
}

class _SetupScreenState extends State<SetupScreen> {
  late final _server = TextEditingController(text: widget.state.server);
  final _phone = TextEditingController();
  final _password = TextEditingController();
  final _name = TextEditingController(text: 'كاشير 1');

  bool _busy = false;
  List<Map<String, dynamic>>? _restaurants;
  int? _restaurant;
  List<Map<String, dynamic>>? _branches;
  int? _branch;

  Future<void> _run(Future<void> Function() f) async {
    setState(() => _busy = true);
    try {
      await f();
    } catch (e) {
      if (mounted) toast(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _login() => _run(() async {
        final list = await widget.state.ownerLogin(_server.text, _phone.text, _password.text);
        _restaurants = list;
        if (list.length == 1) await _pickRestaurant(list.first['restaurant']['id']);
      });

  Future<void> _pickRestaurant(int id) async {
    _restaurant = id;
    _branches = await widget.state.branches(id);
    _branch = _branches!.length == 1 ? _branches!.first['id'] : null;
    setState(() {});
  }

  Future<void> _register() => _run(() => widget.state.registerDevice(
        restaurant: _restaurant!,
        branch: _branch!,
        name: _name.text.trim().isEmpty ? 'كاشير' : _name.text.trim(),
      ));

  @override
  Widget build(BuildContext context) {
    final step2 = _restaurants != null;
    return Scaffold(
      backgroundColor: K.ink,
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: Column(
              children: [
                Image.asset('assets/brand/logo-dark.png', height: 170),
                const SizedBox(height: 8),
                Card(
                  color: K.paper,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(step2 ? 'ربط الجهاز بالفرع' : 'تجهيز هذا الجهاز',
                            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w800)),
                        const SizedBox(height: 4),
                        Text(
                          step2
                              ? 'اختر الفرع واسم الجهاز. بعدها الموظفين بيدخلوا بالرمز السري بس.'
                              : 'مرة وحدة بس: صاحب المطعم أو المدير يدخل برقمه.',
                          style: const TextStyle(color: K.muted),
                        ),
                        const SizedBox(height: 20),
                        if (!step2) ..._loginFields() else ..._deviceFields(),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// The public demo build shows its demo account here (--dart-define=KASHO_DEMO_HINT=...).
  static const demoHint = String.fromEnvironment('KASHO_DEMO_HINT');

  List<Widget> _loginFields() => [
        if (demoHint.isNotEmpty) ...[
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
                color: const Color(0xFFFFF4E5),
                border: Border.all(color: const Color(0xFFF5C77E)),
                borderRadius: BorderRadius.circular(12)),
            child: const Text(demoHint, style: TextStyle(color: Color(0xFF7A4B00))),
          ),
          const SizedBox(height: 16),
        ],
        TextField(
          controller: _server,
          textDirection: TextDirection.ltr,
          decoration: const InputDecoration(labelText: 'عنوان السيرفر'),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _phone,
          keyboardType: TextInputType.phone,
          textDirection: TextDirection.ltr,
          decoration: const InputDecoration(labelText: 'رقم الهاتف', hintText: '09XXXXXXXX'),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _password,
          obscureText: true,
          decoration: const InputDecoration(labelText: 'كلمة المرور'),
          onSubmitted: (_) => _login(),
        ),
        const SizedBox(height: 20),
        FilledButton(onPressed: _busy ? null : _login, child: Text(_busy ? 'لحظة...' : 'دخول')),
      ];

  List<Widget> _deviceFields() => [
        if (_restaurants!.length > 1) ...[
          DropdownButtonFormField<int>(
            initialValue: _restaurant,
            decoration: const InputDecoration(labelText: 'المطعم'),
            items: [
              for (final m in _restaurants!)
                DropdownMenuItem(value: m['restaurant']['id'] as int, child: Text(m['restaurant']['name'])),
            ],
            onChanged: (v) => _run(() => _pickRestaurant(v!)),
          ),
          const SizedBox(height: 12),
        ],
        if (_branches != null)
          DropdownButtonFormField<int>(
            initialValue: _branch,
            decoration: const InputDecoration(labelText: 'الفرع'),
            items: [
              for (final b in _branches!) DropdownMenuItem(value: b['id'] as int, child: Text(b['name'])),
            ],
            onChanged: (v) => setState(() => _branch = v),
          ),
        const SizedBox(height: 12),
        TextField(controller: _name, decoration: const InputDecoration(labelText: 'اسم الجهاز')),
        const SizedBox(height: 20),
        FilledButton(
          onPressed: _busy || _branch == null ? null : _register,
          child: Text(_busy ? 'لحظة...' : 'تسجيل الجهاز'),
        ),
      ];
}
