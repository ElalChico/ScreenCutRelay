# ScreenCutRelay

Sistema de transmision en vivo para partidas de ajedrez: captura el tablero desde un celular, recibe los tiempos del reloj desde otro celular, y superpone nombres + relojes en un overlay web con tablero virtual.

## Por que existe este proyecto

No tengo tableros electronicos. No tengo presupuesto para suscripciones de transmision. Pero si tengo un celular con camara, otro celular viejo, y una PC.

Este sistema nacio de la necesidad de **transmitir partidas de ajedrez sin depender de apps de pago, tableros electronicos ni plataformas cerradas**. Es una herramienta para quien quiera compartir ajedrez con el mundo sin que el dinero sea una barrera.

La cultura del ajedrez es de todos. Las partidas se juegan en tableros fisicos, con relojes de arena o digitales, en clubes, parques y casas. Esta herramienta existe para que esas partidas puedan llegar a cualquier pantalla, sin costo y sin burocracia.

Si te sirve, usalo. Si lo mejoras, compartilo. Eso es el ajedrez.

---

## Arquitectura del sistema

```
Movil 1 (idChess app) ──ADB WiFi──> PC (Python Flask) ──HTTP──> Navegador
     solo usa camara                  ScreenCutRelay             Overlay web

Movil 2 (chessclock APK) ──HTTP POST──> PC (Python Flask) ──HTTP──> Navegador
     envia tiempos cada 1 segundo       ScreenCutRelay             Overlay web
```

**3 dispositivos conectados por WiFi:**

- **Movil 1**: Ejecuta la app **idChess** (descargar de Google Play). Solo se usa su **camara** para escanear el tablero fisico. Todo el procesamiento (extraccion de movimientos, generacion de PGN, deteccion de estado) lo maneja nuestro codigo via ADB.
- **Movil 2** (opcional): Ejecuta nuestra **APK de reloj de ajedrez** (incluida en esta carpeta). Envia los tiempos a la PC via HTTP POST cada segundo, para que se reflejen en la pantalla junto con el tablero.
- **PC**: Ejecuta el servidor Python (Flask). Captura la pantalla del movil 1, extrae los movimientos, y transmite todo por web.

> **Nota sobre la APK del reloj:** La APK fue probada en un Samsung A022M (funciona correctamente) pero **no funciona en todos los dispositivos**. En un Moto G52 no se detecto la transmision de tiempos. Si tu dispositivo no es compatible, puedes usar el sistema sin reloj (solo tablero y nombres).

> **La APK del reloj** es un reloj de ajedrez independiente. Aunque fue creada para este sistema de transmision, podes usarla para cualquier partida. Envia los tiempos por HTTP, lo que la hace compatible con cualquier sistema que quiera recibir datos de reloj.

---

## Requisitos previos

