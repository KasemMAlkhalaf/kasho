import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// What the device keeps so it can keep selling when the internet drops:
/// the menu, the open shift, staff who signed in here before (with a salted,
/// stretched hash of their PIN, never the PIN), and orders not yet sent.
class OfflineStore {
  OfflineStore(this._p);
  final SharedPreferences _p;

  // ---- menu & shift ----
  Map<String, dynamic>? get menu => _json('menu');
  Future<void> saveMenu(Map<String, dynamic> m) => _p.setString('menu', jsonEncode(m));

  /// The restaurant's subscription as the server last told it, so the
  /// device stops working offline once the cut-off (`blocks_at`) passes.
  Map<String, dynamic>? get subscription => _json('subscription');
  Future<void> saveSubscription(Map<String, dynamic> s) => _p.setString('subscription', jsonEncode(s));

  /// The branch's floor plan, so tables still show without internet.
  Map<String, dynamic>? get floors => _json('floors');
  Future<void> saveFloors(Map<String, dynamic> f) => _p.setString('floors', jsonEncode(f));

  Map<String, dynamic>? get shift => _json('shift');
  Future<void> saveShift(Map<String, dynamic>? s) =>
      s == null ? _p.remove('shift') : _p.setString('shift', jsonEncode(s));

  // ---- staff who may sign in offline ----
  Map<String, dynamic> get _staff => _json('staff') ?? {};

  Future<void> rememberStaff(Map<String, dynamic> member, Map<String, dynamic> branch, String pin) async {
    final salt = _salt();
    final all = _staff;
    all['${member['id']}'] = {
      'id': member['id'],
      'display_name': member['display_name'],
      'role': member['role'],
      'branch': branch,
      'salt': salt,
      'hash': pinHash(pin, salt),
    };
    await _p.setString('staff', jsonEncode(all));
  }

  /// The cached staff member whose PIN this is, or null.
  Map<String, dynamic>? checkPin(String pin) {
    for (final s in _staff.values) {
      if (pinHash(pin, s['salt']) == s['hash']) return Map<String, dynamic>.from(s);
    }
    return null;
  }

  /// Forget anyone the server no longer lists as active on this device.
  Future<void> keepOnlyStaff(Iterable<int> ids) async {
    final keep = ids.map((i) => '$i').toSet();
    final all = _staff..removeWhere((k, _) => !keep.contains(k));
    await _p.setString('staff', jsonEncode(all));
  }

  Future<void> forgetStaff(int id) async {
    final all = _staff..remove('$id');
    await _p.setString('staff', jsonEncode(all));
  }

  // ---- orders waiting to be sent ----
  List<Map<String, dynamic>> get queue => [
        for (final o in jsonDecode(_p.getString('queue') ?? '[]')) Map<String, dynamic>.from(o),
      ];
  Future<void> saveQueue(List<Map<String, dynamic>> q) => _p.setString('queue', jsonEncode(q));

  /// Temporary receipt number for an order made offline: م-1, م-2 … per day.
  Future<String> nextRef(String day) async {
    final n = _p.getString('ref_day') == day ? (_p.getInt('ref_n') ?? 0) + 1 : 1;
    await _p.setString('ref_day', day);
    await _p.setInt('ref_n', n);
    return 'م-$n';
  }

  Future<void> clearAll() async {
    for (final k in ['menu', 'shift', 'staff', 'queue', 'ref_day', 'ref_n', 'subscription', 'floors']) {
      await _p.remove(k);
    }
  }

  Map<String, dynamic>? _json(String key) {
    final s = _p.getString(key);
    return s == null ? null : Map<String, dynamic>.from(jsonDecode(s));
  }

  static String _salt() {
    final r = Random.secure();
    return base64Url.encode(List<int>.generate(16, (_) => r.nextInt(256)));
  }

  /// Stretched so a stolen device can't list PINs instantly.
  static String pinHash(String pin, String salt) {
    List<int> d = utf8.encode('$salt:$pin');
    for (var i = 0; i < 20000; i++) {
      d = sha256.convert(d).bytes;
    }
    return base64Url.encode(d);
  }
}
