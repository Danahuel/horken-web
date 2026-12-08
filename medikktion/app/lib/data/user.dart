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
