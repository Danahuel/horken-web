# Guía de montaje — Medikktion

Sigue los pasos en orden. Cuando estés delante del ordenador, abre esta guía y dime en qué paso estás:
te acompaño en cada uno. Si algo sale distinto a lo que pone aquí, mándame una foto de la pantalla.

**Tiempo total aproximado:** 45–60 minutos la primera vez.
**Necesitas:** el portátil Windows, tu móvil Android, tu correo de Hostinger (p. ej. `info@tudominio.com`) y conexión a internet.

---

## Paso 1 · Descargar el programa en el portátil (5 min)

1. En el portátil, abre el repositorio de Medikktion en GitHub.
2. Botón verde **Code** → **Download ZIP**.
3. Descomprime el ZIP en `C:\Medikktion` (clic derecho → Extraer todo).
   El programa del portátil queda en la carpeta `portatil`.

## Paso 2 · Instalar Python (5 min)

1. https://www.python.org/downloads/windows/ → descarga **Python 3.12** ("Windows installer 64-bit").
2. Al instalar, **marca la casilla "Add python.exe to PATH"** (abajo del todo) → *Install Now*.
3. Abre la carpeta `portatil` y haz **doble clic en `instalar_windows.bat`**.
   Tarda unos minutos. Al final verás "Listo".

> Si más adelante, con el lector conectado, el programa dice que la DLL "no es de 64 bits",
> desinstala Python e instala el de **32 bits** ("Windows installer (32-bit)"). Te avisaré si hace falta.

## Paso 3 · Probar sin máquina (2 min)

El instalador deja un icono **Medikktion** en el escritorio (si no aparece: doble clic en `portatil\Medikktion.bat`).
Se abre la **estación de lectura**: una ventana negra y amarilla con todo lo necesario.

1. Arriba a la izquierda, pestaña **PRUEBA** → elige una máquina simulada (hay siete: Caterpillar 320,
   Fuchs MHL350, Hamm H13i, Arjes VZ950, **Hammel VB 750 DK** (perfecta, sin averías), **Terex Ecotec TDS 820**
   y **Vermeer HG4000** (2 averías: filtro de partículas y aceite hidráulico caliente)).
2. Botón amarillo **EMPEZAR LECTURA**. Verás la máquina, sus averías y los valores moviéndose.
3. **PARAR LECTURA**: queda en el **Libro de lecturas** con su informe PDF.

**Si esto funciona, el programa está bien instalado.** (El menú de texto `diagnostico.bat` sigue disponible
como alternativa.)

**Cuánto tarda una lectura:** con la máquina simulada, unos 4 segundos para tenerlo todo (identificación,
horas de cada centralita, averías activas e históricas). En una máquina real calcula entre 10 y 30 segundos;
los valores en vivo siguen actualizándose mientras la lectura esté abierta. La prueba de bombas son unos
5-10 minutos más, porque depende del mecánico.

### A quién se envía el informe

El informe sale siempre **desde tu correo de Hostinger**. El destinatario lo escribes tú en cada lectura:
en el portátil, abajo, casilla **Email del cliente** → **Enviar informe** (o en la app, pestaña *Informe*).
Puedes poner varios separados por comas. No hay destinatarios fijos.

### Precios: con o sin importes para cada cliente

- **En el portátil**: interruptor **Precios en informe y app** antes de empezar, y el mismo interruptor
  **Precios** abajo durante la lectura.
- **En la app**: botón **€** arriba en la ficha de la máquina (tachado = sin precios).
- Lo que elijas vale para esa lectura: el PDF, el email y las dos apps salen **sin ningún importe**
  (averías, procedimientos, piezas y dificultad sí). Se puede cambiar en cualquier momento antes de enviar.
- Si quieres que por defecto salgan siempre sin precios: en `config.json`, `"mostrar_precios": false`.

## Paso 4 · Crear el proyecto de Firebase (10 min)

1. Entra en https://console.firebase.google.com con tu cuenta de Google.
2. **Crear un proyecto** → nombre `medikktion` → desactiva Google Analytics (no hace falta) → Crear.
3. Plan: deja el gratuito (**Spark**). No metas tarjeta.
4. Rueda dentada ⚙ (arriba a la izquierda) → **Configuración del proyecto** → pestaña **Cuentas de servicio**
   → botón **Generar nueva clave privada** → Generar clave.
   Se descarga un archivo `.json`. **Ese archivo es la llave de tu base de datos: no se lo mandes a nadie.**