1. **idChess** — Descargar la app [idChess](https://play.google.com/store/apps/details?id=com.idchess.idchess) en el Movil 1. Esta app escanea el tablero fisico con la camara y muestra los movimientos en pantalla. **No necesitas configurar nada en idChess**, nuestro sistema se encarga de todo via ADB.
2. **APK de reloj** (opcional) — Si quieres controlar el tiempo y que se refleje en la pantalla junto con el tablero, instala `chess reloj/apk-debug.apk` en el Movil 2.
3. **Python 3.8+** en la PC.
4. **Dos dispositivos Android** conectados por WiFi (o uno si no usas el reloj).

---

## Instalacion

### 1. Instalar dependencias Python

```bat
pip install -r requirements.txt
```

### 2. Configuracion

```bat
copy config.example.json config.json
```

Edita `config.json` con tus valores. Este archivo no se sube a GitHub.

### 3. Conexion ADB Wireless

**IMPORTANTE: Sigue estos pasos en orden.**

#### Paso 3.1: Conectar el movil por USB

Conecta tu movil a la PC con un cable USB. Activa "Depuracion USB" en las opciones de desarrollador del telefono.

#### Paso 3.2: Activar ADB TCP/IP

```bat
rem Cambia ADB a modo WiFi (puerto 5555)
.\adb.exe tcpip 5555
```

#### Paso 3.3: Obtener la IP del movil

En el telefono ve a **Ajustes > Acerca del telefono > Estado > Direccion IP** (o **Ajustes > WiFi > Red conectada > Direccion IP**).

```bat
rem Verificar que el movil aparece en la lista
.\adb.exe devices -l
```

#### Paso 3.4: Conectar por WiFi

```bat
rem Reemplaza 192.168.1.XX con la IP real de tu movil
.\adb.exe connect 192.168.1.XX:5555
```

Si todo esta correcto, veras: `connected to 192.168.1.XX:5555`

#### Paso 3.5: Desconectar el cable USB

Una vez conectado por WiFi, ya puedes desconectar el cable. El sistema funciona completamente inalambrico.

#### Paso 3.6: Desactivar ADB al terminar

**AL TERMINAR DE USAR EL SISTEMA**, es recomendable desactivar ADB para seguridad:

```bat
rem Detener el servidor ADB (cierra todas las conexiones)
.\adb.exe kill-server

rem O desconectar solo un dispositivo especifico
.\adb.exe disconnect 192.168.1.XX:5555
```

Esto cierra los puertos TCP 5555 en el movil. Si no lo haces, el puerto seguira abierto hasta que reinicies el telefono.

### 4. Instalar la APK del reloj (opcional)

```bat
rem Instalar en el Movil 2
.\adb.exe install -r "chess reloj\apk-debug.apk"
```

### 5. Iniciar

```bat
transmitir_web.bat
```

1. Elegir "Telefono Movil" en el dialogo
2. Ingresar nombres y recortar el tablero
3. Abrir `http://127.0.0.1:5000/control` en el navegador

---

## Como funciona

### Captura de pantalla del tablero

Cada ~0.5 segundos, el sistema captura la pantalla del Movil 1:

```bash
adb -s SERIAL exec-out screencap -p
```

Esta imagen PNG se recorta para aislar solo la region del tablero de ajedrez y se transmite como stream MJPEG al navegador.

### Extraccion de movimientos (PGN)

El sistema **no accede a los datos internos de idChess**. En su lugar, **lee el texto visible en la pantalla** usando la herramienta oficial de Android `uiautomator`:

```bash
adb -s SERIAL shell uiautomator dump /sdcard/pgn_dump.xml
adb -s SERIAL pull /sdcard/pgn_dump.xml pgn_dump.xml
```

El parser extrae los textos del XML y usa expresiones regulares para identificar jugadas en notacion algebraica estandar (SAN):

| Tipo | Ejemplo |
|------|---------|
| Jugada basica | `e4`, `d5`, `e5` |
| Pieza + destino | `Nf3`, `Bb5`, `Qd1` |
| Captura | `exd5`, `Bxe7`, `Qxd7+` |
| Promocion | `e8=Q`, `a1=N` |
| Enroque | `O-O`, `O-O-O` |
| Con anotacion | `e4!`, `Nf3?`, `Bb5+` |

### Deteccion de estado del juego

El parser detecta automaticamente:
- **Juego activo**: busca texto "Reconocimiento" / "en curso" en la UI
- **Resultado**: busca `1-0`, `0-1`, `1/2-1/2`, `*`
- **Nueva partida**: cuando aparece "Reconocimiento" despues de estar inactivo
- **Fin de partida**: cuando "Reconocimiento" desaparece

### Tablero virtual

El PGN extraido se convierte en un tablero virtual en tiempo real:
- JavaScript parsea los tokens PGN
- **chess.js** ejecuta los movimientos y genera el FEN
- **Canvas HTML5** renderiza el tablero con piezas
- Soporta 8 temas de colores, orientacion, redimensionamiento

---

## Modos de visualizacion

| Modo | Descripcion |
|------|-------------|
| **Video** | Transmision del celular con nombres y relojes superpuestos |
| **Tablero** | Tablero virtual con nombres y relojes a la derecha |
| **Ambos** | Video + tablero superpuesto |

---

## Panel de control

Acceder a `http://127.0.0.1:5000/control`:

- **Gear button**: Abrir/cerrar panel de configuracion
- **Tamano (-/+)**: Selecciona un elemento y cambia su tamano
- **Grid**: Muestra rejilla de alineacion
- **Editar**: Cambia los nombres de los jugadores
- **Swap**: Intercambia arriba/abajo
- **Estilo nombre**: 4 presets (gris, marron, negro, normal)
- **Tiempo partida**: Seleccion automatica desde la APK
- **Ocultar relojes**: Muestra solo los nombres
- **Alertas Tablero**: Jaque mate (modal) y jaque (resaltar rey)
- **Sonido**: Notificacion de jaque mate
- **Modo captura**: Seleccionar entre `uiautomator` (mas preciso) o `screencap+OCR` (mas rapido)
- **Modo visualizacion**: Video / Tablero / Ambos
- **Fondo del tablero**: Imagen personalizada via selector de archivos
- **Firebase**: Activar/desactivar transmision a Firebase Realtime Database
- **Transmitir a B-Chess**: Iniciar/detener la transmision B3 (protocolo B3) hacia el APK, el escritorio o el visor web de B-Chess
- **Config Avanzada**: URL de Firebase, Game ID
- **Abrir carpeta**: Abre la carpeta de historial PGN
- **Ventana Espectador**: Abre la vista de espectador en nueva pestana
- **Terminar partida**: Guarda el PGN y permite reiniciar

---

## Ver la partida en B-Chess (protocolo B3)

> ScreenCutRelay es un **emisor**: la app de B-Chess (APK, Windows o visor web)
> puede ver la partida que ScreenCutRelay esta emitiendo. El canal es
> **independiente** de la partida en curso: si el relay B3 no esta disponible,
> la captura por OCR sigue funcionando igual.

### 1. Configuracion

En `config.json` (o desde el boton **"Transmitir a B-Chess"** del panel):

```json
{
  "b3": {
    "relayUrl": "ws://192.168.1.50:5892",
    "streamId": "SCREENCUT",
    "password": ""
  }
}
```

| Campo | Descripcion |
|-------|-------------|
| `relayUrl` | URL del relay B3. En LAN, la IP de la PC que ejecuta el relay (por defecto `ws://127.0.0.1:5892`). |
| `streamId` | Codigo de transmision (se pone en mayusculas). Es el codigo que luego escribe el espectador en B-Chess. |
| `password` | Contrasena opcional del stream (si el emisor la exige). |

### 2. Emitir

Panel de control -> **"Transmitir a B-Chess"** -> **Iniciar**. La API tambien
permite controlarlo por HTTP:

| Endpoint | Metodo | Descripcion |
|----------|--------|-------------|
| `/api/b3/start` | POST | Inicia la transmision B3 (`relayUrl`, `streamId`, `password`) |
| `/api/b3/stop` | POST | Detiene la transmision B3 |
| `/api/b3/status` | GET | Estado de la transmision B3 |
| `/clock_update` | POST | Ademas, cada actualizacion de reloj se reenvia al canal B3 |

### 3. Ver desde B-Chess

- **APK**: Partida -> *Transmitir partida* -> pestana **Espectador** -> URL del relay
  y codigo -> *Unirse*.
- **Windows**: panel 📡 -> *Tablero ScreenCutRelay* (usa el visor web de B-Chess).
- **Navegador**: `http://<IP-del-relay>:5892/spectator?stream=<CODIGO>`.

> ℹ️ ScreenCutRelay reconoce el PGN por OCR, asi que transmite las jugadas en
> **SAN** (notacion algebraica) y sin FEN. B-Chess reconstruye el tablero
> reproduciendo esa lista de jugadas sobre la posicion inicial.

> 🔎 El relay B3 se puede arrancar aparte con `node relay-server.js --port 5892`
> (vive en el repositorio de B-Chess Desktop).

---

## Tablero virtual

### Caracteristicas

- **Movimiento en tiempo real**: Las piezas se actualizan con los movimientos capturados
- **Enroque detectado**: O-O y O-O-O (corto/largo)
- **Navegacion por jugadas**: Clic en cualquier jugada del historial para saltar a esa posicion
- **Reproduccion**: Boton "Reproducir" para ver el historial jugada por jugada
- **Orientacion**: Cambiar entre blancas/negras abajo
- **Tamano**: Botones +/- para redimensionar, o arrastrar las esquinas
- **Arrastrable**: El tablero se puede mover con el mouse

### Temas de tablero

| Tema | Colores claros | Colores oscuros |
|------|---------------|-----------------|
| Clasico (Madera) | #F0D9B5 | #B58863 |
| Grises | #d1d5db | #4b5563 |
| Verde | #4a7a3c | #2d5a27 |
| Azul | #3b82f6 | #1e3a8a |
| Purpura | #7c3aed | #4c1d95 |
| Gotico | #2d2d2d | #1a1a1a |
| Gris Oscuro | #1f2937 | #111827 |
| Neural (Cyber) | #0d2d2d | #06161a |

---

## APK del reloj (Movil 2 — opcional)

La APK "chess reloj" (paquete: `com.chessclock`) es un reloj de ajedrez para Android. Fue creada para este sistema de transmision, pero es un reloj independiente que podes usar para cualquier partida.

### Instalar

```bat
.\adb.exe install -r "chess reloj\apk-debug.apk"
```

### Caracteristicas

- Temas de color: verde, azul, rojo, morado, naranja
- Seleccion de lado del jugador (izquierda/derecha)
- IP de PC guardada y auto-cargada
- Boton de configuracion visible durante el juego
- Incremento de tiempo configurable
- Envio de tiempos por HTTP (compatible con cualquier sistema)

### Compilar desde codigo fuente (opcional)

Si quieres compilar tu propia APK desde el codigo fuente:

```bat
cd "chess reloj\apk"
.\gradlew.bat clean assembleDebug
```

El APK queda en: `app\build\outputs\apk\debug\app-debug.apk`

### Compatibilidad

| Dispositivo | Funciona |
|-------------|----------|
| Samsung A022M | Si |
| Moto G52 | No |

La APK puede no funcionar en todos los dispositivos. Si no detecta el reloj, usa el sistema sin ella (solo tablero y nombres).

---

## API REST

| Endpoint | Metodo | Descripcion |
|----------|--------|-------------|
| `/api/config` | GET | Obtiene toda la configuracion actual |
| `/api/config` | POST | Actualiza campos especificos |
| `/api/config/reset` | POST | Restaura valores por defecto |
| `/pgn_data` | GET | Devuelve el PGN actual |
| `/pgn_buffer` | GET | Devuelve movimientos recientes con timestamps |
| `/clock_update` | POST | Recibe datos del reloj desde la APK |
| `/video_feed` | GET | Stream MJPEG de video |
| `/api/b3/start` | POST | Inicia la transmision B3 hacia B-Chess |
| `/api/b3/stop` | POST | Detiene la transmision B3 |
| `/api/b3/status` | GET | Estado de la transmision B3 |

---

## Estados del reloj

| Estado | Color | Significado |
|--------|-------|-------------|
| Activo | Verde gradiente (#00C853) | Turno de este jugador |
| Inactivo | Gris oscuro (#1F1F1F) | Esperando turno |
| Tiempo bajo | Rojo parpadeante | <= 60s (partidas >=10min) o <= 10s (blitz) |

---

## Estilos de nombre

| Preset | Fondo | Texto |
|--------|-------|-------|
| Gr (Gris) | #808080 | Blanco |
| Mr (Marron) | #c4a378 | Blanco |
| N (Negro) | #000000 | Amarillo |
| Nm (Normal) | Transparente | Blanco con sombra |

---

## Historial PGN

Los archivos PGN se guardan automaticamente en:
`HISTORIAL PGN ORDENADO POR NUMERO FECHA HORA/`

Formato: `NNN_fecha_hora Blancas_vs_Negras.pgn`

Ejemplo: `001_2025-01-15_14-30-22_Magnus_vs_Carlsen.pgn`

---

## Compatibilidad con otras apps

El sistema esta disenado para funcionar con **cualquier app de Android que muestre movimientos de ajedrez en notacion algebraica (SAN) en pantalla**. El mecanismo de captura lee el texto visible de la interfaz.

### Apps compatibles (teoricamente)

| App | Paquete | Descripcion |
|-----|---------|-------------|
| **idChess** | `com.idchess.idchess` | App de reconocimiento por camara (probada y recomendada) |
| **Chess.com app** | `com.chess` | Si muestra movimientos en SAN en la UI |
| **Lichess app** | `org.lichess.mobileapp` | Si muestra movimientos en SAN en la UI |

### Limitacion importante

La captura depende de que los movimientos sean **visibles en la pantalla**. Si la app solo muestra las ultimas N jugadas, las anteriores pueden no capturarse.

---

## Dependencias

Ver `requirements.txt`:

- flask >= 2.3
- opencv-python >= 4.8
- Pillow >= 10
- requests >= 2.31
- pywin32 >= 306

Requisitos externos (incluidos en la carpeta):
- scrcpy.exe + adb.exe

---

## Archivos

### ScreenCutRelay/

| Archivo | Descripcion |
|---------|-------------|
| `transmitir_web.py` | Script principal (Flask server + overlay + tablero virtual + captura PGN) |
| `b3_publisher.py` | Emisor B3: publica la partida en el relay para que la vea B-Chess (solo stdlib) |
| `config.py` | Modulo de configuracion (lectura/escritura/merge) |
| `config.example.json` | Plantilla de configuracion |
| `transmitir_web.bat` | Launcher (mata procesos viejos, detecta Python) |
| `transmitir_zona.py` | Selector de zona de pantalla + scrcpy |
| `transmitir_zona.bat` | Launcher del selector de zona |
| `abrir_puerto_firewall.bat` | Abre puerto 5000 en el firewall de Windows |
| `firebase_rules.json` | Reglas de Firebase Realtime Database (opcional) |
| `requirements.txt` | Dependencias Python |

### chess reloj/

| Archivo | Descripcion |
|---------|-------------|
| `apk-debug.apk` | APK pre-compilada lista para instalar |
| `index.html` | Reloj de ajedrez PWA (HTML/CSS/JS) |
| `sw.js` | Service Worker para soporte offline |
| `manifest.json` | Manifest PWA (orientacion landscape) |
| `ico.png` | Icono de la app |
| `apk/` | Codigo fuente Android Studio (Gradle) |

---

## Solucion de problemas

- **Pantalla negra**: Verificar que scrcpy este visible y enfocado.
- **No carga en otro dispositivo**: Abrir firewall del puerto 5000 (`abrir_puerto_firewall.bat`).
- **Reloj no aparece**: Verificar que la APK este corriendo y enviando datos. La APK no funciona en todos los dispositivos.
- **Tablero no aparece**: Verificar que el modo de visualizacion no sea "Video" unicamente.
- **PGN no captura**: Verificar que ADB este conectado al movil 1 y que idChess este mostrando el historial de movimientos.
- **Piezas no se mueven**: Reiniciar el servidor para aplicar cambios recientes.
- **ADB wireless no conecta**: Verificar que el movil y la PC esten en la misma red WiFi y la IP sea correcta.
- **ADB no conecta despues de reiniciar PC**: Es posible que necesites reconectar por USB y repetir el paso 3.2-3.4.

---

## Licencia

Scripts bajo licencia MIT. scrcpy bajo licencia Apache 2.0.
