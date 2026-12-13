// Sends bytes to a network printer (raw TCP, usually port 9100). Browsers
// can't open raw sockets, so on the web build printing reports itself as
// unavailable.
export 'transport_io.dart' if (dart.library.js_interop) 'transport_web.dart';
