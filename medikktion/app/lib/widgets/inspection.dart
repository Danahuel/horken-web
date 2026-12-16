import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';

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
  'Aire acondicionado',
  'Calefacción',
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

/// Ayuda de cada punto: qué es, dónde mirar y cuándo está mal.
const _help = {
  'Fugas de aceite del motor': (
    'Aceite que se escapa del motor.',
    'Alrededor del motor, debajo (en el suelo o la bandeja), juntas de la tapa de balancines y del cárter.',
    'Gotas que caen, zonas mojadas y brillantes o barro pegado con aceite. Un poco de polvo húmedo es normal.'),
  'Fugas hidráulicas (latiguillos y cilindros)': (
    'Latiguillos: las mangueras negras gruesas que llevan el aceite hidráulico. Cilindros: los «pistones» que mueven brazo, pluma, cazo o pinza.',
    'A lo largo de las mangueras, en sus racores (las tuercas de los extremos) y en el vástago brillante de cada cilindro.',
    'Gotas, aceite que chorrea por el vástago, mangueras agrietadas, hinchadas o con la malla de acero a la vista.'),
  'Bulones y casquillos (holguras)': (
    'Los bulones son los ejes gruesos de acero que unen las piezas que giran entre sí (por ejemplo, brazo con pluma). El casquillo es el anillo por donde gira el bulón.',
    'En cada articulación del brazo, la pluma, el cazo o la pinza, y en las patas de los cilindros.',
    'Que la pieza «baile» o suene «clac» al cambiar de sentido el movimiento, o que el bulón se vea desplazado o sin su seguro. Pide al operario mover despacio adelante y atrás y mira la articulación.'),
  'Estructura y soldaduras (grietas)': (
    'El chasis y las chapas que aguantan el peso.',
    'Uniones soldadas del brazo y la pluma, alrededor de los bulones, el chasis y los apoyos del motor.',
    'Líneas finas de óxido o pintura rota en una soldadura, chapas dobladas o soldaduras de reparación nuevas.'),
  'Neumáticos o cadenas': (
    'Ruedas o cadenas (orugas) de la máquina.',
    'Dibujo de las ruedas y sus flancos. En cadenas: las tejas, los rodillos y la rueda dentada (cabilla).',
    'Ruedas sin dibujo, cortes o bultos. Cadenas destensadas, dientes de la rueda dentada en punta o rodillos que no giran.'),
  'Radiadores y enfriadores limpios': (
    'Los panales que enfrían el agua del motor, el aceite hidráulico y el aire del turbo.',
    'Detrás de la rejilla del motor, mirando con una linterna entre las láminas.',
    'Panales tapados de polvo, paja o aceite. Si no pasa la luz, la máquina se calienta.'),
  'Filtro de aire y admisión': (
    'El filtro por donde respira el motor.',
    'Caja del filtro de aire y su indicador (si lo tiene), y las mangueras hasta el turbo.',
    'Indicador en rojo, filtro muy negro, abrazaderas sueltas o mangueras rotas (entra polvo al motor).'),
  'Cabina, cristales y asiento': (
    'Puesto del operario.',
    'Cristales, puerta, asiento, cinturón y mandos.',
    'Cristales rotos, asiento roto, mandos flojos o pantallas con avisos encendidos.'),
  'Aire acondicionado': (
    'El aire frío de la cabina. Repararlo (gas, compresor) puede costar de unos cientos a más de mil euros.',
    'Motor en marcha, aire al máximo y ventilador al máximo. A los 5 minutos pon un termómetro en la rejilla. '
        'Al encenderlo se oye un «clac» en el motor: es el compresor enganchando.',
    'Sale a más de 10 °C, no se oye el compresor, huele raro o gotea agua dentro de la cabina.'),
  'Calefacción': (
    'El aire caliente de la cabina. Usa el agua caliente del motor.',
    'Con el motor ya caliente, calefacción al máximo y ventilador al máximo. Toca el aire de la rejilla.',
    'Sale tibio o frío (grifo de calefacción, radiador interior o termostato), huele a anticongelante o se empañan los cristales.'),
  'Luces, bocina y avisos': (
    'Todo lo que avisa o alumbra.',
    'Encender luces de trabajo, rotativo, bocina y alarma de marcha atrás.',
    'Algo que no funciona. Es barato, pero en una inspección se apunta.'),
  'Aspecto del aceite (motor e hidráulico)': (
    'Color y nivel del aceite.',
    'Varilla del motor y visor (ventanita) del depósito hidráulico.',
    'Aceite lechoso o color café con leche (agua dentro), olor a quemado o nivel bajo.'),
  'Martillos, cuchillas o dientes': (
    'Las piezas que trituran el material.',
    'Dentro de la cámara de trituración, con la máquina PARADA y bloqueada.',
    'Piezas muy gastadas, redondeadas, rotas o que faltan.'),
  'Rotor y rodamientos': (
    'El rodillo grande que gira con los martillos, y los rodamientos que lo sujetan.',
    'Soportes de los extremos del rotor.',
    'Ruidos, calor excesivo en los soportes o grasa quemada.'),
  'Cintas transportadoras y rodillos': (
    'Las cintas que sacan el material.',
    'La banda, sus bordes y los rodillos de debajo.',
    'Banda rota o descentrada, rodillos que no giran o están agarrotados.'),
  'Pluma, brazo y articulaciones': (
    'El brazo de trabajo: la pluma es la parte grande pegada a la máquina, el brazo la siguiente.',
    'Soldaduras, bulones y cilindros de toda la pluma y el brazo.',
    'Grietas, holguras al moverlo o cilindros que pierden aceite.'),
  'Pinza o pulpo (giro y cierre)': (
    'La herramienta del final que agarra el material.',
    'Que gire en los dos sentidos y que cierre bien. Puntas de los dedos.',
    'Que se quede a medias, gire a golpes, no cierre del todo o tenga dedos rotos.'),
  'Corona de giro': (
    'El rodamiento grande sobre el que gira toda la parte de arriba de la máquina.',
    'Debajo de la cabina, donde se une la parte de arriba con el chasis.',
    'Holgura: al levantar el brazo, la parte de arriba se inclina o hace «clac». Tornillos flojos o que faltan.'),
  'Cazo y dientes': (
    'La pala del final del brazo y sus dientes.',
    'Cuchilla, laterales y dientes del cazo.',
    'Dientes que faltan o muy gastados, cuchilla rota o grietas.'),
  'Articulación central': (
    'La unión que permite doblar la cargadora por la mitad para girar.',
    'En el centro de la máquina, entre las ruedas de delante y las de detrás.',
    'Holgura o golpes al girar el volante de un lado a otro con la máquina parada.'),
  'Cazo y cuchilla': (
    'La pala de la cargadora.',
    'Cuchilla de abajo, laterales y anclajes.',
    'Cuchilla gastada o rota, grietas en los anclajes.'),
  'Frenos y pastillas': (
    'Frenos del camión.',
    'Por detrás de las ruedas: discos o tambores. Ruido de aire de los frenos.',
    'Disco con escalón muy marcado, fugas de aire (se oye un silbido) o testigos encendidos.'),
  'Chasis y suspensión': (
    'Los largueros del camión y las ballestas o la suspensión.',
    'Por debajo, a lo largo del chasis y en las ballestas.',
    'Hojas de ballesta rotas, grietas u óxido profundo en el chasis.'),
  'Grúa: cilindros, bulones y fugas': (
    'La grúa del camión.',
    'Cilindros, mangueras, bulones y la base de la grúa.',
    'Fugas, holguras, que baje sola con peso o grietas en la base.'),
};

