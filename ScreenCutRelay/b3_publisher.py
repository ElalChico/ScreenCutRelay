"""
ScreenCutRelay -> B-Chess (protocolo B3).

Permite que ScreenCutRelay publique la partida que reconoce por OCR en un
relay B3 (el mismo que usan el APK y el escritorio de B-Chess). A partir de
ahi, cualquier app compatible puede ver la transmision como ESPECTADOR.

No anade dependencias: el cliente WebSocket (RFC 6455) esta implementado con
la biblioteca estandar de Python.

Protocolo B3 (una linea JSON por mensaje, discriminador "type"):
    start, move, clock, snapshot, end, join, joinAck, leave, status,
    ping, pong, error
"""

import base64
import json
import os
import socket
import struct
import threading
import time
from urllib.parse import urlparse

INITIAL_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class WebSocketError(Exception):
    """Error de conexion o de protocolo WebSocket."""


class SimpleWebSocket:
    """
    Cliente WebSocket de solo texto (RFC 6455) con la biblioteca estandar.

    Solo lo necesario para el canal B3: handshake, envio de tramas de texto
    enmascaradas, recepcion de tramas de texto/ping/close y cierre limpio.
    """

    def __init__(self, url, timeout=10.0, read_timeout=1.0, logger=None):
        self.url = url
        self.timeout = timeout
        self.read_timeout = read_timeout
        self.logger = logger or (lambda msg: None)
        self.sock = None
        self._buffer = b""
        self._closed = False

    # ------------------------------------------------------------------
    # Conexion
    # ------------------------------------------------------------------

    def connect(self):
        parsed = urlparse(self.url)
        if parsed.scheme not in ("ws", "http"):
            raise WebSocketError("Solo se admite ws:// (sin soporte TLS): %s" % self.url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query

        try:
            self.sock = socket.create_connection((host, port), timeout=self.timeout)
        except OSError as exc:
            raise WebSocketError("No se pudo conectar a %s:%s (%s)" % (host, port, exc))

        self.sock.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            "GET %s HTTP/1.1\r\n"
            "Host: %s:%s\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n" % (path, host, port, key)
        )
        self.sock.sendall(request.encode("ascii"))

        header = b""
        while b"\r\n\r\n" not in header:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WebSocketError("El relay cerro la conexion durante el handshake")
            header += chunk
            if len(header) > 65536:
                raise WebSocketError("Cabeceras de handshake demasiado grandes")
        head = header.split(b"\r\n\r\n", 1)[0].decode("latin-1", "replace")
        if "101" not in head.split("\r\n")[0]:
            raise WebSocketError("El relay no acepto el WebSocket: %s" % head.split("\r\n")[0])
        self._buffer = header.split(b"\r\n\r\n", 1)[1]
        # Tras el handshake se lee con timeout corto para poder mantener vivo
        # el canal y reaccionar a una parada del usuario.
        self.sock.settimeout(self.read_timeout)

    # ------------------------------------------------------------------
    # Envio
    # ------------------------------------------------------------------

    def _send_frame(self, opcode, payload):
        if self.sock is None or self._closed:
            raise WebSocketError("Socket cerrado")
        header = bytearray()
        header.append(0x80 | opcode)
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < (1 << 16):
            header.append(0x80 | 126)
            header += struct.pack("!H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", length)
        mask = os.urandom(4)
        header += mask
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def send_text(self, text):
        self._send_frame(0x1, text.encode("utf-8"))

    def send_pong(self, payload=b""):
        self._send_frame(0xA, payload)

    # ------------------------------------------------------------------
    # Recepcion
    # ------------------------------------------------------------------

    def _read_exact(self, count):
        while len(self._buffer) < count:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                raise
            if not chunk:
                raise WebSocketError("Conexion cerrada por el relay")
            self._buffer += chunk
        data = self._buffer[:count]
        self._buffer = self._buffer[count:]
        return data

    def recv_text(self):
        """Devuelve el siguiente mensaje de texto (o None si se cerro)."""
        fragments = []
        while True:
            first, second = self._read_exact(2)
            fin = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            payload = self._read_exact(length) if length else b""
            if mask:
                payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))

            if opcode == 0x8:  # close
                self.close()
                return None
            if opcode == 0x9:  # ping
                try:
                    self.send_pong(payload)
                except WebSocketError:
                    pass
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode in (0x0, 0x1):
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", "replace")

    # ------------------------------------------------------------------
    # Cierre
    # ------------------------------------------------------------------

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if self.sock is not None:
                self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            if self.sock is not None:
                self.sock.close()
        except Exception:
            pass
        self.sock = None


