import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../data/repository.dart';
import '../data/session.dart';
import '../data/user.dart';
import '../theme.dart';
import 'instruments.dart';

/// Revisión visual: lo que el lector no ve (fugas, holguras, grietas...).
/// Cada punto: Bien / Regular / Mal, con nota y foto. Se guarda en la bitácora
/// (tipo «revision») y sale en el informe PDF. Vale la última marca de cada punto.
const _base = [
  'Fugas de aceite del motor',
  'Fugas hidráulicas (latiguillos y cilindros)',
  'Bulones y casquillos (holguras)',
  'Estructura y soldaduras (grietas)',
  'Neumáticos o cadenas',
  'Radiadores y enfriadores limpios',
  'Filtro de aire y admisión',
  'Cabina, cristales y asiento',
  'Luces, bocina y avisos',
  'Aspecto del aceite (motor e hidráulico)',
];
const _byClass = {
  'trituradora': ['Martillos, cuchillas o dientes', 'Rotor y rodamientos', 'Cintas transportadoras y rodillos'],
  'manipuladora': ['Pluma, brazo y articulaciones', 'Pinza o pulpo (giro y cierre)', 'Corona de giro'],
  'excavadora_20t': ['Pluma, brazo y articulaciones', 'Cazo y dientes', 'Corona de giro'],
  'excavadora_grande': ['Pluma, brazo y articulaciones', 'Cazo y dientes', 'Corona de giro'],
  'cargadora_ruedas': ['Articulación central', 'Cazo y cuchilla'],
  'camion': ['Frenos y pastillas', 'Chasis y suspensión', 'Grúa: cilindros, bulones y fugas'],
};

const _states = {
  'bien': ('Bien', Icons.check_circle_outline),
  'regular': ('Regular', Icons.error_outline),
  'mal': ('Mal', Icons.cancel_outlined),
};

class InspectionPanel extends StatefulWidget {
  final Session s;
  final SessionRepository repo;
  const InspectionPanel({super.key, required this.s, required this.repo});
  @override
  State<InspectionPanel> createState() => _InspectionPanelState();
}

class _InspectionPanelState extends State<InspectionPanel> {
  bool _busy = false;

  List<String> get _items {
    final cls = '${widget.s.machine['machine_class'] ?? ''}';
    return [..._base, ...?_byClass[cls]];
  }

  Future<void> _mark(String item, String state, Map<String, dynamic>? prev, {bool withPhoto = false}) async {
    String? img = prev?['image'] as String?;   // la foto y la nota anteriores se conservan al cambiar el estado
    if (withPhoto) {
      final x = await ImagePicker().pickImage(source: ImageSource.camera, maxWidth: 1280, maxHeight: 1280, imageQuality: 55);
      if (x == null) return;
      final bytes = await x.readAsBytes();
      if (bytes.length > 700 * 1024) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('La foto es demasiado grande.')));
        }
        return;
      }
      img = base64Encode(bytes);
    }
    String note = '${prev?['text'] ?? ''}';
    if (state != 'bien' && !withPhoto && mounted) note = await _ask(item, note) ?? note;
    setState(() => _busy = true);
    await widget.repo.addJournal(widget.s.id, {
      'type': 'revision', 'item': item, 'estado': state, 'text': note.trim(), 'by': userLabel(),
      if (img != null) 'image': img,
    });
    if (mounted) setState(() => _busy = false);
  }

  Future<String?> _ask(String item, String current) {
    final c = TextEditingController(text: current);
    return showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: context.p.surface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        title: Text(item, style: tx(context, 15)),
        content: TextField(controller: c, minLines: 2, maxLines: 4, autofocus: true, style: tx(context, 14),
            decoration: const InputDecoration(hintText: '¿Qué has visto? (opcional)')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text('Sin cambios', style: tx(context, 13, color: context.p.text3))),
          TextButton(onPressed: () => Navigator.pop(ctx, c.text),
              child: Text('Guardar', style: tx(context, 13, color: context.p.gold, w: FontWeight.w600))),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final p = context.p;
    return StreamBuilder<List<Map<String, dynamic>>>(
      stream: widget.repo.journal(widget.s.id),
      builder: (context, snap) {
        // la bitácora llega de la más nueva a la más antigua: la primera de cada punto es la que vale
        final last = <String, Map<String, dynamic>>{};
        for (final e in snap.data ?? const <Map<String, dynamic>>[]) {
          if (e['type'] == 'revision') last.putIfAbsent('${e['item']}', () => e);
        }
        final done = last.length, bad = last.values.where((e) => e['estado'] == 'mal').length;
        return Panel(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 6),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(child: Text('$done de ${_items.length} revisados${bad > 0 ? ' · $bad mal' : ''}',
                  style: tx(context, 13, color: p.text2))),
              if (_busy) const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 1.4)),
            ]),
            for (final item in _items) _row(context, item, last[item]),
          ]),
        );
      },
    );
  }

  Widget _row(BuildContext context, String item, Map<String, dynamic>? e) {
    final p = context.p;
    final cur = '${e?['estado'] ?? ''}';
    Color col(String k) => switch (k) { 'bien' => p.ok, 'regular' => p.warn, _ => p.danger };
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 10),
      decoration: BoxDecoration(border: Border(top: BorderSide(color: p.line))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(item, style: tx(context, 13.5))),
          IconButton(
            tooltip: 'Foto',
            visualDensity: VisualDensity.compact,
            onPressed: _busy ? null : () => _mark(item, cur.isEmpty ? 'regular' : cur, e, withPhoto: true),
            icon: Icon(Icons.photo_camera_outlined, size: 19, color: p.gold),
          ),
        ]),
        const SizedBox(height: 6),
        Row(children: [
          for (final k in _states.keys) ...[
            Expanded(
              child: OutlinedButton.icon(
                onPressed: _busy ? null : () => _mark(item, k, e),
                icon: Icon(_states[k]!.$2, size: 16, color: cur == k ? col(k) : p.text3),
                label: Text(_states[k]!.$1,
                    style: tx(context, 12.5, w: cur == k ? FontWeight.w700 : FontWeight.w400,
                        color: cur == k ? p.text : p.text2)),
                style: OutlinedButton.styleFrom(
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  side: BorderSide(color: cur == k ? col(k) : p.line2, width: cur == k ? 2 : 1),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
                ),
              ),
            ),
            if (k != 'mal') const SizedBox(width: 6),
          ],
        ]),
        if (e != null && ('${e['text'] ?? ''}'.isNotEmpty || e['image'] != null)) ...[
          const SizedBox(height: 6),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (e['image'] != null)
              Padding(
                padding: const EdgeInsets.only(right: 10),
                child: ClipRRect(borderRadius: BorderRadius.circular(6),
                    child: Image.memory(base64Decode('${e['image']}'), width: 56, height: 56, fit: BoxFit.cover)),
              ),
            Expanded(child: Text('${e['text'] ?? ''}', style: tx(context, 12.5, color: p.text2, h: 1.45))),
          ]),
        ],
      ]),
    );
  }
}