/// Palabras de búsqueda (en inglés hay muchas más fotos de maquinaria).
const _searchWords = {
  'Fugas de aceite del motor': 'engine oil leak',
  'Fugas hidráulicas (latiguillos y cilindros)': 'hydraulic hose cylinder leak',
  'Bulones y casquillos (holguras)': 'boom pin bushing',
  'Estructura y soldaduras (grietas)': 'boom crack weld',
  'Neumáticos o cadenas': 'undercarriage tires',
  'Radiadores y enfriadores limpios': 'radiator cooler',
  'Filtro de aire y admisión': 'air filter',
  'Cabina, cristales y asiento': 'cab interior',
  'Aire acondicionado': 'air conditioning cab',
  'Calefacción': 'cab heater',
  'Luces, bocina y avisos': 'work lights',
  'Aspecto del aceite (motor e hidráulico)': 'hydraulic oil sight glass',
  'Martillos, cuchillas o dientes': 'hammers teeth',
  'Rotor y rodamientos': 'rotor bearing',
  'Cintas transportadoras y rodillos': 'conveyor belt',
  'Pluma, brazo y articulaciones': 'boom stick pins',
  'Pinza o pulpo (giro y cierre)': 'grapple rotator',
  'Corona de giro': 'slewing ring',
  'Cazo y dientes': 'bucket teeth',
  'Articulación central': 'articulation joint',
  'Cazo y cuchilla': 'bucket cutting edge',
  'Frenos y pastillas': 'brakes',
  'Chasis y suspensión': 'chassis leaf spring',
  'Grúa: cilindros, bulones y fugas': 'crane cylinder',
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

  /// Abre en el navegador fotos reales de ese punto en esta marca y modelo (búsqueda de imágenes).
  void _photosOnline(String item) {
    final m = widget.s.machine;
    final q = [widget.s.brand, '${m['model'] ?? ''}', _searchWords[item] ?? item]
        .where((x) => x.trim().isNotEmpty).join(' ');
    launchUrl(Uri.https('www.google.com', '/search', {'q': q, 'tbm': 'isch'}), mode: LaunchMode.externalApplication);
  }

  void _explain(String item) {
    final h = _help[item]!;
    Widget part(String t, String v) => Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(t, style: tx(context, 12, w: FontWeight.w700, color: context.p.text2)),
            const SizedBox(height: 3),
            Text(v, style: tx(context, 14, h: 1.45)),
          ]),
        );
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: context.p.surface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        title: Text(item, style: tx(context, 16)),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            part('Qué es', h.$1),
            part('Dónde mirar', h.$2),
            part('Está mal si...', h.$3),
          ]),
        ),
        actions: [
          TextButton.icon(
            onPressed: () => _photosOnline(item),
            icon: Icon(Icons.image_search, size: 18, color: context.p.text2),
            label: Text('Ver fotos en internet', style: tx(context, 13, color: context.p.text2)),
          ),
          TextButton(onPressed: () => Navigator.pop(ctx),
              child: Text('Entendido', style: tx(context, 13, color: context.p.gold, w: FontWeight.w600))),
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
          if (_help.containsKey(item))
            IconButton(
              tooltip: '¿Qué es?',
              visualDensity: VisualDensity.compact,
              onPressed: () => _explain(item),
              icon: Icon(Icons.help_outline, size: 19, color: p.text2),
            ),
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
