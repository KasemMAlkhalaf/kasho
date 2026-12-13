import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../models.dart';
import '../theme.dart';

/// On-screen receipt. Printing to the receipt printer comes with the
/// printing phase; this is the same layout the printer will use.
class ReceiptDialog extends StatelessWidget {
  const ReceiptDialog({super.key, required this.order, required this.restaurant});
  final Map<String, dynamic> order;
  final String restaurant;

  @override
  Widget build(BuildContext context) {
    final paid = order['payments'] as List;
    final change = parseNum(order['change_due']);
    final at = DateTime.tryParse('${order['created_at']}')?.toLocal();
    return Dialog(
      child: SizedBox(
        width: 380,
        child: Padding(
          padding: const EdgeInsets.all(22),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(restaurant, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
              Text('${order['branch_name']} · ${orderTypes[order['type']] ?? ''}${order['table'] != '' ? ' · طاولة ${order['table']}' : ''}',
                  style: const TextStyle(color: K.muted)),
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 6),
                decoration: BoxDecoration(color: K.ink, borderRadius: BorderRadius.circular(14)),
                child: Text('#${order['number'] ?? order['device_ref']}',
                    style: const TextStyle(color: K.cream, fontSize: 34, fontWeight: FontWeight.w800)),
              ),
              if (order['offline'] == true)
                const Padding(
                  padding: EdgeInsets.only(top: 8),
                  child: Text('رقم مؤقت · الطلب محفوظ على الجهاز وبينبعت لما يرجع النت',
                      textAlign: TextAlign.center, style: TextStyle(color: K.accent, fontSize: 12)),
                ),
              if (at != null)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(DateFormat('yyyy/MM/dd  HH:mm', 'en').format(at), style: const TextStyle(color: K.muted)),
                ),
              const Divider(height: 26, color: K.line),
              for (final l in order['lines'] as List)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    SizedBox(width: 30, child: Text('${l['qty']}×', style: const TextStyle(fontWeight: FontWeight.w700))),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(l['size_name'] == '' ? l['name'] : '${l['name']} · ${l['size_name']}'),
                        if ((l['modifiers'] as List).isNotEmpty)
                          Text((l['modifiers'] as List).map((m) => m['name']).join('، '),
                              style: const TextStyle(fontSize: 12, color: K.muted)),
                      ]),
                    ),
                    Text(syp(parseNum(l['line_total']))),
                  ]),
                ),
              const Divider(height: 22, color: K.line),
              if (parseNum(order['discount']) > 0) _row('الخصم', '- ${syp(parseNum(order['discount']))}'),
              _row('المجموع', syp(parseNum(order['total'])), bold: true),
              for (final p in paid)
                _row(
                  p['method'] == 'card' ? 'بطاقة' : (p['currency'] == 'USD' ? 'نقدي دولار' : 'نقدي'),
                  p['currency'] == 'USD' ? usd(parseNum(p['amount'])) : syp(parseNum(p['amount'])),
                ),
              if (change > 0) _row('الباقي للزبون', syp(change), bold: true, color: K.ok),
              const SizedBox(height: 18),
              SizedBox(
                width: double.infinity,
                child: FilledButton(onPressed: () => Navigator.pop(context), child: const Text('طلب جديد')),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _row(String a, String b, {bool bold = false, Color? color}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(children: [
          Expanded(
            child: Text(a,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w400, color: color)),
          ),
          Text(b, style: TextStyle(fontWeight: bold ? FontWeight.w800 : FontWeight.w600, fontSize: bold ? 17 : 14, color: color)),
        ]),
      );
}
