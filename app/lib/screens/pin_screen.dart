import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../main.dart';
import '../state.dart';
import '../theme.dart';

class PinScreen extends StatefulWidget {
  const PinScreen({super.key, required this.state});
  final AppState state;

  @override
  State<PinScreen> createState() => _PinScreenState();
}

class _PinScreenState extends State<PinScreen> {
  String _pin = '';
  bool _busy = false;
  final _focus = FocusNode();

  void _tap(String d) {
    if (_busy || _pin.length >= 6) return;
    setState(() => _pin += d);
  }

  void _back() {
    if (_pin.isNotEmpty) setState(() => _pin = _pin.substring(0, _pin.length - 1));
  }

  Future<void> _submit() async {
    if (_pin.length < 4 || _busy) return;
    setState(() => _busy = true);
    try {
      await widget.state.pinLogin(_pin);
    } catch (e) {
      if (mounted) toast(context, e);
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
          _pin = '';
        });
      }
    }
  }

  Future<void> _attendance() async {
    if (_pin.length < 4 || _busy) return;
    setState(() => _busy = true);
    try {
      final msg = await widget.state.attendance(_pin);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
            content: Text(msg, style: const TextStyle(fontSize: 17)),
            backgroundColor: K.ok,
            duration: const Duration(seconds: 4)));
      }
    } catch (e) {
      if (mounted) toast(context, e);
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
          _pin = '';
        });
      }
    }
  }

  KeyEventResult _key(FocusNode _, KeyEvent e) {
    if (e is! KeyDownEvent) return KeyEventResult.ignored;
    final ch = e.character;
    if (ch != null && RegExp(r'^[0-9]$').hasMatch(ch)) {
      _tap(ch);
    } else if (e.logicalKey == LogicalKeyboardKey.backspace) {
      _back();
    } else if (e.logicalKey == LogicalKeyboardKey.enter || e.logicalKey == LogicalKeyboardKey.numpadEnter) {
      _submit();
    } else {
      return KeyEventResult.ignored;
    }
    return KeyEventResult.handled;
  }

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: K.ink,
      body: Focus(
        focusNode: _focus,
        autofocus: true,
        onKeyEvent: _key,
        child: SafeArea(
          child: Stack(
            children: [
              Center(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(20),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Image.asset('assets/brand/logo-dark.png', height: 150),
                      Text('أدخل رمزك السري',
                          style: const TextStyle(color: K.cream, fontSize: 18, fontWeight: FontWeight.w600)),
                      const SizedBox(height: 18),
                      Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          for (var i = 0; i < 6; i++)
                            AnimatedContainer(
                              duration: const Duration(milliseconds: 120),
                              margin: const EdgeInsets.symmetric(horizontal: 7),
                              width: 16,
                              height: 16,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: i < _pin.length ? K.accent : Colors.transparent,
                                border: Border.all(
                                    color: i < 4 || i < _pin.length ? K.cream.withValues(alpha: .6) : K.cream.withValues(alpha: .18),
                                    width: 1.5),
                              ),
                            ),
                        ],
                      ),
                      const SizedBox(height: 28),
                      _pad(),
                      const SizedBox(height: 14),
                      TextButton.icon(
                        key: const Key('attendance'),
                        onPressed: _pin.length >= 4 && !_busy ? _attendance : null,
                        icon: const Icon(Icons.schedule_rounded),
                        label: const Text('حضور / انصراف', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
                        style: TextButton.styleFrom(
                          foregroundColor: K.cream,
                          disabledForegroundColor: K.cream.withValues(alpha: .3),
                          padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 12),
                          side: BorderSide(color: K.cream.withValues(alpha: _pin.length >= 4 ? .5 : .15)),
                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                        ),
                      ),
                      Text('اكتب رمزك واضغط هون لتسجّل دوامك',
                          style: TextStyle(color: K.cream.withValues(alpha: .4), fontSize: 12)),
                    ],
                  ),
                ),
              ),
              PositionedDirectional(
                top: 8,
                start: 8,
                child: Text(widget.state.deviceName, style: TextStyle(color: K.cream.withValues(alpha: .45))),
              ),
              PositionedDirectional(
                top: 0,
                end: 0,
                child: PopupMenuButton<String>(
                  icon: Icon(Icons.more_vert, color: K.cream.withValues(alpha: .45)),
                  onSelected: (_) => _confirmForget(),
                  itemBuilder: (_) => const [PopupMenuItem(value: 'forget', child: Text('فصل هذا الجهاز'))],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _pad() {
    Widget key(Widget child, VoidCallback? onTap, {Color? color}) => Padding(
          padding: const EdgeInsets.all(7),
          child: Material(
            color: color ?? K.ink2,
            borderRadius: BorderRadius.circular(18),
            child: InkWell(
              borderRadius: BorderRadius.circular(18),
              onTap: onTap,
              child: SizedBox(width: 84, height: 72, child: Center(child: child)),
            ),
          ),
        );
    Widget digit(String d) =>
        key(Text(d, style: const TextStyle(color: K.cream, fontSize: 28, fontWeight: FontWeight.w600)), () => _tap(d));

    return Directionality(
      textDirection: TextDirection.ltr,
      child: Column(
        children: [
          for (final row in const [
            ['1', '2', '3'],
            ['4', '5', '6'],
            ['7', '8', '9'],
          ])
            Row(mainAxisSize: MainAxisSize.min, children: [for (final d in row) digit(d)]),
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              key(const Icon(Icons.backspace_outlined, color: K.cream), _back),
              digit('0'),
              key(
                _busy
                    ? const SizedBox(
                        width: 26, height: 26, child: CircularProgressIndicator(color: Colors.white, strokeWidth: 3))
                    : const Icon(Icons.arrow_forward_rounded, color: Colors.white, size: 30),
                _pin.length >= 4 ? _submit : null,
                color: _pin.length >= 4 ? K.accent : K.ink2,
              ),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> _confirmForget() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('فصل الجهاز؟'),
        content: const Text('رح يحتاج صاحب المطعم يسجّل الجهاز من جديد.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('إلغاء')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('فصل')),
        ],
      ),
    );
    if (ok == true) await widget.state.forgetDevice();
  }
}
