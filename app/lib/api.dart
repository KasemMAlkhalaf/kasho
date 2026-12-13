import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

class ApiError implements Exception {
  ApiError(this.message, [this.status = 0]);
  final String message;
  final int status;
  bool get unauthorized => status == 401;
  @override
  String toString() => message;
}

/// Talks to the Kasho server. The device key identifies this machine; the
/// token identifies whoever is signed in on it right now.
class Api {
  Api({required this.baseUrl, this.deviceKey, this.token, http.Client? client}) : _http = client ?? http.Client();

  String baseUrl;
  String? deviceKey;
  String? token;
  final http.Client _http;

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = baseUrl.endsWith('/') ? baseUrl.substring(0, baseUrl.length - 1) : baseUrl;
    return Uri.parse('$base$path').replace(queryParameters: query);
  }

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Authorization': ?(token == null ? null : 'Bearer $token'),
        'X-Device-Key': ?deviceKey,
      };

  Future<dynamic> get(String path, [Map<String, String>? query]) =>
      _send(() => _http.get(_uri(path, query), headers: _headers));

  Future<dynamic> post(String path, [Object? body]) =>
      _send(() => _http.post(_uri(path), headers: _headers, body: jsonEncode(body ?? {})));

  Future<dynamic> put(String path, [Object? body]) =>
      _send(() => _http.put(_uri(path), headers: _headers, body: jsonEncode(body ?? {})));

  Future<dynamic> patch(String path, [Object? body]) =>
      _send(() => _http.patch(_uri(path), headers: _headers, body: jsonEncode(body ?? {})));

  Future<dynamic> delete(String path) => _send(() => _http.delete(_uri(path), headers: _headers));

  Future<dynamic> _send(Future<http.Response> Function() request) async {
    final http.Response res;
    try {
      res = await request().timeout(const Duration(seconds: 20));
    } on TimeoutException {
      throw ApiError('السيرفر ما عم يرد، تأكد من الإنترنت.');
    } catch (_) {
      throw ApiError('ما في اتصال بالسيرفر.');
    }
    final text = utf8.decode(res.bodyBytes);
    final data = text.isEmpty ? null : _tryJson(text);
    if (res.statusCode >= 200 && res.statusCode < 300) return data;
    throw ApiError(errorText(data) ?? 'خطأ من السيرفر (${res.statusCode}).', res.statusCode);
  }

  static dynamic _tryJson(String s) {
    try {
      return jsonDecode(s);
    } catch (_) {
      return null;
    }
  }

  /// DRF errors come as {"detail": ".."}, {"field": [".."]} or [".."].
  static String? errorText(dynamic data) {
    if (data == null) return null;
    if (data is String) return data;
    if (data is List) return data.map(errorText).whereType<String>().join('\n');
    if (data is Map) {
      if (data['detail'] != null) return errorText(data['detail']);
      return data.values.map(errorText).whereType<String>().join('\n');
    }
    return data.toString();
  }
}
