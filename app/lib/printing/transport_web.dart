import 'dart:typed_data';

const bool printingSupported = false;

Future<void> sendToPrinter(String host, int port, Uint8List bytes) async {
  throw Exception('الطباعة بتشتغل من تطبيق أندرويد أو ويندوز، مو من المتصفح.');
}