El resto (base de datos, usuarios, reglas de seguridad, registrar la app) lo hace el asistente en el paso 6.

## Paso 5 · Correo de Hostinger (5 min)

Sirve para que el portátil envíe los informes (y el email de bienvenida con la contraseña de la app)
desde tu correo de Hostinger.

1. Entra en **hPanel** (hpanel.hostinger.com) → **Correos** → **Cuentas de correo**.
2. Si aún no tienes buzón, **Crear cuenta de correo** (por ejemplo `info@tudominio.com`) y ponle una contraseña.
   Si ya lo tienes y no recuerdas la contraseña, pulsa los tres puntos → **Cambiar contraseña**.
3. Apunta en un papel la dirección y la contraseña: las escribes en el paso 6. **No las mandes por chat ni por WhatsApp.**

Datos del servidor (el asistente ya los pone solo): `smtp.hostinger.com`, puerto **465** (SSL).
Si en hPanel te sale otro servidor (algunos planes usan `smtp.titan.email`, puerto 465), escribe ese cuando lo pregunte.

## Paso 6 · Asistente de configuración (5 min)

Doble clic en `diagnostico.bat` → opción **6 (Configurar)**. Te irá preguntando:

| Pregunta | Qué pones |
|---|---|
| Ruta del archivo de clave | Arrastra el `.json` del paso 4 a la ventana y pulsa Enter |
| Tu nombre | Como quieras que salga en los informes |
| Tu email | Tu correo de Hostinger (`info@tudominio.com`): es el **remitente** de los informes |
| Email del mecánico para la app | El suyo si quieres que use la app (Usuario 2); si no, Intro. **No recibe informes** |
| Servidor y puerto | Pulsa Enter: ya viene `smtp.hostinger.com` y `465` |
| Contraseña | La del buzón del paso 5 (no se ve al escribir, es normal) |
| Tarifa €/h | Lo que cobra tu taller por hora (mínimo 75 en España, 120 en Alemania; por defecto 75) |

Al terminar verás una lista con `[ OK ]`. Lo que salga con `[ !! ]` lo explica abajo: son 1 o 2 clics en la
consola de Firebase. Después vuelve a ejecutar la opción 6.

**Resultado:** a ti y a tu mecánico os llega un email "Medikktion · tu acceso" con:
- el **código de la app** (una línea que empieza por `MDK1:`)
- vuestra **contraseña**

Comprueba todo con `diagnostico.bat` → opción **5 (Comprobar)**: todo en `[ OK ]`.

> **En la app no aparece ningún email ni nombre:** tu cuenta se llama **Usuario 1** y la del mecánico
> **Usuario 2** (las notas, fotos y reparaciones salen firmadas así). En el portátil y en los informes sale
> **Daniel**. Si ya habías hecho este paso antes de esta versión, vuelve a ejecutar la opción 6 una vez:
> pone esos nombres y publica las reglas nuevas (necesarias para el botón de precios).

## Paso 7 · Instalar la app en los móviles (5 min cada uno)

1. Descarga `Medikktion.apk`: en GitHub → pestaña **Actions** → la última ejecución con ✓ verde
   → abajo, en *Artifacts*, **Medikktion-android** (descarga un ZIP con el APK dentro).
   (O te lo paso yo directamente.)
2. Pásalo al móvil (WhatsApp a ti mismo, cable o Drive) y ábrelo.
   Android preguntará si permites instalar apps de esa fuente → **Permitir**.
3. Abre Medikktion → **pega el código** `MDK1:...` del email → *Activar*.
4. Entra con tu email y la contraseña del email.
5. Tu mecánico hace lo mismo en España con su email.

> Más adelante, si quieres, se sube a Google Play como "prueba interna" (solo vosotros dos). No es necesario.

## Paso 8 · Prueba de tiempo real Alemania ↔ España (2 min)

1. En el portátil: **Medikktion** → **PRUEBA** → Caterpillar 320 → **EMPEZAR LECTURA**.
2. En tu móvil y en el de tu mecánico aparece **CATERPILLAR 320 · en directo**, y los valores se mueven a la vez.
3. En la app → pestaña **Informe** → *Enviar informe*. En unos segundos llega el PDF.

**Si esto funciona, el sistema está montado.** Solo falta el lector.

## Paso 9 · El lector (cuando lo tengas)

