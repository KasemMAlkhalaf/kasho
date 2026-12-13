import 'dart:io';
import 'dart:typed_data';

const bool printingSupported = true;

Future<void> sendToPrinter(String host, int port, Uint8List bytes) async {
  final Socket socket;
  try {
    socket = await Socket.connect(host, port, timeout: const Duration(seconds: 5));
  } on SocketException {
    throw Exception('الطابعة $host ما عم ترد. تأكد إنها شغّالة وعلى نفس الشبكة.');
  }
  try {
    socket.add(bytes);
    await socket.flush();
  } finally {
    await socket.close();
  }
}