class B3Publisher:
    """
    Emisor B3 de ScreenCutRelay.

    Publica la partida reconocida por OCR (SAN) y los relojes para que el APK,
    el escritorio o la web de B-Chess la vean en modo espectador.
    """

    def __init__(self, relay_url, stream_id, password=None, white_name="Blancas",
                 black_name="Negras", game_mode="screencut", initial_fen=INITIAL_FEN,
                 time_ms=0, increment_ms=0, logger=None):
        self.relay_url = (relay_url or "").strip()
        self.stream_id = (stream_id or "SCREENCUT").strip().upper()
        self.password = password or None
        self.white_name = white_name or "Blancas"
        self.black_name = black_name or "Negras"
        self.game_mode = game_mode or "screencut"
        self.initial_fen = initial_fen or INITIAL_FEN
        self.time_ms = int(time_ms or 0)
        self.increment_ms = int(increment_ms or 0)
        self.logger = logger or (lambda msg: print("[B3] %s" % msg))

        self.ws = None
        self.running = False
        self._lock = threading.Lock()
        self._thread = None
        self._keepalive = None
        self._moves = []
        self._spectators = 0
        self._connected = False

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------

    def _now_ms(self):
        return int(time.time() * 1000)

    def _endpoint(self):
        base = self.relay_url
        if base.startswith("http://"):
            base = "ws://" + base[len("http://"):]
        elif base.startswith("https://"):
            base = "wss://" + base[len("https://"):]
        elif not base.startswith("ws://"):
            base = "ws://" + base
        base = base.rstrip("/")
        url = "%s/broadcast/%s?role=broadcaster" % (base, self.stream_id)
        return url

    def _send(self, message):
        with self._lock:
            if self.ws is None or not self.running:
                return False
            try:
                self.ws.send_text(json.dumps(message, ensure_ascii=False))
                return True
            except Exception as exc:
                self.logger("error al enviar: %s" % exc)
                self.running = False
                return False

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def start(self):
        if self.running:
            return True
        if not self.relay_url:
            self.logger("falta la URL del relay")
            return False
        self.running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return True

    def _run(self):
        while self.running:
            try:
                self.ws = SimpleWebSocket(self._endpoint(), logger=self.logger)
                self.ws.connect()
                self._connected = True
                self.logger("conectado al relay %s" % self.relay_url)
                self.publish_start()
                self.publish_snapshot()
                last_ping = time.time()
                while self.running:
                    raw = None
                    closed = False
                    try:
                        raw = self.ws.recv_text()
                        closed = raw is None
                    except socket.timeout:
                        raw = None
                    except WebSocketError:
                        closed = True
                    if closed:
                        break
                    if raw is not None:
                        self.handle_incoming(raw)
                    if time.time() - last_ping >= 15:
                        last_ping = time.time()
                        self._send({"type": "ping", "streamId": self.stream_id, "ts": self._now_ms()})
            except Exception as exc:
                if not self.running:
                    break
                self.logger("conexion fallida: %s" % exc)
                self._connected = False
                time.sleep(3)
            finally:
                try:
                    if self.ws is not None:
                        self.ws.close()
                except Exception:
                    pass
                self.ws = None
                self._connected = False
        self.logger("transmision B3 detenida")

    def stop(self):
        self.running = False
        with self._lock:
            if self.ws is not None:
                try:
                    self.ws.send_text(json.dumps({
                        "type": "end", "streamId": self.stream_id,
                        "result": "draw", "reason": "Transmision detenida",
                        "finalFen": self.initial_fen, "pgn": "", "ts": self._now_ms(),
                    }, ensure_ascii=False))
                except Exception:
                    pass
                try:
                    self.ws.close()
                except Exception:
                    pass
                self.ws = None
        self._connected = False

    def is_connected(self):
        return self._connected

    def status(self):
        return {
            "running": self.running,
            "connected": self._connected,
            "relayUrl": self.relay_url,
            "streamId": self.stream_id,
            "moves": len(self._moves),
            "spectators": self._spectators,
        }

    # ------------------------------------------------------------------
    # Publicacion
    # ------------------------------------------------------------------

    def publish_start(self):
        return self._send({
            "type": "start",
            "streamId": self.stream_id,
            "broadcasterName": "ScreenCutRelay",
            "whiteName": self.white_name,
            "blackName": self.black_name,
            "gameMode": self.game_mode,
            "initialFen": self.initial_fen,
            "timeMs": self.time_ms,
            "incrementMs": self.increment_ms,
            "startedAt": self._now_ms(),
        })

    def publish_move(self, ply, san, fen=""):
        if not san:
            return False
        self._moves = self._moves[:ply]
        self._moves.append(san)
        return self._send({
            "type": "move",
            "streamId": self.stream_id,
            "ply": int(ply),
            "from": -1,
            "to": -1,
            "promotion": "",
            "san": san,
            "uci": "",
            "fen": fen or "",
            "ts": self._now_ms(),
        })

    def publish_clock(self, white_ms, black_ms, side_to_move, paused=False):
        return self._send({
            "type": "clock",
            "streamId": self.stream_id,
            "whiteMs": int(white_ms),
            "blackMs": int(black_ms),
            "sideToMove": side_to_move,
            "paused": bool(paused),
            "ts": self._now_ms(),
        })

    def publish_snapshot(self, fen=""):
        return self._send({
            "type": "snapshot",
            "streamId": self.stream_id,
            "fen": fen or self.initial_fen,
            "moves": list(self._moves),
            "whiteName": self.white_name,
            "blackName": self.black_name,
            "whiteMs": self.time_ms,
            "blackMs": self.time_ms,
            "sideToMove": "white" if len(self._moves) % 2 == 0 else "black",
            "paused": False,
            "ply": len(self._moves),
            "gameMode": self.game_mode,
            "ts": self._now_ms(),
        })

    def publish_end(self, result="draw", reason="", final_fen="", pgn=""):
        return self._send({
            "type": "end",
            "streamId": self.stream_id,
            "result": result,
            "reason": reason,
            "finalFen": final_fen or self.initial_fen,
            "pgn": pgn,
            "ts": self._now_ms(),
        })

    # ------------------------------------------------------------------
    # Recepcion (respuestas a los espectadores)
    # ------------------------------------------------------------------

    def handle_incoming(self, raw):
        """Procesa un mensaje recibido del relay (join de espectadores, etc.)."""
        try:
            message = json.loads(raw)
        except Exception:
            return
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "join":
            self._spectators += 1
            self.logger("espectador conectado: %s" % message.get("spectatorName", "?"))
            self._send({
                "type": "joinAck",
                "streamId": self.stream_id,
                "accepted": True,
                "reason": "",
                "snapshot": {
                    "streamId": self.stream_id,
                    "fen": self.initial_fen,
                    "moves": list(self._moves),
                    "whiteName": self.white_name,
                    "blackName": self.black_name,
                    "whiteMs": self.time_ms,
                    "blackMs": self.time_ms,
                    "sideToMove": "white" if len(self._moves) % 2 == 0 else "black",
                    "paused": False,
                    "ply": len(self._moves),
                    "gameMode": self.game_mode,
                    "ts": self._now_ms(),
                },
                "ts": self._now_ms(),
            })
        elif kind == "leave":
            self._spectators = max(0, self._spectators - 1)
            self.logger("espectador salio")
        elif kind == "status":
            self._spectators = int(message.get("spectatorCount", self._spectators) or 0)
        elif kind == "error":
            self.logger("error del relay: %s" % (message.get("text") or message.get("code") or "?"))