1. Instala el driver/software que venga con el lector (solo el driver).
2. Abre **Medikktion**: en la pestaña **MÁQUINA**, el desplegable **Lector** debe mostrar el lector instalado.
3. Conecta el cable al conector de diagnóstico de la máquina (Deutsch 9 pines, suele estar en cabina),
   da el contacto (no hace falta arrancar), elige tipo de máquina y lugar, activa **Grabar todas las tramas**
   y pulsa **EMPEZAR LECTURA**. Arriba se encienden las luces **LECTOR** y **BUS CAN**.
4. Escribe los **km de desplazamiento** (solo ida) para que el presupuesto incluya el viaje, y si es una compra,
   el **precio que piden** en Datos de la placa: el informe calculará la oferta máxima.
5. Recomendado: abre **Datos de la placa** y apunta marca, modelo, nº de serie de la placa, año y las
   **horas que marca el cuadro**. No es obligatorio (la máquina suele identificarse sola), pero con ellos el
   programa comprueba además: que la centralita es de esa máquina, que el cuadro y la centralita dicen lo mismo
   y si las horas son normales para su edad.
6. Escribe el nombre del lector, el tipo de máquina y la ciudad. Los datos aparecen en los móviles.

Para coches y furgonetas: lector **ELM327** (USB o Bluetooth) → opción **2**.

### Lector WeAct USB2CANFD (o CANable) con enchufe de tornillos

No necesita driver: aparece solo en **Lector**, en el grupo **Lectores USB**, como "WeAct / CANable · COM3"
(el número puede cambiar).

**Montaje, una sola vez (por números, sin colores):**

| Tornillo del enchufe DB9 | Va a, en el WeAct |
|---|---|
| **7** | CAN-H |
| **2** | CAN-L |
| **3** | GND (masa) |
| todos los demás | **vacíos** (nunca el 9: es la batería) |

Antes de enchufar a una máquina, compruébalo con el medidor en modo pitido: punta en el pin 7 del DB9 y la otra
en CAN-H del WeAct, debe pitar; igual con 2 y 3. Si el WeAct tiene interruptor o puente de **120 Ω**, quitado.

**En la máquina:**

1. Portátil **sin cargador**, máquina parada, llave en ON.
2. Cable de la máquina (J1939 o CAT) al enchufe DB9 y al enchufe de diagnosis.
3. Elige el WeAct en **Lector** y pulsa **Probar conexión**. Escucha sin enviar nada y te dice:
   - ✔ Lector: Bien
   - ✔ Máquina: Bien, y a qué velocidad habla (250 o 500)
   - ✔ Centralitas: cuáles ha encontrado (Motor, Transmisión...)

   Si sale ✖, debajo pone qué revisar, por orden.
4. Pulsa **Empezar lectura**. **Solo escuchar** activado = no se envía ni una pregunta (para ir con
   máximo cuidado; se lee menos, porque horas, software y averías guardadas hay que pedirlas).

Si el WeAct no aparece, puede que tenga el firmware *candleLight*: hay que cargarle el firmware *slcan*
con el ST-Link. Te guío cuando lo tengas.

### Revisar una máquina para un cliente que la quiere comprar

El programa vigila las trampas típicas del vendedor y al final da un veredicto: **COMPRAR**, **NEGOCIAR** o **NO COMPRAR**, con los motivos.

Hazlo en este orden (la estación y la app te marcan por dónde vas):

1. **Conecta con la llave en contacto y el motor parado, antes de que nadie lo arranque.** Si al conectar el motor ya está caliente o en marcha, sale "OJO": alguien lo ha arrancado antes y en caliente se esconden humos, arranques malos y ruidos.
2. **Arranca tú** y mira el humo los primeros segundos.
3. **Revisión visual con la app** mientras se calienta.
4. **Ponla a trabajar de verdad** al menos 10 minutos, hasta que el motor pase de 75 °C. Si sale una avería que no estaba al conectar, queda apuntada: es de las que solo dan la cara trabajando.
5. **Guarda la lectura** con el motor caliente.

Qué más comprueba solo: si le han borrado las averías hace poco (no todas las centralitas lo guardan; si no, pone "SIN DATO"), averías borradas sin reparar, horas rebajadas, centralitas de otra máquina y software modificado. Escribe el nº de serie de la placa del bastidor para que lo compare con las centralitas.

### Visita a un cliente con varias máquinas

1. Escribe el **Cliente o visita** (por ejemplo "Planta de Juan") antes de leer la primera máquina. Déjalo
   escrito para las siguientes.
