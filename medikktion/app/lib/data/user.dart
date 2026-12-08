import 'package:firebase_auth/firebase_auth.dart';

/// Cómo se nombra a quien usa la app: «Usuario 1» (jefe) o «Usuario 2» (mecánico).
/// El nombre lo pone el asistente del portátil en la cuenta; nunca se muestra el email.
String userLabel() {
  try {
    final u = FirebaseAuth.instance.currentUser;
    if (u == null) return 'Demostración';
    final n = u.displayName ?? '';
    return n.isNotEmpty ? n : 'Usuario';
  } catch (_) {
    return 'Demostración';
  }
}

/// Usuario 1 (el titular) ve todo el historial y decide los precios.
/// Usuario 2 solo ve las lecturas mientras están en directo; las reglas de Firebase lo hacen cumplir.
bool isOwner() {
  try {
    final u = FirebaseAuth.instance.currentUser;
    if (u == null) return true; // demostración
    return (u.displayName ?? '') != 'Usuario 2';
  } catch (_) {
    return true;
  }
}