2. Lee cada máquina normalmente.
3. Al terminar, en el **Libro de lecturas**: elige la visita en "Elegir una visita…" (marca todas sus
   lecturas), escribe el email del cliente y pulsa **Enviar**. Le llega un **resumen de la planta** (las
   máquinas ordenadas de la más urgente a la mejor) y el informe de cada una.

También sirve para reenviar una sola lectura más tarde: márcala y **Enviar**.

---

### Grabar una máquina para analizarla después (pruebas reales)

En las primeras pruebas con máquinas reales, **graba siempre**:

- En el portátil: al elegir la opción 1, responde **s** a "¿Grabar todas las tramas?".
- O desde la app (tú o tu mecánico): pestaña **Centralitas** → interruptor **Grabar tramas CAN**.
  Arriba aparece **● REC** con el tamaño.

El archivo queda en `portatil\sesiones\grabaciones\` (formato BLF, 5–10 MB por hora).
Si algo no sale bien, mándame ese archivo: reproduzco la máquina tal cual y lo corrijo.
Para verla tú mismo otra vez: `diagnostico.bat` → opción **7 (Reproducir una grabación)**.
Las grabaciones se borran solas a los 90 días o si pasan de 2 GB.

### Prueba de bombas hidráulicas

Con una lectura en marcha, baje en la ventana del portátil hasta **Prueba de bombas**.

1. Escriba la **presión de alivio** y la de **pilotaje** del manual de esa máquina (si no, usa un valor
   orientativo y el informe lo dice).
2. Siga los 4 pasos en pantalla: reposo, alivio de la bomba 1, alivio de la bomba 2 y pilotaje. Cada paso
   dice qué mando accionar y cuánto tiempo.
3. En cada paso:
   - Si la máquina **envía las presiones por la centralita**, pulse **Capturar de la centralita**.
   - Si no, pinche el **manómetro de taller (0-600 bar)** en la toma de prueba de esa bomba y escriba lo que marca.
4. Al terminar sale el veredicto por bomba, el coste de reparación y todo va a la app y al PDF.

Mientras se hace la prueba con manómetro, el programa **graba el bus**. Al terminar compara lo que escribió
con lo que circulaba por el cable: si encuentra las presiones en algún mensaje de la centralita (error menor del 3 %),
guarda el perfil de esa máquina y **la próxima vez las muestra en vivo sin manómetro**.

Seguridad: zona despejada, implemento apoyado al pinchar el manómetro, aceite caliente (más de 45 °C) y
cada mando a tope solo 3-5 s.

### Si se corta internet durante una lectura

No pasa nada, sigue trabajando:

- El portátil **sigue leyendo y guardando** en su disco (carpeta `sesiones`). En pantalla verás
  `SIN CONEXIÓN … (guardando en el portátil)`.
- En los móviles, la máquina pasa a **SIN SEÑAL · hora del último dato**.
- Cuando vuelve la conexión, se sube todo solo, incluidas las mediciones de los últimos 15 minutos,
  y la app avisa con **Conexión recuperada**.
- Si pediste un informe sin conexión, se envía en cuanto vuelve.
- Si terminas la lectura sin conexión, la sesión queda pendiente y se sube sola la próxima vez que abras el
  programa (o a mano: `py -m medikktion subir-pendientes`).

### Espacio en el portátil

Cada lectura ocupa unos 150 KB (datos + PDF): 1.000 lecturas ≈ 150 MB. Aun así hay un límite automático:
al empezar cada lectura se borran del portátil las de **más de 365 días** o lo que pase de **1 GB**
(empezando por las más antiguas). Lo pendiente de subir no se borra nunca, y todo sigue en la app.
Se cambia en `config.json` (`retencion_dias`, `max_mb_local`).

### Si algo falla

| Síntoma | Qué hacer |
|---|---|
| "py no se reconoce" | Python no está instalado o no marcaste *Add to PATH* (paso 2) |
| `[FALLO] Correo` | Contraseña del buzón mal escrita, o el servidor no es el de tu plan (mira hPanel → Correos → *Configurar dispositivos*) |
| La app dice "código no válido" | Copia la línea `MDK1:` entera, sin espacios al principio |
| La app no muestra nada | Mira que el portátil diga "Firestore (los móviles lo ven ya)" al empezar |
| "La DLL no es de 64 bits" | Instala Python de 32 bits (paso 2) y vuelve a ejecutar `instalar_windows.bat` |
| 0 centralitas con la máquina | Contacto dado, cable bien encajado; prueba otra vez y mándame la pantalla |
