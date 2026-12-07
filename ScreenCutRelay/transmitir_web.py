# transmitir_web.py - Reconstructed from bytecode + enhancements
import io
import json
import os
import re
import subprocess
import sys
import queue
import threading
# Thread-safe buffer para movimientos PGN
pgn_move_buffer = queue.Queue(maxsize=200)
import time
import tkinter as tk
import xml.etree.ElementTree as ET
from datetime import datetime
from tkinter import messagebox
import requests
import win32gui
import ctypes
from PIL import Image, ImageTk

# Config system
from config import get, get_all, set_config, save_user_config

# Emisor B3: permite que el APK y el escritorio de B-Chess vean esta
# transmision como espectadores (protocolo B3 compartido).
try:
    from b3_publisher import B3Publisher
except ImportError:
    B3Publisher = None

try:
    from flask import Flask, Response, render_template_string, request, jsonify
except ImportError:
    subprocess.run([sys.executable, '-m', 'pip', 'install', 'flask'], check=True)
    from flask import Flask, Response, render_template_string, request, jsonify

try:
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
    TESSERACT_OK = True
except Exception:
    TESSERACT_OK = False
    pytesseract = None

try:
    import cv2
except ImportError:
    subprocess.run([sys.executable, '-m', 'pip', 'install', 'opencv-python'], check=True)
    import cv2

import logging
import socket
import webbrowser

# ============================================================
# GLOBAL STATE (loaded from config)
# ============================================================
player_top_name = 'Jugador 1'
player_bottom_name = 'Jugador 2'

pos_top = {'top': '5%', 'left': '5%'}
pos_bottom = {'top': '85%', 'left': '70%'}
pos_clock_top = {'top': '15%', 'left': '5%'}
pos_clock_bottom = {'top': '75%', 'left': '70%'}
pos_pgn = {'top': '10%', 'left': '70%'}
# Width/height of PGN overlay (stored as CSS pixel values)
# Default matches the CSS rule width:260px; max-height:180px
pgn_width = '260px'
pgn_height = '180px'
pos_board = {'top': '50%', 'left': '50%'}
# Position, width and height for video element (used when mode is "video")
pos_video = {'top': '50%', 'left': '50%'}
video_width = 'min(85vmin,720px)'
video_height = 'auto'

clock_top_time = '10:00'
clock_bottom_time = '10:00'
clock_active = 'idle'

ADB_SERIAL_MOVIL1 = None
ADB_SERIAL_MOVIL2 = None
VIDEO_MODE = get('video.mode', 'mobile')
CROP_COORDS = None

clock_lock = threading.Lock()
clock_running = False

clock_lock = threading.Lock()
clock_running = False

# Load config values
font_size = get('display.fontSize', 32)
clock_font_size = get('display.clockFontSize', 32)
pgn_font_size = get('display.pgnFontSize', 12)
pgn_hist_font_size = get('display.pgnHistFontSize', 10)

clock_top_time = '10:00'
clock_bottom_time = '10:00'
clock_active = 'idle'
clocks_visible = get('game.clocksVisible', True)

ADB_SERIAL_MOVIL1 = None
ADB_SERIAL_MOVIL2 = None
VIDEO_MODE = get('video.mode', 'mobile')
CROP_COORDS = None

clock_lock = threading.Lock()
clock_running = False

# Game counter for Firebase to ensure unique keys
firebase_game_counter = 0

# Alert settings (synced between admin and spectator)
alert_settings = {
    "mate": True,
    "check": True,
    "illegal": True,
    "soundTarget": "none"
}

# Capture speed: 'uiautomator' (default) or 'screencap' (OCR based)
pgn_adb_speed = get('pgn.adbSpeed', 'uiautomator')

HISTORIAL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "HISTORIAL PGN ORDENADO POR NUMERO FECHA HORA")
os.makedirs(HISTORIAL_DIR, exist_ok=True)
# Carpeta temporal para guardar PGN mientras la partida está en curso
TEMP_PGN_DIR = os.path.join(HISTORIAL_DIR, "temp")
os.makedirs(TEMP_PGN_DIR, exist_ok=True)

ADB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), get('video.adbPath', 'adb.exe'))
SCRCPY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), get('video.scrcpyPath', 'scrcpy.exe'))

pgn_lock = threading.Lock()
pgn_moves_adb = []
pgn_moves_firebase = []
pgn_game_index = 0
pgn_game_active_adb = False
pgn_game_active_firebase = False
pgn_last_save_adb = ""
pgn_last_save_firebase = ""
pgn_adb_last_moves_str = ""
pgn_adb_last_result = ""
auto_delete_days = get('game.autoDeleteDays', 0)
display_mode = get('display.mode', 'video')
board_theme = get('display.boardTheme', 'classic')
name_preset_idx = get('names.presetIndex', 3)
game_time_minutes = get('game.timeMinutes', 10)

firebase_game_data = {}
firebase_poll_thread_running = False

# Firebase toggle
transmitir_firebase = False  # Desactivado por defecto, se activa manualmente con el botón
current_game_id = get('firebase.gameId', 'partida_principal')

# ============================================================
# TRANSMISION B3 HACIA B-CHESS (APK / escritorio / web)
# ============================================================
# ScreenCutRelay actua como EMISOR: el APK y el EXE de B-Chess se conectan
# como ESPECTADORES a este mismo canal. Es independiente del juego: si el
# relay B3 no esta disponible, la captura por OCR sigue funcionando igual.
b3_publisher = None
b3_relay_url = get('b3.relayUrl', 'ws://127.0.0.1:5892')
b3_stream_id = get('b3.streamId', 'SCREENCUT')
b3_password = get('b3.password', '')
b3_enabled = False


def b3_clock_to_ms(value):
    """Convierte "MM:SS" (o un numero de segundos) a milisegundos."""
    try:
        text = str(value).strip()
        if ':' in text:
            minutes, _, seconds = text.partition(':')
            return max(0, int(float(minutes or 0)) * 60000 + int(float(seconds or 0)) * 1000)
        return max(0, int(float(text)) * 1000)
    except Exception:
        return 0


def b3_side_to_move():
    """Devuelve "white"/"black" segun el reloj activo de ScreenCutRelay."""
    active = str(clock_active or '').lower()
    if active in ('top', 'white', 'white_top', 'w'):
        return 'white'
    if active in ('bottom', 'black', 'black_bottom', 'b'):
        return 'black'
    # Sin reloj activo se deduce por el numero de jugadas (blanco empieza).
    with pgn_lock:
        total = 0
        for pair in pgn_moves_adb:
            if pair[1]:
                total += 1
            if pair[2]:
                total += 1
    return 'white' if total % 2 == 0 else 'black'


def b3_publish_clock():
    if not b3_publisher:
        return
    with clock_lock:
        white_ms = b3_clock_to_ms(clock_top_time)
        black_ms = b3_clock_to_ms(clock_bottom_time)
    b3_publisher.publish_clock(white_ms, black_ms, b3_side_to_move(),
                               str(clock_active or '').lower() == 'idle')


def b3_publish_move(ply, san):
    if not b3_publisher or not san:
        return
    b3_publisher.publish_move(ply, san)


def b3_publish_end(result='draw', reason='', pgn=''):
    if not b3_publisher:
        return
    b3_publisher.publish_end(result, reason, '', pgn)


def b3_start():
    """Arranca la transmision B3 con la configuracion guardada."""
    global b3_publisher, b3_enabled
    if B3Publisher is None:
        return False, 'El modulo b3_publisher.py no esta disponible'
    if b3_publisher and b3_publisher.running:
        return True, 'Ya estaba transmitiendo'
    relay = (get('b3.relayUrl', 'ws://127.0.0.1:5892') or '').strip()
    stream = (get('b3.streamId', 'SCREENCUT') or 'SCREENCUT').strip().upper()
    password = get('b3.password', '') or None
    if not relay:
        return False, 'Falta la URL del relay B3'
    try:
        publisher = B3Publisher(
            relay_url=relay,
            stream_id=stream,
            password=password,
            white_name=player_top_name,
            black_name=player_bottom_name,
            game_mode='screencut',
            time_ms=b3_clock_to_ms(clock_top_time),
            increment_ms=0,
            logger=lambda msg: print('[B3] %s' % msg),
        )
    except Exception as exc:
        return False, 'No se pudo crear el emisor: %s' % exc
    b3_publisher = publisher
    b3_enabled = True
    publisher.start()
    return True, 'Transmitiendo a %s (codigo %s)' % (relay, stream)


def b3_stop():
    global b3_publisher, b3_enabled
    if b3_publisher:
        try:
            b3_publisher.stop()
        except Exception:
            pass
    b3_publisher = None
    b3_enabled = False
    return True, 'Transmision B3 detenida'

# Replay state (shared between control and spectator)
replay_mode = False
replay_move_index = 0

app = Flask(__name__)


# ============================================================
# SCREENSHOT FUNCTIONS
# ============================================================
def get_screenshot_adb(serial=None):
    """Capture screenshot via ADB exec-out screencap -p with retry"""
    cmd = [ADB_PATH]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(["exec-out", "screencap", "-p"])

    for attempt in range(3):
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=15)
            if result.returncode != 0:
                print(f"[ADB] Error capturando pantalla (codigo {result.returncode}, intento {attempt+1})")
                time.sleep(1)
                continue
            if not result.stdout or len(result.stdout) < 100:
                print(f"[ADB] Captura vacia o muy pequena ({len(result.stdout)} bytes, intento {attempt+1})")
                time.sleep(1)
                continue
            return Image.open(io.BytesIO(result.stdout)).convert("RGB")
        except subprocess.TimeoutExpired:
            print(f"[ADB] Timeout capturando pantalla (intento {attempt+1})")
            time.sleep(1)
        except Exception as e:
            print(f"[ADB] Excepcion: {e} (intento {attempt+1})")
            time.sleep(1)
    print("[ADB] Todos los intentos de captura fallaron")
    return None


def get_screenshot_webcam():
    """Capture single frame from webcam"""
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("[WEBCAM] No se pudo abrir la camara")
        return None
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    time.sleep(0.2)
    ret, frame = cap.read()
    cap.release()
    if not ret:
        print("[WEBCAM] No se pudo leer frame")
        return None
    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))


# ============================================================
# TKINTER UI CLASSES
# ============================================================
class StartupDialog:
    """Dialog to choose between Mobile or Webcam mode"""
    def __init__(self, master):
        self.master = master
        self.choice = None

        master.title("Origen Video Source de Video ")
        w, h = 350, 150
        ws = master.winfo_screenwidth()
        hs = master.winfo_screenheight()
        x = (ws // 2) - (w // 2)
        y = (hs // 2) - (h // 2)
        master.geometry(f"{w}x{h}+{x}+{y}")

        tk.Label(master, text="¿Qué dispositivo vas a usar para transmitir?",
                 font=("Arial", 11, "bold")).pack(pady=15)

        tk.Button(master, text="Teléfono Móvil (idChess / Android)",
                  width=30, command=self.choose_mobile,
                  bg="#4CAF50", fg="white", font=("Arial", 10, "bold")).pack(pady=5)

        tk.Button(master, text="Cámara Web PC (USB)",
                  width=30, command=self.choose_webcam,
                  bg="#2196F3", fg="white", font=("Arial", 10, "bold")).pack(pady=5)

    def choose_mobile(self):
        self.choice = 'mobile'
        self.master.destroy()

    def choose_webcam(self):
        self.choice = 'webcam'
        self.master.destroy()


class CropSelector:
    """Select crop region and enter player names"""
    def __init__(self, master, image):
        self.master = master
        master.title("Selecciona la zona a transmitir")

        self.original_image = image
        self.orig_width, self.orig_height = image.size

        screen_width = master.winfo_screenwidth()
        screen_height = master.winfo_screenheight()
        max_height = screen_height - 150
        max_width = screen_width - 150

        self.scale = min(max_width / self.orig_width, max_height / self.orig_height, 1.0)
        self.disp_width = int(self.orig_width * self.scale)
        self.disp_height = int(self.orig_height * self.scale)

        self.display_image = self.original_image.resize(
            (self.disp_width, self.disp_height), Image.Resampling.LANCZOS)
        self.tk_image = ImageTk.PhotoImage(self.display_image)

        self.canvas = tk.Canvas(master, width=self.disp_width, height=self.disp_height, cursor="cross")
        self.canvas.pack()
        self.canvas.create_image(0, 0, anchor="nw", image=self.tk_image)

        self.rect = None
        self.start_x = None
        self.start_y = None
        self.crop_coords = None

        self.canvas.bind("<ButtonPress-1>", self.on_button_press)
        self.canvas.bind("<B1-Motion>", self.on_move_press)
        self.canvas.bind("<ButtonRelease-1>", self.on_button_release)

        # Config frame with name entries
        self.frame_config = tk.Frame(master)
        self.frame_config.pack(pady=10, fill=tk.X)

        inner_frame = tk.Frame(self.frame_config)
        inner_frame.pack(anchor="center")

        tk.Label(inner_frame, text="Jugador Superior (Arriba):", font=("Arial", 10, "bold"))\
            .grid(row=0, column=0, padx=5, pady=2)
        self.entry_top = tk.Entry(inner_frame, font=("Arial", 10))
        self.entry_top.insert(0, "Blancas")
        self.entry_top.grid(row=0, column=1, padx=5, pady=2)

        tk.Label(inner_frame, text="Jugador Inferior (Abajo):", font=("Arial", 10, "bold"))\
            .grid(row=1, column=0, padx=5, pady=2)
        self.entry_bottom = tk.Entry(inner_frame, font=("Arial", 10))
        self.entry_bottom.insert(0, "Negras")
        self.entry_bottom.grid(row=1, column=1, padx=5, pady=2)

        tk.Label(master,
                 text="Paso 1: Escribe los nombres.\nPaso 2: Haz clic y arrastra en la imagen para recortar.\nAl soltar, iniciará la transmisión.",
                 font=("Arial", 10, "bold"), fg="blue").pack(pady=5)

        self.p_top = None
        self.p_bottom = None

    def on_button_press(self, event):
        self.start_x = event.x
        self.start_y = event.y
        if self.rect:
            self.canvas.delete(self.rect)
        self.rect = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline='red', width=3)

    def on_move_press(self, event):
        cur_x, cur_y = event.x, event.y
        self.canvas.coords(self.rect, self.start_x, self.start_y, cur_x, cur_y)

    def on_button_release(self, event):
        end_x, end_y = event.x, event.y

        x1 = min(self.start_x, end_x)
        y1 = min(self.start_y, end_y)
        x2 = max(self.start_x, end_x)
        y2 = max(self.start_y, end_y)

        if (x2 - x1) < 10 or (y2 - y1) < 10:
            print("Selección muy pequeña, intenta de nuevo.")
            self.canvas.delete(self.rect)
            self.rect = None
            return

        x1 = max(0, min(x1, self.disp_width))
        y1 = max(0, min(y1, self.disp_height))
        x2 = max(0, min(x2, self.disp_width))
        y2 = max(0, min(y2, self.disp_height))

        orig_x1 = int(x1 / self.scale)
        orig_y1 = int(y1 / self.scale)
        orig_x2 = int(x2 / self.scale)
        orig_y2 = int(y2 / self.scale)

        width = orig_x2 - orig_x1
        height = orig_y2 - orig_y1

        self.crop_coords = (width, height, orig_x1, orig_y1)
        self.p_top = self.entry_top.get().strip() or "Blancas"
        self.p_bottom = self.entry_bottom.get().strip() or "Negras"

        self.master.destroy()


# ============================================================
# VIDEO FRAME GENERATION
# ============================================================
def _make_waiting_frame():
    """Create a dark waiting frame with 'Connecting...' text"""
    img = Image.new('RGB', (800, 600), color=(20, 20, 20))
    try:
        from PIL import ImageDraw, ImageFont
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("arial.ttf", 28)
        except OSError:
            font = ImageFont.load_default()
        text = "Conectando al telefono..."
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text(((800 - tw) // 2, (600 - th) // 2), text, fill=(255, 80, 80), font=font)
    except ImportError:
        pass
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=60)
    return buf.getvalue()


def generate_frames():
    """Generate MJPEG frames for video streaming"""
    waiting_frame = _make_waiting_frame()

    if VIDEO_MODE == 'mobile':
        w, h, x, y = CROP_COORDS
        print(f"[VIDEO] Iniciando captura ADB directa. Recorte: {w}x{h} en ({x}, {y})")
        sys.stdout.flush()

        consecutive_errors = 0

        while True:
            cmd = [ADB_PATH]
            if ADB_SERIAL_MOVIL1:
                cmd.extend(["-s", ADB_SERIAL_MOVIL1])
            cmd.extend(["exec-out", "screencap", "-p"])

            try:
                result = subprocess.run(cmd, capture_output=True, timeout=10)
            except subprocess.TimeoutExpired:
                consecutive_errors += 1
                if consecutive_errors == 1 or consecutive_errors % 30 == 0:
                    print(f"[VIDEO] Timeout ADB (intento {consecutive_errors})")
                    sys.stdout.flush()
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + waiting_frame + b"\r\n")
                time.sleep(0.5)
                continue

            if result.returncode != 0:
                consecutive_errors += 1
                if consecutive_errors == 1 or consecutive_errors % 30 == 0:
                    print(f"[VIDEO] ADB error (codigo {result.returncode}, intento {consecutive_errors})")
                    sys.stdout.flush()
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + waiting_frame + b"\r\n")
                time.sleep(0.5)
                continue

            try:
                img = Image.open(io.BytesIO(result.stdout)).convert("RGB")
                cropped = img.crop((x, y, x + w, y + h))
                buf = io.BytesIO()
                cropped.save(buf, format="JPEG", quality=80)
                frame = buf.getvalue()

                if consecutive_errors > 0:
                    print(f"[VIDEO] ADB recuperado tras {consecutive_errors} fallos")
                    sys.stdout.flush()
                    consecutive_errors = 0

                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n")
            except Exception as e:
                consecutive_errors += 1
                if consecutive_errors == 1 or consecutive_errors % 30 == 0:
                    print(f"[VIDEO] Error procesando frame: {e} (intento {consecutive_errors})")
                    sys.stdout.flush()
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + waiting_frame + b"\r\n")
                time.sleep(0.5)

    elif VIDEO_MODE == 'webcam':
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("[WEBCAM] No se pudo abrir la camara para streaming")
            while True:
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + waiting_frame + b"\r\n")
                time.sleep(0.1)

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        w, h, x, y = CROP_COORDS

        while True:
            ret, frame = cap.read()
            if not ret:
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + waiting_frame + b"\r\n")
                time.sleep(0.1)
                continue

            cropped = frame[y:y+h, x:x+w]
            ret_jpg, buffer = cv2.imencode('.jpg', cropped, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ret_jpg:
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buffer.tobytes() + b"\r\n")
            time.sleep(0.05)

# HTML Template


def get_html_template():
    return """
    <html>
      <head>
        <title>idChess - {% if is_control %}Panel de Control{% else %}Espectador{% endif %}</title>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/chess.js/0.10.3/chess.min.js"></script>
        <style>
          * { margin: 0; padding: 0; box-sizing: border-box; }
          body { background-color: #111; color: white; display: flex; flex-direction: column; height: 100vh; font-family: sans-serif; overflow: hidden; }
          .viewport-wrapper { position: relative; width: 100vw; height: 100vh; overflow: hidden; }
           .board-container { position: absolute; top: 0; left: 0; width: 100%; height: 100%; overflow: hidden; background: #000; }
           {% if is_control %}
           body.control-mode { overflow: hidden; }
           @keyframes fadeNotice {
            0% { opacity: 1; }
            70% { opacity: 1; }
            100% { opacity: 0; }
          }
          .resize-handle {
            position: absolute;
            width: 10px;
            height: 10px;
            background: #FFD700;
            border: 1px solid #fff;
            border-radius: 2px;
            z-index: 50;
            opacity: 0;
            transition: opacity 0.15s, background 0.15s;
            pointer-events: auto;
          }
          .overlay-el.selected .resize-handle { opacity: 1; }
          .resize-handle:hover { background: #fff; opacity: 1; }
          .resize-handle.nw { top: -5px; left: -5px; cursor: nw-resize; }
          .resize-handle.ne { top: -5px; right: -5px; cursor: ne-resize; }
          .resize-handle.sw { bottom: -5px; left: -5px; cursor: sw-resize; }
          .resize-handle.se { bottom: -5px; right: -5px; cursor: se-resize; }
          .resize-handle.n  { top: -5px; left: 50%; transform: translateX(-50%); cursor: n-resize; }
          .resize-handle.s  { bottom: -5px; left: 50%; transform: translateX(-50%); cursor: s-resize; }
          .resize-handle.w  { left: -5px; top: 50%; transform: translateY(-50%); cursor: w-resize; }
          .resize-handle.e  { right: -5px; top: 50%; transform: translateY(-50%); cursor: e-resize; }
          {% endif %}
          #video { display: block; position: absolute; overflow: hidden; }
          #video img { width: 100%; height: 100%; object-fit: contain; display: block; }
          {% if is_control %}
          #video { border: 2px solid #FFD700; }
          {% else %}
          #video { border: none; }
          {% endif %}
          .overlay-el {
            position: absolute;
            color: #ffffff;
            font-weight: 900;
            text-shadow: 2px 2px 0 #000, -1px -1px 0 #000, 1px -1px 0 #000, -1px 1px 0 #000, 1px 1px 0 #000;
            z-index: 10;
            white-space: nowrap;
            letter-spacing: 2px;
            user-select: none;
            font-family: sans-serif;
          }
          .overlay-el.clock {
            font-family: 'Courier New', monospace;
            font-weight: bold;
            text-shadow: 1px 1px 3px rgba(0,0,0,0.8);
          }
          {% if is_control %}
          .overlay-el { cursor: move; }
          .overlay-el.selected { outline: 2px dashed #FFD700; outline-offset: 4px; }
          {% else %}
          .overlay-el { cursor: default; pointer-events: none; }
          .pgn-nav { pointer-events: auto !important; }
          .pgn-nav-btn { pointer-events: auto !important; }
          #pgn-nav-label { pointer-events: auto !important; }
          #board-toolbar button { pointer-events: auto !important; }
          #board-toolbar { pointer-events: auto !important; }
          {% endif %}
          #player1 { top: 5%; left: 5%; }
          #player2 { top: 85%; left: 70%; }
          #clock1 { top: 15%; left: 5%; }
          #clock2 { top: 75%; left: 70%; }
          #board-toolbar {
            position: fixed;
            bottom: 20px;
            left: 50%;
            transform: translateX(-50%);
            z-index: 30;
            display: none;
            gap: 8px;
            background: rgba(0,0,0,0.85);
            border: 1px solid rgba(255,255,255,0.15);
            border-radius: 10px;
            padding: 8px 14px;
            backdrop-filter: blur(8px);
          }
          #board-toolbar.visible { display: flex; }
          #board-toolbar button {
            background: #333;
            color: #ddd;
            border: 1px solid #555;
            border-radius: 6px;
            padding: 6px 12px;
            font-size: 12px;
            font-weight: bold;
            cursor: pointer;
            transition: background 0.15s, color 0.15s;
            white-space: nowrap;
          }
          #board-toolbar button:hover {
            background: #555;
            color: #fff;
          }
          #board-wrapper {
            position: absolute;
            display: block;
            z-index: 10;
            {% if is_control %}cursor: move;{% else %}cursor: default;{% endif %}
            border: 3px solid #1a1a2e;
            border-radius: 6px;
            box-shadow: 0 8px 48px rgba(0,0,0,0.8), 0 0 0 1px rgba(255,255,255,0.05);
            background: #1a1a2e;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            width: min(85vmin, 720px);
            height: min(85vmin, 720px);
          }
          .settings-toggle {
            position: fixed; top: 10px; right: 10px; z-index: 101;
            width: 36px; height: 36px; border-radius: 8px;
            background: rgba(0,0,0,0.85); color: #fff; border: 1px solid #555;
            font-size: 1.2rem; cursor: pointer; display: flex;
            align-items: center; justify-content: center; transition: background 0.15s;
          }
          .settings-toggle:hover { background: #444; }
          .settings-panel {
            position: fixed; top: 52px; right: 10px; z-index: 100;
            background: rgba(0,0,0,0.92); border-radius: 8px; padding: 10px;
            display: none; flex-direction: column; gap: 8px;
            max-height: calc(100vh - 70px); overflow-y: auto;
            min-width: 280px; border: 1px solid #444;
          }
          .settings-panel.open { display: flex; }
          .settings-panel .row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
          .settings-panel .row-label { color: #888; font-size: 0.7rem; width: 100%; }
          .settings-panel button {
            background: #333; color: white; border: 1px solid #555;
            border-radius: 4px; padding: 4px 10px; cursor: pointer;
            font-size: 0.8rem; font-weight: bold; transition: background 0.15s;
          }
          .settings-panel button:hover { background: #555; }
          .settings-panel button.swap { background: #7B1FA2; border-color: #9C27B0; }
          .settings-panel button.swap:hover { background: #9C27B0; }
          .settings-panel button.edit { background: #00695C; border-color: #00897B; }
          .settings-panel button.edit:hover { background: #00897B; }
          .settings-panel button.font { background: #1A237E; border-color: #283593; }
          .settings-panel button.font:hover { background: #283593; }
          .settings-panel button.grid { background: #4A148C; border-color: #6A1B9A; }
          .settings-panel button.grid:hover { background: #6A1B9A; }
          .settings-panel .font-label { color: #aaa; font-size: 0.75rem; min-width: 36px; text-align: center; }
          .settings-panel select {
            background: #222; color: #ccc; border: 1px solid #555;
            border-radius: 4px; padding: 3px 6px; font-size: 0.8rem;
          }
          .settings-panel .sep { width: 100%; height: 1px; background: #444; margin: 2px 0; }
          .status-bar {
            position: fixed; bottom: 0; left: 0; right: 0;
            background: rgba(0,0,0,0.7); color: #aaa; text-align: center;
            padding: 6px; font-size: 0.8rem; z-index: 100;
          }
          .status-bar.ok { color: #4CAF50; }
          .clock-status {
            position: fixed; bottom: 30px; left: 10px; z-index: 100;
            background: rgba(0,0,0,0.7); color: #aaa; padding: 4px 10px;
            border-radius: 4px; font-size: 0.75rem;
          }
          .clock-status.active { color: #4CAF50; }
          .grid-overlay {
            position: fixed; top: 0; left: 0; right: 0; bottom: 0;
            z-index: 5; pointer-events: none; display: none;
          }
          .grid-overlay.visible { display: block; }
          .grid-overlay svg { width: 100%; height: 100%; }
          .toolbar button.grid { background: #4A148C; border-color: #6A1B9A; }
          .toolbar button.grid:hover { background: #6A1B9A; }
          .clock-active {
            background: linear-gradient(to bottom, #00C853, #69F0AE);
            color: #000000;
            padding: 6px 12px;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,200,83,0.4);
            transition: background 0.3s, color 0.3s;
          }
          .clock-inactive {
            background: #1F1F1F;
            color: #555555;
            padding: 6px 12px;
            border-radius: 8px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.3);
            transition: background 0.3s, color 0.3s;
          }
          .clock-low {
            color: #FF0000 !important;
            animation: pulse 1s infinite;
          }
          @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.5} }
          .overlay-el.name {
              padding: 4px 8px;
              border-radius: 6px;
              box-shadow: 0 2px 6px rgba(0,0,0,0.4);
              transition: background 0.3s;
          }
          #name-presets { display:flex; gap:3px; padding:2px; }
          .np-btn { width:28px; height:24px; border-radius:4px; cursor:pointer; border:2px solid transparent; font-size:10px; font-weight:bold; transition:border 0.15s; }
          .np-btn.selected { border-color:#FFD700; box-shadow:0 0 6px rgba(255,215,0,0.6); }
          #game-time-select { background:#222; color:#ccc; border:1px solid #555; border-radius:4px; padding:3px 6px; font-size:0.8rem; }
          .pgn-box { background:#111; border:1px solid #333; border-radius:4px; padding:6px; max-height:120px; overflow-y:auto; font-family:monospace; font-size:0.7rem; color:#ccc; margin-top:4px; word-wrap:break-word; white-space:pre-wrap; }
          .pgn-toggle { display:flex; gap:4px; margin-bottom:4px; }
          .pgn-toggle button { flex:1; padding:4px; font-size:0.7rem; border:1px solid #555; border-radius:4px; cursor:pointer; font-weight:bold; }
          .pgn-toggle button.active { border-color:#e94560; color:#e94560; }
          .pgn-toggle button:not(.active) { background:#222; color:#888; }
          .pgn-status { font-size:0.65rem; color:#888; margin-top:2px; }
          .pgn-status.playing { color:#4CAF50; }
          .pgn-history { max-height:80px; overflow-y:auto; margin-top:4px; }
          .pgn-history a { display:block; font-size:0.65rem; color:#8af; text-decoration:none; padding:1px 0; }
          .pgn-history a:hover { color:#fff; }
          #pgn-overlay {
            background: linear-gradient(145deg, #1a1a2e, #16213e);
            padding: 0;
            border-radius: 12px;
            font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
            font-size: 12px;
            color: #fff;
            z-index: 10;
            width: 260px;
            max-height: 80vh;
            overflow: hidden;
            border: 1px solid rgba(255,255,255,0.08);
            box-shadow: 0 8px 32px rgba(0,0,0,0.6), 0 2px 8px rgba(0,0,0,0.3);
            display: flex;
            flex-direction: column;
            resize: both;
            min-width: 180px;
            min-height: 120px;
          }
          #pgn-overlay .pgn-title {
            font-size: 11px;
            color: #e94560;
            text-transform: uppercase;
            letter-spacing: 2px;
            font-weight: 700;
            text-align: center;
            padding: 10px 12px 8px;
            background: linear-gradient(90deg, rgba(233,69,96,0.15), transparent, rgba(233,69,96,0.15));
            border-bottom: 1px solid rgba(233,69,96,0.25);
          }
          #pgn-overlay .pgn-moves {
            flex: 1;
            overflow-y: auto;
            padding: 8px 10px;
            font-size: 12px;
            line-height: 1;
          }
          #pgn-overlay .pgn-moves::-webkit-scrollbar { width: 4px; }
          #pgn-overlay .pgn-moves::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.15); border-radius: 2px; }
          #pgn-overlay .pgn-moves .pgn-row.replay-active { background: rgba(233,69,96,0.15) !important; border-left: 3px solid #e94560 !important; }
          #pgn-live {
            display: flex;
            flex-direction: column;
            gap: 0;
          }
          .pgn-row {
            display: grid;
            grid-template-columns: 32px 1fr 1fr;
            gap: 0;
            padding: 4px 0;
            border-bottom: 1px solid rgba(255,255,255,0.04);
            transition: background 0.15s;
          }
          .pgn-row:last-child { border-bottom: none; }
          .pgn-row:nth-child(odd) { background: rgba(255,255,255,0.02); }
          .pgn-row .move-num {
            color: #536d8a;
            font-weight: 600;
            font-size: 11px;
            text-align: right;
            padding-right: 8px;
            line-height: 22px;
          }
          .pgn-row .move-white, .pgn-row .move-black {
            font-size: 13px;
            font-weight: 500;
            line-height: 22px;
            padding: 0 4px;
            border-radius: 3px;
            transition: background 0.15s;
          }
          .pgn-row .move-white {
            color: #e8e8e8;
          }
          .pgn-row .move-white:hover {
            background: rgba(255,255,255,0.08);
          }
          .pgn-row .move-black {
            color: #a0aec0;
          }
          .pgn-row .move-black:hover {
            background: rgba(255,255,255,0.06);
          }
          .pgn-row .move-empty {
            color: transparent;
          }
          #pgn-overlay .pgn-count {
            font-size: 10px;
            color: #536d8a;
            text-align: center;
            padding: 6px 0;
            border-top: 1px solid rgba(255,255,255,0.06);
            background: rgba(0,0,0,0.15);
          }
          .pgn-nav {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 4px;
            padding: 6px 8px;
            background: rgba(0,0,0,0.25);
            border-top: 1px solid rgba(255,255,255,0.06);
          }
          .pgn-nav-btn {
            background: #222;
            color: #ccc;
            border: 1px solid #444;
            border-radius: 4px;
            padding: 4px 10px;
            font-size: 12px;
            font-weight: bold;
            cursor: pointer;
            transition: all 0.15s;
            min-width: 32px;
          }
          .pgn-nav-btn:hover { background: #444; color: #fff; }
          .pgn-nav-btn:active { background: #e94560; }
          .pgn-nav-label {
            color: #888;
            font-size: 11px;
            min-width: 40px;
            text-align: center;
            font-family: monospace;
          }
          #pgn-overlay .pgn-actions {
            display: flex;
            flex-direction: row;
            gap: 4px;
            padding: 8px 10px;
            background: rgba(0,0,0,0.2);
            border-top: 1px solid rgba(255,255,255,0.06);
          }
          #pgn-overlay .pgn-actions button {
            flex: 1;
            padding: 6px 8px;
            font-size: 11px;
            font-weight: 600;
            border: none;
            border-radius: 6px;
            cursor: pointer;
            transition: all 0.2s;
            letter-spacing: 0.3px;
          }
          .pgn-btn-copy { background: linear-gradient(135deg, #1a237e, #283593); color: #fff; }
          .pgn-btn-copy:hover { background: linear-gradient(135deg, #283593, #3949ab); transform: translateY(-1px); }
          .pgn-btn-save { background: #00695C; color: #fff; border-color: #00897B !important; }
          .pgn-btn-save:hover { background: #00897B; }
          .pgn-btn-save.flash { background: #4CAF50; border-color: #4CAF50 !important; color: #fff; }
          .pgn-btn-fb { background: #4A148C; color: #fff; border-color: #6A1B9A !important; }
          .pgn-btn-fb:hover { background: #6A1B9A; }
          .pgn-btn-fb.disabled { background: #333; color: #666; border-color: #444 !important; cursor: not-allowed; }
#video { transition: opacity 0.3s; }
           /* === ALERTAS TABLERO === */
           @keyframes kingPulse {
             0%,100% { box-shadow: 0 0 0 3px #e94560, 0 0 12px 4px rgba(233,69,96,0.5); }
             50% { box-shadow: 0 0 0 5px #ff6b6b, 0 0 20px 8px rgba(255,107,107,0.7); }
           }
           @keyframes slideDown {
             from { opacity: 0; transform: translateX(-50%) translateY(-20px); }
             to { opacity: 1; transform: translateX(-50%) translateY(0); }
           }
           @keyframes fadeIn {
             from { opacity: 0; transform: translateY(20px); }
             to { opacity: 1; transform: translateY(0); }
           }
           .king-check {
             position: relative;
           }
           .king-check::after {
             content: '';
             position: absolute;
             inset: 2px;
             border-radius: 50%;
             box-shadow: 0 0 0 3px #e94560, 0 0 12px 4px rgba(233,69,96,0.5);
             animation: kingPulse 1s infinite;
             pointer-events: none;
             z-index: 5;
           }
           #mateModal {
             position: fixed; top: 0; left: 0; width: 100%; height: 100%;
             background: rgba(0,0,0,0.85); backdrop-filter: blur(5px);
             display: none; flex-direction: column; justify-content: center; align-items: center;
             z-index: 300;
           }
           .mate-card {
             background: #1a1a1a; border: 1px solid #e94560; border-radius: 12px;
             padding: 30px 40px; text-align: center;
             box-shadow: 0 20px 50px rgba(233,69,96,0.3);
             animation: fadeIn 0.3s ease;
           }
           .mate-card h2 { color: #e94560; font-size: 1.8rem; margin-bottom: 10px; text-transform: uppercase; letter-spacing: 2px; }
           .mate-card p { color: #fff; font-size: 1.3rem; margin-bottom: 20px; }
           .mate-close {
             background: #e94560; color: #fff; border: none; border-radius: 6px;
             padding: 10px 28px; font-size: 1rem; font-weight: 600; cursor: pointer;
             text-transform: uppercase; letter-spacing: 1px; transition: background 0.15s;
           }
           .mate-close:hover { background: #ff5555; }
           #illegalToast {
             position: fixed; top: 20px; left: 50%; transform: translateX(-50%);
             background: rgba(233,69,96,0.95); color: #fff;
             padding: 12px 24px; border-radius: 8px; font-size: 0.95rem; font-weight: 500;
             z-index: 400; display: none;
             box-shadow: 0 8px 32px rgba(233,69,96,0.4);
             animation: slideDown 0.25s ease;
           }
         </style>
      </head>
      <body>
        <div class="viewport-wrapper" id="viewport-wrapper">
            <div class="board-container {% if is_control %}control-mode{% endif %}" id="board-container">
                <div id="video" class="overlay-el" style="width:min(85vmin,720px);top:50%;left:50%;transform:translate(-50%,-50%);">
                    <img src="/video_feed" style="width:100%;height:100%;object-fit:contain;display:block;">
                </div>
            </div>
            <!-- Overlays flotantes sobre el viewport completo -->
            <div id="player1" class="overlay-el name">{{ p1 }}</div>
            {% if has_clock %}
            <div id="clock1" class="overlay-el clock">{{ clock_top }}</div>
            <div id="clock2" class="overlay-el clock">{{ clock_bottom }}</div>
            {% endif %}
            <div id="player2" class="overlay-el name">{{ p2 }}</div>
            <div id="board-wrapper" class="overlay-el" style="position:absolute;display:none;z-index:10;top:50%;left:50%;transform:translate(-50%,-50%);width:min(85vmin,720px);height:min(85vmin,720px);">
                <canvas id="chess-board" style="width:100%;height:100%;display:block;border-radius:6px;"></canvas>
            </div>
            <div id="board-toolbar">
                <button onclick="toggleBoardOrientation()" title="Girar tablero">&#9850; Girar tablero</button>
                <button onclick="swapNames()" title="Intercambiar arriba/abajo">&#8645; Girar nombres/relojes</button>
                <button onclick="resizeBoard(0.9)" title="Reducir tablero">&#8722;</button>
                <button onclick="resizeBoard(1.1)" title="Agrandar tablero">+</button>
            </div>
            <div id="pgn-overlay" class="overlay-el">
                <div class="pgn-title">PGN</div>
                <div id="pgn-live" class="pgn-moves">Esperando movimientos...</div>
                <div id="pgn-count" class="pgn-count"></div>
                <div class="pgn-nav">
                    <button class="pgn-nav-btn" onclick="goToFirst()" title="Primera jugada">&#9664;&#9664;</button>
                    <button class="pgn-nav-btn" onclick="goToPrev()" title="Jugada anterior">&#9664;</button>
                    <span id="pgn-nav-label" class="pgn-nav-label">0/0</span>
                    <button class="pgn-nav-btn" onclick="goToNext()" title="Siguiente jugada">&#9654;</button>
                    <button class="pgn-nav-btn" onclick="goToLast()" title="Ultima jugada">&#9654;&#9654;</button>
                </div>
                {% if is_control %}
                <div class="pgn-actions">
                    <button class="pgn-btn-copy" onclick="copyPgn()" title="Copiar PGN al portapapeles">&#128203; Copiar</button>
                    <button class="pgn-btn-save" id="pgn-save-btn" onclick="manualSavePgn()" title="Guardar PGN en historial">&#128190; Guardar</button>
                    <button class="pgn-btn-copy" id="pgn-replay-btn" onclick="replayGame()" title="Reproducir historial">&#9654; Reproducir</button>
                    <button class="pgn-btn-copy" id="pgn-stop-btn" onclick="stopReplay()" style="display:none" title="Detener reproduccion">&#9632; Detener</button>
                </div>
                <div id="pgn-saved-notice" style="display:none" class="pgn-saved-notice"></div>
                {% endif %}
            </div>
            <div id="grid-overlay" class="grid-overlay">
                <svg xmlns="http://www.w3.org/2000/svg">
                    <defs>
                        <pattern id="smallGrid" width="50" height="50" patternUnits="userSpaceOnUse">
                            <path d="M 50 0 L 0 0 0 50" fill="none" stroke="rgba(255,255,255,0.15)" stroke-width="1"/>
                        </pattern>
                        <pattern id="largeGrid" width="200" height="200" patternUnits="userSpaceOnUse">
                            <rect width="200" height="200" fill="url(#smallGrid)"/>
                            <path d="M 200 0 L 0 0 0 200" fill="none" stroke="rgba(255,255,255,0.35)" stroke-width="2"/>
                        </pattern>
                    </defs>
                    <rect width="100%" height="100%" fill="url(#largeGrid)"/>
                </svg>
            </div>
            <div id="status" class="status-bar">Conectando al video...</div>
            {% if is_control %}
        <div id="clock-status" class="clock-status">Reloj: {% if has_clock %}Conectado{% else %}Sin movil 2{% endif %}</div>
        <button class="settings-toggle" id="settings-toggle" title="Configuracion" onclick="var p=document.getElementById('settings-panel');if(p)p.classList.toggle('open');">&#9881;</button>
        <button onclick="window.open('/', '_blank')" class="settings-toggle" title="Abrir Espectador" style="right:54px">&#128065;</button>
        <div class="settings-panel" id="settings-panel">
            <div class="row">
                <span class="row-label">Tamano</span>
                <button class="font" id="font-down" title="Reducir">&#8722;</button>
                <span class="font-label" id="font-label">{{ font_size }}px</span>
                <button class="font" id="font-up" title="Aumentar">+</button>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Acciones</span>
                <button class="grid" id="grid-btn" title="Rejilla">#+</button>
                <button class="edit" id="edit-btn" title="Editar nombres">Editar</button>
                <button class="swap" id="swap-btn" title="Intercambiar arriba/abajo">Swap</button>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Estilo nombre</span>
                <button class="np-btn {% if name_preset_idx == 0 %}selected{% endif %}" data-index="0" style="background:#808080;color:#fff" title="Gris / Blanco">Gr</button>
                <button class="np-btn {% if name_preset_idx == 1 %}selected{% endif %}" data-index="1" style="background:#c4a378;color:#fff" title="Marron / Blanco">Mr</button>
                <button class="np-btn {% if name_preset_idx == 2 %}selected{% endif %}" data-index="2" style="background:#000;color:#ff0" title="Negro / Amarillo">N</button>
                <button class="np-btn {% if name_preset_idx == 3 %}selected{% endif %}" data-index="3" style="background:#333;color:#fff" title="Normal (chess.com)">Nm</button>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Ver en pantalla</span>
                <div class="pgn-toggle">
                    <button id="mode-video" class="{% if display_mode == 'video' %}active{% endif %}" onclick="setDisplayMode('video')">Video</button>
                    <button id="mode-board" class="{% if display_mode == 'board' %}active{% endif %}" onclick="setDisplayMode('board')">Tablero</button>
                    <button id="mode-both" class="{% if display_mode == 'both' %}active{% endif %}" onclick="setDisplayMode('both')">Ambos</button>
                </div>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Tema tablero</span>
                <select id="board-theme-select" onchange="setBoardTheme(this.value)">
                    <option value="classic" {% if board_theme == 'classic' %}selected{% endif %}>Clasico (Madera)</option>
                    <option value="gray" {% if board_theme == 'gray' %}selected{% endif %}>Grises</option>
                    <option value="green" {% if board_theme == 'green' %}selected{% endif %}>Verde</option>
                    <option value="blue" {% if board_theme == 'blue' %}selected{% endif %}>Azul</option>
                    <option value="purple" {% if board_theme == 'purple' %}selected{% endif %}>Purpura</option>
                    <option value="gothic" {% if board_theme == 'gothic' %}selected{% endif %}>Gotico</option>
                    <option value="neutral" {% if board_theme == 'neutral' %}selected{% endif %}>Gris Oscuro</option>
                    <option value="neural" {% if board_theme == 'neural' %}selected{% endif %}>Neural (Cyber)</option>
                </select>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Fondo tablero</span>
            </div>
            <div class="row">
                <label style="display:flex;align-items:center;gap:8px;font-size:0.8rem;color:#ccc;cursor:pointer;width:100%;">
                    <input type="checkbox" id="board-bg-toggle" onchange="toggleBoardBg(this.checked)"> Mostrar imagen de fondo
                </label>
            </div>
            <div class="row" style="gap:4px;">
                <input type="file" id="board-bg-input" accept="image/*" style="display:none" onchange="setBoardBgImage(this)">
                <button onclick="document.getElementById('board-bg-input').click()" style="flex:1;padding:4px 8px;background:#333;color:#ccc;border:1px solid #555;border-radius:4px;cursor:pointer;font-size:0.7rem;">Elegir imagen</button>
                <button onclick="clearBoardBg()" style="padding:4px 8px;background:#4a2020;color:#e94560;border:1px solid #6a3030;border-radius:4px;cursor:pointer;font-size:0.7rem;">Quitar</button>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Tiempo partida</span>
                <select id="game-time-select" title="Umbral rojo: >=10min=60s, <10min=10s">
                    <option value="1" {% if game_time_minutes == 1 %}selected{% endif %}>1 min</option>
                    <option value="3" {% if game_time_minutes == 3 %}selected{% endif %}>3 min</option>
                    <option value="5" {% if game_time_minutes == 5 %}selected{% endif %}>5 min</option>
                    <option value="10" {% if game_time_minutes == 10 %}selected{% endif %}>10 min</option>
                    <option value="15" {% if game_time_minutes == 15 %}selected{% endif %}>15 min</option>
                    <option value="30" {% if game_time_minutes == 30 %}selected{% endif %}>30 min</option>
                </select>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Alertas Tablero</span>
            </div>
            <div class="row">
                <label style="display:flex;align-items:center;gap:8px;font-size:0.8rem;color:#ccc;cursor:pointer;width:100%;">
                    <input type="checkbox" id="alert-mate" checked> <span>Jaque Mate (modal)</span>
                </label>
            </div>
            <div class="row">
                <label style="display:flex;align-items:center;gap:8px;font-size:0.8rem;color:#ccc;cursor:pointer;width:100%;">
                    <input type="checkbox" id="alert-check" checked> <span>Jaque (resaltar rey)</span>
                </label>
            </div>
            <div class="row">
                <label style="display:flex;align-items:center;gap:8px;font-size:0.8rem;color:#ccc;cursor:pointer;width:100%;">
                    <input type="checkbox" id="alert-illegal" checked> <span>Mov. Ilegal (toast)</span>
                </label>
            </div>
            <div class="row">
                <span class="row-label">Sonido</span>
                <select id="alert-sound-target" style="flex:1;background:#222;color:#ccc;border:1px solid #555;border-radius:4px;padding:3px 6px;font-size:0.8rem;">
                    <option value="none" selected>Ninguno</option>
                    <option value="spectator">Solo Espectador</option>
                    <option value="admin">Solo Admin</option>
                    <option value="both">Ambos</option>
                </select>
            </div>
            <div class="sep"></div>
            {% if has_clock %}
            <div class="row">
                <button id="toggle-clocks" title="Mostrar/ocultar relojes" style="width:100%">
                    {% if clocks_visible %}Ocultar relojes{% else %}Mostrar relojes{% endif %}
                </button>
            </div>
            {% endif %}
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Captura PGN</span>
            </div>
            <div class="row">
                <select id="pgn-capture-method" onchange="setCaptureMethod(this.value)" style="width:100%;padding:3px 6px;background:#1a1a2e;color:#ccc;border:1px solid #333;border-radius:4px;font-size:0.8rem;">
                    <option value="uiautomator" {% if pgn_adb_speed == 'uiautomator' %}selected{% endif %}>UIAutomator (estable)</option>
                    <option value="screencap" {% if pgn_adb_speed == 'screencap' %}selected{% endif %}>ScreenCap + OCR (rápido)</option>
                </select>
            </div>
            <div class="sep"></div>
            <div class="row">
                <button id="flip-board-btn" onclick="toggleBoardOrientation()" title="Girar tablero" style="width:100%">
                    ♔ Blancas abajo
                </button>
            </div>
            <div class="sep"></div>
            <div class="row">
                <button id="firebase-toggle-btn" title="Activar/desactivar transmisión a Firebase" style="width:100%;{% if firebase_active %}background:#ff4444;{% endif %}">
                    {% if firebase_active %}⏹ Detener transmisión a Firebase{% else %}🔥 Activar transmisión a Firebase{% endif %}
                </button>
            </div>
            <div class="sep"></div>
            <div class="row">
                <button id="b3-toggle-btn" title="Transmitir la partida a B-Chess (APK, escritorio y web)" style="width:100%;" onclick="toggleB3()">
                    📡 Transmitir a B-Chess
                </button>
                <div id="b3-status" style="font-size:0.65rem;color:#888;margin-top:4px;padding-left:2px;">
                    {% if b3_enabled %}Transmitiendo al relay B3{% else %}Sin transmision B3{% endif %}
                </div>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Configuración Avanzada</span>
            </div>
            <div class="row">
                <button id="config-toggle-btn" style="width:100%">
                    ⚙️ Configuración Avanzada
                </button>
            </div>
            <div id="config-panel" class="config-panel" style="display:none;">
                <div class="row">
                    <span class="row-label">Firebase URL</span>
                    <input type="text" id="config-firebase-url" placeholder="https://tu-proyecto.firebaseio.com" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Game ID</span>
                    <input type="text" id="config-game-id" placeholder="partida_principal" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="sep"></div>
                <div class="row">
                    <span class="row-label">Relay B3 (B-Chess)</span>
                    <input type="text" id="config-b3-relay" value="{{ config.get('b3', {}).get('relayUrl', 'ws://127.0.0.1:5892') }}" placeholder="ws://192.168.1.50:5892" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Codigo de transmision B3</span>
                    <input type="text" id="config-b3-stream" value="{{ config.get('b3', {}).get('streamId', 'SCREENCUT') }}" placeholder="SCREENCUT" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Contrasena B3 (opcional)</span>
                    <input type="password" id="config-b3-password" value="{{ config.get('b3', {}).get('password', '') }}" placeholder="(vacio = publico)" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="sep"></div>
                <div class="row">
                    <span class="row-label">ADB Path</span>
                    <input type="text" id="config-adb-path" placeholder="adb.exe" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Scrcpy Path</span>
                    <input type="text" id="config-scrcpy-path" placeholder="scrcpy.exe" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="sep"></div>
                <div class="row">
                    <span class="row-label">Tema Tablero</span>
                    <select id="config-board-theme" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                        <option value="classic">Clásico (Madera)</option>
                        <option value="gray">Grises</option>
                        <option value="green">Verde</option>
                        <option value="blue">Azul</option>
                        <option value="purple">Púrpura</option>
                        <option value="gothic">Gótico</option>
                        <option value="neutral">Gris Oscuro</option>
                        <option value="neural">Neural (Cyber)</option>
                    </select>
                </div>
                <div class="row">
                    <span class="row-label">Tamaño Fuente</span>
                    <input type="number" id="config-font-size" min="10" max="60" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Tamaño Fuente Reloj</span>
                    <input type="number" id="config-clock-font-size" min="10" max="60" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Tamaño Fuente PGN</span>
                    <input type="number" id="config-pgn-font-size" min="8" max="30" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Tiempo Partida (min)</span>
                    <input type="number" id="config-game-time" min="1" max="180" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                </div>
                <div class="row">
                    <span class="row-label">Auto-eliminar (días)</span>
                    <select id="config-auto-delete" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                        <option value="0">Nunca</option>
                        <option value="7">7 días</option>
                        <option value="30">30 días</option>
                        <option value="90">90 días</option>
                    </select>
                </div>
                <div class="row">
                    <span class="row-label">Método PGN</span>
                    <select id="config-pgn-method" style="width:100%;padding:6px;border-radius:4px;border:1px solid #555;background:#222;color:#fff;">
                        <option value="adb">ADB</option>
                        <option value="firebase">Firebase</option>
                    </select>
                </div>
                <div class="sep"></div>
                <div class="row">
                    <button id="config-save-btn" onclick="saveConfig()" style="width:100%;background:#00695C;color:#fff;border:none;border-radius:4px;padding:8px;font-weight:bold;">💾 Guardar Configuración</button>
                </div>
                <div class="row">
                    <button id="config-reset-btn" onclick="resetConfig()" style="width:100%;background:#7B1FA2;color:#fff;border:none;border-radius:4px;padding:8px;font-weight:bold;">↩ Restaurar Defaults</button>
                </div>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Captura PGN</span>
                <div class="pgn-toggle">
                    <button id="pgn-btn-adb" class="active" onclick="setPgnMethod('adb')">ADB</button>
                    <button id="pgn-btn-firebase" onclick="setPgnMethod('firebase')">Firebase</button>
                </div>
            </div>
            <div class="sep"></div>
            <div class="row">
                <span class="row-label">Historial</span>
                <button id="open-history-btn" class="open-history-btn" onclick="openHistoryFolder()" title="Abrir carpeta de historial" style="flex:1;padding:4px 8px;background:#2a2a2a;color:#ccc;border:1px solid #555;border-radius:4px;cursor:pointer;font-size:0.7rem;">
                    &#128193; Abrir carpeta
                </button>
            </div>
            <div class="sep"></div>
            <div class="row">
                <button onclick="window.open('/', '_blank')" style="width:100%">👁 Abrir ventana Espectador</button>
                    <button id="end-game-btn" onclick="endGame()" style="width:100%;background:#b71c1c;color:#fff;margin-top:4px;">⚔️ Terminar partida</button>
                </div>
            </div>
        </div>
        {% endif %}
        <script>
            let is_control = {% if is_control %}true{% else %}false{% endif %};
            let isDragging = {};
            let selectedElement = 'player1';
            let fontSizes = { player1: {{ font_size|default(24)|int }}, player2: {{ font_size|default(24)|int }}, clock1: {{ clock_font_size|default(18)|int }}, clock2: {{ clock_font_size|default(18)|int }}, 'pgn-overlay': {{ pgn_font_size|default(14)|int }} };
            // Apply initial font sizes
            ['player1','player2','clock1','clock2','pgn-overlay'].forEach(function(id) {
                var el = document.getElementById(id);
                if (el && fontSizes[id] !== undefined) el.style.fontSize = fontSizes[id] + 'px';
            });
            let videoImg = document.querySelector('#video img');
            let statusEl = document.getElementById('status');
            let videoOk = false;
            let boardWrapper = document.getElementById('board-wrapper');

            {% if is_control %}
            // === Historial PGN: abrir carpeta ===
            function openHistoryFolder() {
                fetch('/open_history').then(r => r.json()).then(d => {
                    if (d.status === 'ok') {
                        let notice = document.getElementById('pgn-saved-notice');
                        if (notice) { notice.textContent = 'Carpeta abierta'; notice.style.display = 'block'; notice.style.animation = 'none'; notice.offsetHeight; notice.style.animation = ''; setTimeout(() => { notice.style.display = 'none'; }, 3000); }
                    }
                }).catch(err => { console.error('Error abriendo historial:', err); });
            }
            function showHistNotice(msg, isError) {
                let notice = document.getElementById('pgn-saved-notice');
                if (notice) { notice.textContent = msg; notice.style.display = 'block'; notice.style.animation = 'none'; notice.offsetHeight; notice.style.animation = ''; setTimeout(() => { notice.style.display = 'none'; }, 2500); }
            }
            // Terminar partida y guardar historial
            function endGame() {
                fetch('/end_game', {method:'POST'}).then(r=>r.json()).then(d=>{
                    if (d.status==='ok') {
                        if (confirm('¿Reiniciar partida con los mismos nombres y tiempos?')) {
                            // Simple reload: server already limpó datos, manteniendo nombres y tiempos
                            location.reload();
                        } else {
                            // Volver a la pantalla de control para editar configuraciones
                            window.location.href = '/control';
                        }
                    }
                }).catch(()=>{});
            }

            function setCaptureMethod(method) {
                fetch('/set_capture_method', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({method: method})
                }).then(r => r.json()).then(d => {
                    if (d.status !== 'ok') {
                        console.error('Error cambiando método:', d);
                        showHistNotice('Error al cambiar método', true);
                    } else if (method === 'screencap' && !d.tesseract_ok) {
                        showHistNotice('Tesseract OCR no instalado - usando uiautomator', true);
                        document.getElementById('pgn-capture-method').value = 'uiautomator';
                    } else {
                        showHistNotice('Método cambiado a ' + method);
                    }
                }).catch(err => { console.error('Error:', err); });
            }

            function loadPgnFile(filename) {
                window._suppressAlerts = true;
                fetch('/load_pgn/' + encodeURIComponent(filename))
                .then(r => r.json()).then(d => {
                    if (d.status !== 'ok') { showHistNotice('Error al cargar PGN', true); return; }
                    // Restore player names
                    fetch('/update_names', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({top: d.white, bottom: d.black})
                    });
                    // Restore clock time
                    var tc = parseInt(d.time_control) || 10;
                    fetch('/clock_update', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({total: tc + ':00', p1: tc + ':00', p2: tc + ':00', active: 'idle'})
                    });
                    // Load PGN moves into the board
                    if (d.pgn_moves) {
                        updateBoardFromPGN(d.pgn_moves);
                        moveTokens = parseMoveTokens(d.pgn_moves);
                        currentMoveIndex = moveTokens.length;
                        lastPgnTextProcessed = d.pgn_moves;
                    }
                    showHistNotice('Cargado: ' + d.white + ' vs ' + d.black + ' (' + tc + 'min)');
                }).catch(err => { console.error('Error loading PGN:', err); showHistNotice('Error de red', true); });
            }
            {% endif %}

            if (videoImg) {
                videoImg.onload = function() {
                    if (!videoOk) {
                        videoOk = true;
                        statusEl.className = 'status-bar ok';
                        statusEl.textContent = 'Transmision activa';
                        setTimeout(() => { statusEl.style.display = 'none'; }, 3000);
                    }
                };
                videoImg.onerror = function() {
                    videoOk = false;
                    statusEl.className = 'status-bar';
                    statusEl.textContent = 'Error: No se pudo cargar el video.';
                    statusEl.style.display = 'block';
                };
            }

            // Drag and resize functions (available to both control and spectator)
            function dragElement(elmnt, elemId) {
                var pos1 = 0, pos2 = 0, pos3 = 0, pos4 = 0;
                elmnt.onmousedown = dragMouseDown;

                function dragMouseDown(e) {
                    if (e.target.tagName === 'BUTTON' || e.target.closest('.pgn-actions') || e.target.closest('.pgn-nav') || e.target.classList.contains('resize-handle') || e.target.classList.contains('pgn-nav-label')) return;
                    e.preventDefault();
                    isDragging[elemId] = true;
                    selectedElement = elemId;
                    document.querySelectorAll('.overlay-el').forEach(el => el.classList.remove('selected'));
                    elmnt.classList.add('selected');
                    pos3 = e.clientX;
                    pos4 = e.clientY;
                    document.onmouseup = closeDragElement;
                    document.onmousemove = elementDrag;
                }

                function elementDrag(e) {
                    e.preventDefault();
                    pos1 = pos3 - e.clientX;
                    pos2 = pos4 - e.clientY;
                    pos3 = e.clientX;
                    pos4 = e.clientY;
                    elmnt.style.top = (elmnt.offsetTop - pos2) + "px";
                    elmnt.style.left = (elmnt.offsetLeft - pos1) + "px";
                }

                function closeDragElement() {
                    document.onmouseup = null;
                    document.onmousemove = null;
                    isDragging[elemId] = false;
                    if (elemId === 'board-wrapper') boardCustomPosition = true;
                    if (['player1','player2','clock1','clock2'].includes(elemId)) elemCustomPos[elemId] = true;
                    let parentH = elmnt.offsetParent.offsetHeight || window.innerHeight;
                    let parentW = elmnt.offsetParent.offsetWidth || window.innerWidth;
                    let pctTop = (elmnt.offsetTop / parentH * 100).toFixed(2) + "%";
                    let pctLeft = (elmnt.offsetLeft / parentW * 100).toFixed(2) + "%";
                    if (is_control) {
                        fetch('/update_pos', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ element: elemId, top: pctTop, left: pctLeft })
                        });
                    }
                }
            }

            function initResizeHandles(elmnt, elemId) {
                const handles = ['nw', 'ne', 'sw', 'se', 'n', 's', 'w', 'e'];
                handles.forEach(pos => {
                    const h = document.createElement('div');
                    h.className = 'resize-handle ' + pos;
                    h.dataset.resizePos = pos;
                    h.dataset.elemId = elemId;
                    elmnt.appendChild(h);
                });

                elmnt.querySelectorAll('.resize-handle').forEach(handle => {
                    handle.oncontextmenu = function(e) { e.preventDefault(); return false; };
handle.onmousedown = function(e) {
                      // Allow left (0) or right (2) mouse button for resizing
                      if (e.button !== 0 && e.button !== 2) return;
                      e.preventDefault();
                        e.stopPropagation();
                        const pos = handle.dataset.resizePos;
                        const elemId = handle.dataset.elemId;
                        const target = document.getElementById(elemId);
                        if (!target) return;
                        isDragging[elemId] = true;
                        selectedElement = elemId;
                        document.querySelectorAll('.overlay-el').forEach(el => el.classList.remove('selected'));
                        target.classList.add('selected');

                        const startX = e.clientX;
                        const startY = e.clientY;
                        const startW = target.offsetWidth;
                        const startH = target.offsetHeight;
                        const startL = target.offsetLeft;
                        const startT = target.offsetTop;
                        const startFont = parseFloat(getComputedStyle(target).fontSize) || fontSizes[elemId];

                        function doResize(e) {
                            e.preventDefault();
                            let dx = e.clientX - startX;
                            let dy = e.clientY - startY;
                            let newW = startW;
                            let newH = startH;
                            let newL = startL;
                            let newT = startT;

                            if (pos.includes('e')) newW = Math.max(60, startW + dx);
                            if (pos.includes('w')) { newW = Math.max(60, startW - dx); newL = startL + dx; }
                            if (pos.includes('s')) newH = Math.max(30, startH + dy);
                            if (pos.includes('n')) { newH = Math.max(30, startH - dy); newT = startT + dy; }

                            target.style.width = newW + 'px';
                            target.style.height = newH + 'px';
                            target.style.left = newL + 'px';
                            target.style.top = newT + 'px';

                            const scale = Math.max(newW / startW, newH / startH);
                            const newFont = Math.max(8, Math.min(120, Math.round(startFont * scale)));
                            fontSizes[elemId] = newFont;
                            target.style.fontSize = newFont + 'px';
                        }

                        function stopResize() {
                            document.onmousemove = null;
                            document.onmouseup = null;
                            isDragging[elemId] = false;
                            if (elemId === 'board-wrapper') boardCustomSize = true;
                            if (boardWrapper && elemId === 'board-wrapper') renderChessBoard();
                            // Persist size to server for PGN overlay and video
                            if (elemId === 'pgn-overlay' || elemId === 'video') {
                                fetch('/update_pos', {
                                    method: 'POST',
                                    headers: { 'Content-Type': 'application/json' },
                                    body: JSON.stringify({
                                        element: elemId,
                                        top: target.style.top,
                                        left: target.style.left,
                                        width: target.style.width,
                                        height: target.style.height
                                    })
                                });
                            }
                        }

                        document.onmousemove = doResize;
                        document.onmouseup = stopResize;
                    };
                });
            }

            let namePresets = [
                {bg: "#808080", fg: "#ffffff"},
                {bg: "#c4a378", fg: "#ffffff"},
                {bg: "#000000", fg: "#ffff00"},
                {bg: "transparent", fg: "#ffffff"}
            ];

            function applyNameColors(el1, el2, presetIdx) {
                let p = namePresets[presetIdx] || namePresets[3];
                el1.style.backgroundColor = p.bg === "transparent" ? "transparent" : p.bg;
                el1.style.color = p.fg;
                el2.style.backgroundColor = p.bg === "transparent" ? "transparent" : p.bg;
                el2.style.color = p.fg;
            }

            function parseSecs(t) {
                if (t.indexOf(':') === -1) return 9999;
                let parts = t.split(':');
                return parseInt(parts[0]) * 60 + parseInt(parts[1]);
            }

            function applyClockState(c1, c2, active, gameTimeMin) {
                if (!c1 || !c2) return;
                c1.classList.remove('clock-active', 'clock-inactive', 'clock-low');
                c2.classList.remove('clock-active', 'clock-inactive', 'clock-low');
                if (active === 'p1') {
                    c1.classList.add('clock-active');
                    c2.classList.add('clock-inactive');
                } else if (active === 'p2') {
                    c2.classList.add('clock-active');
                    c1.classList.add('clock-inactive');
                } else {
                    c1.classList.add('clock-inactive');
                    c2.classList.add('clock-inactive');
                }
                let threshold = gameTimeMin >= 10 ? 60 : 10;
                if (parseSecs(c1.innerText.trim()) <= threshold) c1.classList.add('clock-low');
                if (parseSecs(c2.innerText.trim()) <= threshold) c2.classList.add('clock-low');
            }

            let lastAppliedDisplayMode = {{ display_mode|tojson }}; // Initialize with backend value
            setTimeout(() => { // Apply initial mode after a short delay to ensure elements are ready
                if (lastAppliedDisplayMode) {
                    applyDisplayMode(lastAppliedDisplayMode);
                }
            }, 100); // 100ms delay

            setInterval(() => {
                fetch('/get_data')
                .then(response => response.json())
                .then(data => {
                    let p1 = document.getElementById('player1');
                    let p2 = document.getElementById('player2');
                    let c1 = document.getElementById('clock1');
                    let c2 = document.getElementById('clock2');
        let pgnEl = document.getElementById('pgn-overlay');
        let bwEl = document.getElementById('board-wrapper');
        let videoEl = document.getElementById('video');

                    if (!p1 || !p2 || !c1 || !c2) return;

                    if (!isDragging['player1'] && !elemCustomPos['player1']) {
                        p1.innerText = data.top_name;
                        p1.style.top = data.pos_top.top; p1.style.left = data.pos_top.left; p1.style.transform = '';
                    } else {
                        p1.innerText = data.top_name;
                    }
                    if (!isDragging['player2'] && !elemCustomPos['player2']) {
                        p2.innerText = data.bottom_name;
                        p2.style.top = data.pos_bottom.top; p2.style.left = data.pos_bottom.left; p2.style.transform = '';
                    } else {
                        p2.innerText = data.bottom_name;
                    }
                    if (!isDragging['clock1'] && !elemCustomPos['clock1']) {
                        c1.innerText = data.clock_top;
                        c1.style.top = data.pos_clock_top.top; c1.style.left = data.pos_clock_top.left; c1.style.transform = '';
                    } else {
                        c1.innerText = data.clock_top;
                    }
                    if (!isDragging['clock2'] && !elemCustomPos['clock2']) {
                        c2.innerText = data.clock_bottom;
                        c2.style.top = data.pos_clock_bottom.top; c2.style.left = data.pos_clock_bottom.left; c2.style.transform = '';
                    } else {
                        c2.innerText = data.clock_bottom;
                    }
                    if (pgnEl && !isDragging['pgn-overlay'] && data.pos_pgn) {
                        pgnEl.style.top = data.pos_pgn.top; pgnEl.style.left = data.pos_pgn.left;
                        if (data.pgn_width) pgnEl.style.width = data.pgn_width;
                        if (data.pgn_height) pgnEl.style.height = data.pgn_height;
                    }
                    if (bwEl && !isDragging['board-wrapper'] && data.pos_board) {
                        if (!boardCustomPosition) {
                            bwEl.style.top = data.pos_board.top; bwEl.style.left = data.pos_board.left;
                        }
                    }

                    fontSizes['player1'] = data.font_sizes.player1;
                    fontSizes['player2'] = data.font_sizes.player2;
                    fontSizes['clock1'] = data.font_sizes.clock1;
                    fontSizes['clock2'] = data.font_sizes.clock2;
                    fontSizes['pgn-overlay'] = data.font_sizes['pgn-overlay'];
                    if (!isDragging['player1']) p1.style.fontSize = data.font_sizes.player1 + 'px';
                    if (!isDragging['player2']) p2.style.fontSize = data.font_sizes.player2 + 'px';
                    if (!isDragging['clock1']) c1.style.fontSize = data.font_sizes.clock1 + 'px';
                    if (!isDragging['clock2']) c2.style.fontSize = data.font_sizes.clock2 + 'px';

                    if (pgnEl && !isDragging['pgn-overlay']) {
                        pgnEl.style.fontSize = data.font_sizes['pgn-overlay'] + 'px';
                        let movesEl = pgnEl.querySelector('.pgn-moves');
                        if (movesEl) movesEl.style.fontSize = Math.max(8, data.font_sizes['pgn-overlay'] - 1) + 'px';
                    }
                    // Apply video size and position
                    videoEl = document.getElementById('video');
                    if (videoEl && !isDragging['video']) {
                        if (data.pos_video) {
                            videoEl.style.top = data.pos_video.top;
                            videoEl.style.left = data.pos_video.left;
                        }
                        if (data.video_width) videoEl.style.width = data.video_width;
                        if (data.video_height) videoEl.style.height = data.video_height;
                    }

                    if (data.clock_active) applyClockState(c1, c2, data.clock_active, data.game_time_minutes);
                    c1.style.display = data.clocks_visible ? '' : 'none';
                    c2.style.display = data.clocks_visible ? '' : 'none';
                    if (data.name_preset_idx !== undefined) applyNameColors(p1, p2, data.name_preset_idx);
                    if (data.display_mode !== undefined) {
                        if (data.display_mode !== lastAppliedDisplayMode) {
                            applyDisplayMode(data.display_mode);
                            lastAppliedDisplayMode = data.display_mode;
                        }
                    }

                    // Sync alert settings from server (for spectators)
                    if (!is_control && data.alert_settings) {
                        alertSettings.mate = data.alert_settings.mate !== false;
                        alertSettings.check = data.alert_settings.check !== false;
                        alertSettings.illegal = data.alert_settings.illegal !== false;
                        alertSettings.soundTarget = data.alert_settings.soundTarget || 'none';
                        if (!alertSettings.check) clearKingCheck();
                    }

                    // Sync board background image from server
                    if (!is_control && data.board_bg_enabled !== undefined) {
                        boardBgEnabled = data.board_bg_enabled;
                        boardBgData = data.board_bg_image || null;
                        applyBoardBg();
                    }

                    if (is_control) updateFontLabel();
                })
                .catch(err => console.warn('Poll error:', err));
            }, 1000);

            if (is_control) {
                document.getElementById('settings-toggle').addEventListener('click', function() {
                    document.getElementById('settings-panel').classList.toggle('open');
                });

                var tcBtn = document.getElementById('toggle-clocks');
                if (tcBtn) {
                    tcBtn.addEventListener('click', function() {
                        fetch('/toggle_clocks', {method:'POST'}).then(r=>r.json()).then(d => {
                            let c1 = document.getElementById('clock1');
                            let c2 = document.getElementById('clock2');
                            if (c1) c1.style.display = d.visible ? '' : 'none';
                            if (c2) c2.style.display = d.visible ? '' : 'none';
                            this.textContent = d.visible ? 'Ocultar relojes' : 'Mostrar relojes';
                        });
                    });
                }

                document.getElementById('firebase-toggle-btn').addEventListener('click', function() {
                    fetch('/toggle_firebase', {method:'POST'}).then(r=>r.json()).then(d => {
                        this.textContent = d.firebase_active ? '⏹ Detener transmisión a Firebase' : '🔥 Activar transmisión a Firebase';
                        if (d.firebase_active) {
                            this.style.backgroundColor = '#ff4444';
                        } else {
                            this.style.backgroundColor = '';
                        }
                    });
                });

                document.getElementById('config-toggle-btn').addEventListener('click', function() {
                    toggleConfigPanel();
                });

                document.getElementById('grid-btn').addEventListener('click', function() {
                    let grid = document.getElementById('grid-overlay');
                    grid.classList.toggle('visible');
                    this.textContent = grid.classList.contains('visible') ? '#-' : '#+';
                });

                document.querySelectorAll('.np-btn').forEach(btn => {
                    btn.addEventListener('click', function() {
                        let idx = parseInt(this.dataset.index);
                        document.querySelectorAll('.np-btn').forEach(b => b.classList.remove('selected'));
                        this.classList.add('selected');
                        fetch('/set_name_preset', {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json'},
                            body: JSON.stringify({preset: idx})
                        });
                    });
                });

                document.getElementById('game-time-select').addEventListener('change', function() {
                    fetch('/set_game_time', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({minutes: parseInt(this.value)})
                    });
                });

                document.getElementById('font-down').addEventListener('click', function() {
                    let elem = selectedElement || 'player1';
                    fetch('/set_font_size', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({element: elem, delta: -2})
                    }).then(r => r.json()).then(d => {
                        fontSizes[elem] = d.font_size;
                        let el = document.getElementById(elem);
                        if (el) el.style.fontSize = d.font_size + 'px';
                        updateFontLabel();
                    });
                });

                document.getElementById('font-up').addEventListener('click', function() {
                    let elem = selectedElement || 'player1';
                    fetch('/set_font_size', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({element: elem, delta: 2})
                    }).then(r => r.json()).then(d => {
                        fontSizes[elem] = d.font_size;
                        let el = document.getElementById(elem);
                        if (el) el.style.fontSize = d.font_size + 'px';
                        updateFontLabel();
                    });
                });

                function updateFontLabel() {
                    let elem = selectedElement || 'player1';
                    let label = document.getElementById('font-label');
                    if (label && fontSizes[elem] !== undefined) {
                        label.textContent = fontSizes[elem] + 'px';
                    }
                }
                window.updateFontLabel = updateFontLabel;

                let playerTopName = {{ p1|tojson }};
                let playerBottomName = {{ p2|tojson }};

                document.getElementById('edit-btn').addEventListener('click', function() {
                    let topName = prompt('Nombre Jugador 1 (arriba):', playerTopName);
                    if (topName === null) return;
                    let bottomName = prompt('Nombre Jugador 2 (abajo):', playerBottomName);
                    if (bottomName === null) return;
                    fetch('/update_names', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({top: topName || 'Jugador 1', bottom: bottomName || 'Jugador 2'})
                    }).then(r => r.json()).then(() => {
                        document.getElementById('player1').innerText = topName || 'Jugador 1';
                        document.getElementById('player2').innerText = bottomName || 'Jugador 2';
                        playerTopName = topName || 'Jugador 1';
                        playerBottomName = bottomName || 'Jugador 2';
                    });
                });

                document.getElementById('swap-btn').addEventListener('click', function() { swapNames(); });

                function toggleConfigPanel() {
                    let panel = document.getElementById('config-panel');
                    if (panel) panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
                }
                window.toggleConfigPanel = toggleConfigPanel;

                function saveConfig() {
                    let data = {};
                    let fbUrl = document.getElementById('config-firebase-url');
                    let gameId = document.getElementById('config-game-id');
                    let adbPath = document.getElementById('config-adb-path');
                    let scrcpyPath = document.getElementById('config-scrcpy-path');
                    let boardTheme = document.getElementById('config-board-theme');
                    let fontSize = document.getElementById('config-font-size');
                    let clockFontSize = document.getElementById('config-clock-font-size');
                    let pgnFontSize = document.getElementById('config-pgn-font-size');
                    let gameTime = document.getElementById('config-game-time');
                    let autoDelete = document.getElementById('config-auto-delete');
                    let pgnMethod = document.getElementById('config-pgn-method');
                    let b3Relay = document.getElementById('config-b3-relay');
                    let b3Stream = document.getElementById('config-b3-stream');
                    let b3Password = document.getElementById('config-b3-password');
                    if (fbUrl && fbUrl.value) data['firebase.databaseURL'] = fbUrl.value;
                    if (gameId && gameId.value) data['firebase.gameId'] = gameId.value;
                    if (b3Relay && b3Relay.value) data['b3.relayUrl'] = b3Relay.value.trim();
                    if (b3Stream && b3Stream.value) data['b3.streamId'] = b3Stream.value.trim().toUpperCase();
                    if (b3Password) data['b3.password'] = b3Password.value;
                    if (adbPath && adbPath.value) data['video.adbPath'] = adbPath.value;
                    if (scrcpyPath && scrcpyPath.value) data['video.scrcpyPath'] = scrcpyPath.value;
                    if (boardTheme) data['display.boardTheme'] = boardTheme.value;
                    if (fontSize && fontSize.value) data['display.fontSize'] = parseInt(fontSize.value);
                    if (clockFontSize && clockFontSize.value) data['display.clockFontSize'] = parseInt(clockFontSize.value);
                    if (pgnFontSize && pgnFontSize.value) data['display.pgnFontSize'] = parseInt(pgnFontSize.value);
                    if (gameTime && gameTime.value) data['game.timeMinutes'] = parseInt(gameTime.value);
                    if (autoDelete) data['game.autoDeleteDays'] = parseInt(autoDelete.value);
                    if (pgnMethod) data['pgn.captureMethod'] = pgnMethod.value;
                    fetch('/api/config', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(data)
                    }).then(r => r.json()).then(d => {
                        if (d.status === 'ok') {
                            let notice = document.getElementById('pgn-saved-notice');
                            if (notice) { notice.textContent = 'Configuración guardada'; notice.style.display = 'block'; setTimeout(() => { notice.style.display = 'none'; }, 3000); }
                        }
                    }).catch(() => {});
                }
                window.saveConfig = saveConfig;

                // ========================================================
                // Transmision B3 hacia B-Chess (APK / escritorio / web)
                // ========================================================
                function b3StatusText(text) {
                    let el = document.getElementById('b3-status');
                    if (el) el.textContent = text;
                }

                function toggleB3() {
                    let btn = document.getElementById('b3-toggle-btn');
                    let relay = document.getElementById('config-b3-relay');
                    let stream = document.getElementById('config-b3-stream');
                    let password = document.getElementById('config-b3-password');
                    let isRunning = btn && btn.dataset.running === '1';
                    let url = isRunning ? '/api/b3/stop' : '/api/b3/start';
                    let body = isRunning ? {} : {
                        relayUrl: relay ? relay.value.trim() : '',
                        streamId: stream ? stream.value.trim().toUpperCase() : '',
                        password: password ? password.value : ''
                    };
                    b3StatusText('Conectando con el relay B3...');
                    fetch(url, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(body)
                    }).then(r => r.json()).then(d => {
                        if (d.status === 'ok') {
                            if (btn) {
                                btn.dataset.running = isRunning ? '0' : '1';
                                btn.textContent = isRunning ? '📡 Transmitir a B-Chess' : '⏹ Detener transmision B3';
                                btn.style.background = isRunning ? '' : '#ff4444';
                            }
                            b3StatusText(d.message || (isRunning ? 'Transmision B3 detenida' : 'Transmitiendo a B-Chess'));
                        } else {
                            b3StatusText('Error: ' + (d.message || 'desconocido'));
                        }
                    }).catch(err => {
                        b3StatusText('Error: ' + err.message);
                    });
                }
                window.toggleB3 = toggleB3;

                document.addEventListener('DOMContentLoaded', function () {
                    let btn = document.getElementById('b3-toggle-btn');
                    if (!btn) return;
                    btn.addEventListener('click', toggleB3);
                    fetch('/api/b3/status').then(r => r.json()).then(d => {
                        if (d && d.running) {
                            btn.dataset.running = '1';
                            btn.textContent = '⏹ Detener transmision B3';
                            btn.style.background = '#ff4444';
                            b3StatusText('Transmitiendo al relay B3 (' + (d.streamId || '') + ')');
                        }
                    }).catch(() => {});
                });

                function resetConfig() {
                    if (!confirm('Restaurar configuración a valores por defecto?')) return;
                    fetch('/api/config/reset', { method: 'POST' }).then(r => r.json()).then(d => {
                        if (d.status === 'ok') location.reload();
                    }).catch(() => {});
                }
                window.resetConfig = resetConfig;

                function setAutoDelete(days) {
                    fetch('/set_auto_delete', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({days: parseInt(days)})
                    }).catch(() => {});
                }
                window.setAutoDelete = setAutoDelete;

                function setPgnMethod(method) {
                    fetch('/pgn_set_method', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({method: method})
                    }).then(r => r.json()).then(d => {
                        let btnAdb = document.getElementById('pgn-btn-adb');
                        let btnFb = document.getElementById('pgn-btn-firebase');
                        if (btnAdb) btnAdb.className = d.method === 'adb' ? 'active' : '';
                        if (btnFb) btnFb.className = d.method === 'firebase' ? 'active' : '';
                    });
                }

                function setDisplayMode(mode) {
                    fetch('/set_display_mode', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({mode: mode})
                    }).then(r => r.json()).then(d => {
                        applyDisplayMode(d.mode);
                        ['mode-video', 'mode-board', 'mode-both'].forEach(id => {
                            let b = document.getElementById(id);
                            if (b) b.classList.remove('active');
                        });
                        let btn = document.getElementById('mode-' + mode);
                        if (btn) btn.classList.add('active');
                    });
                }

            } // end if (is_control) - settings panel only

                let boardCustomPosition = false;
                let boardCustomSize = false;
                let elemCustomPos = {};

                function applyDisplayMode(mode) {
                    let videoEl = document.getElementById('video');
                    let boardWrapper = document.getElementById('board-wrapper');
                    let sidePanel = document.getElementById('side-panel');
                    let toolbar = document.getElementById('board-toolbar');
                    if (!videoEl || !boardWrapper) return;
                    if (mode === 'video') {
                        videoEl.style.display = '';
                        boardWrapper.style.display = 'none';
                        videoEl.style.opacity = '1';
                        if (sidePanel) sidePanel.classList.remove('visible');
                        if (toolbar) toolbar.classList.remove('visible');
                        let pgnEl = document.getElementById('pgn-overlay');
                        if (pgnEl) pgnEl.style.display = '';
                        ['player1','player2','clock1','clock2'].forEach(id => {
                            let el = document.getElementById(id);
                            if (el) el.style.display = '';
                        });
                    } else if (mode === 'board') {
                        videoEl.style.display = 'none';
                        boardWrapper.style.display = '';
                        if (!boardCustomPosition) {
                            boardWrapper.style.top = '50%';
                            boardWrapper.style.left = '50%';
                            boardWrapper.style.right = 'auto';
                            boardWrapper.style.transform = 'translate(-50%, -50%)';
                        }
                        if (!boardCustomSize) {
                            boardWrapper.style.width = 'min(85vmin, 720px)';
                            boardWrapper.style.height = 'min(85vmin, 720px)';
                        }
                        boardWrapper.style.zIndex = '20';
                        boardWrapper.style.background = '#0d1117';
                        boardWrapper.style.border = '3px solid #30363d';
                        boardWrapper.style.borderRadius = '8px';
                        boardWrapper.style.boxShadow = '0 16px 64px rgba(0,0,0,0.9), 0 0 0 1px rgba(255,255,255,0.08)';
                        if (toolbar) toolbar.classList.add('visible');
                        let pgnEl = document.getElementById('pgn-overlay');
                        if (pgnEl) pgnEl.style.display = '';
                        ['player1','player2','clock1','clock2'].forEach(id => {
                            let el = document.getElementById(id);
                            if (el) el.style.display = '';
                        });
                        let p1 = document.getElementById('player1');
                        let p2 = document.getElementById('player2');
                        let c1 = document.getElementById('clock1');
                        let c2 = document.getElementById('clock2');
                        if (p1 && !isDragging['player1'] && !elemCustomPos['player1']) { p1.style.top = 'calc(50% - min(42.5vmin, 360px) - 10px)'; p1.style.left = 'calc(50% + min(42.5vmin, 360px) + 10px)'; p1.style.transform = 'translateX(0)'; }
                        if (c1 && !isDragging['clock1'] && !elemCustomPos['clock1']) { c1.style.top = 'calc(50% - min(42.5vmin, 360px) + 20px)'; c1.style.left = 'calc(50% + min(42.5vmin, 360px) + 10px)'; c1.style.transform = 'translateX(0)'; }
                        if (p2 && !isDragging['player2'] && !elemCustomPos['player2']) { p2.style.top = 'calc(50% + min(42.5vmin, 360px) - 50px)'; p2.style.left = 'calc(50% + min(42.5vmin, 360px) + 10px)'; p2.style.transform = 'translateX(0)'; }
                        if (c2 && !isDragging['clock2'] && !elemCustomPos['clock2']) { c2.style.top = 'calc(50% + min(42.5vmin, 360px) - 20px)'; c2.style.left = 'calc(50% + min(42.5vmin, 360px) + 10px)'; c2.style.transform = 'translateX(0)'; }
                        renderChessBoard();
                        applyBoardBg();
                    } else {
                        videoEl.style.display = '';
                        boardWrapper.style.display = '';
                        if (!boardCustomPosition) {
                            boardWrapper.style.top = '50%';
                            boardWrapper.style.left = '50%';
                            boardWrapper.style.right = 'auto';
                            boardWrapper.style.transform = 'translate(-50%, -50%)';
                        }
                        if (!boardCustomSize) {
                            boardWrapper.style.width = 'min(55vmin, 450px)';
                            boardWrapper.style.height = 'min(55vmin, 450px)';
                        }
                        boardWrapper.style.zIndex = '10';
                        boardWrapper.style.background = '#1a1a2e';
                        boardWrapper.style.border = '3px solid #1a1a2e';
                        boardWrapper.style.borderRadius = '6px';
                        boardWrapper.style.boxShadow = '0 8px 48px rgba(0,0,0,0.8), 0 0 0 1px rgba(255,255,255,0.05)';
                        if (toolbar) toolbar.classList.add('visible');
                        let pgnEl = document.getElementById('pgn-overlay');
                        if (pgnEl) pgnEl.style.display = '';
                        ['player1','player2','clock1','clock2'].forEach(id => {
                            let el = document.getElementById(id);
                            if (el) el.style.display = '';
                        });
                        let p1 = document.getElementById('player1');
                        let p2 = document.getElementById('player2');
                        let c1 = document.getElementById('clock1');
                        let c2 = document.getElementById('clock2');
                        if (p1 && !isDragging['player1'] && !elemCustomPos['player1']) { p1.style.top = '10px'; p1.style.left = 'calc(100% + 10px)'; p1.style.transform = 'none'; }
                        if (c1 && !isDragging['clock1'] && !elemCustomPos['clock1']) { c1.style.top = '40px'; c1.style.left = 'calc(100% + 10px)'; c1.style.transform = 'none'; }
                        if (p2 && !isDragging['player2'] && !elemCustomPos['player2']) { p2.style.bottom = '40px'; p2.style.left = 'calc(100% + 10px)'; p2.style.transform = 'none'; }
                        if (c2 && !isDragging['clock2'] && !elemCustomPos['clock2']) { c2.style.bottom = '10px'; c2.style.left = 'calc(100% + 10px)'; c2.style.transform = 'none'; }
                        setTimeout(function() { renderChessBoard(); }, 50);
                    }
                    if (is_control) syncPositionsToServer();
                }

                function syncPositionsToServer() {
                    ['player1','player2','clock1','clock2','pgn-overlay','board-wrapper','video'].forEach(id => {
                        let el = document.getElementById(id);
                        if (!el) return;
                        let pctTop = (el.offsetTop / (el.offsetParent.offsetHeight || window.innerHeight) * 100).toFixed(2) + '%';
                        let pctLeft = (el.offsetLeft / (el.offsetParent.offsetWidth || window.innerWidth) * 100).toFixed(2) + '%';
                        fetch('/update_pos', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ element: id, top: pctTop, left: pctLeft })
                        }).catch(() => {});
                    });
                }
                window.syncPositionsToServer = syncPositionsToServer;

                const BOARD_THEMES = {
                    classic: { light: '#F0D9B5', dark: '#B58863' },
                    gray:    { light: '#d1d5db', dark: '#4b5563' },
                    green:   { light: '#4a7a3c', dark: '#2d5a27' },
                    blue:    { light: '#3b82f6', dark: '#1e3a8a' },
                    purple:  { light: '#7c3aed', dark: '#4c1d95' },
                    gothic:  { light: '#2d2d2d', dark: '#1a1a1a' },
                    neutral: { light: '#1f2937', dark: '#111827' },
                    neural:  { light: '#0d2d2d', dark: '#06161a' },
                };
                let currentBoardTheme = {{ board_theme|tojson }};

                function setBoardTheme(theme) {
                    fetch('/set_board_theme', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({theme: theme})
                    }).then(r => r.json()).then(d => {
                        currentBoardTheme = d.theme;
                        renderChessBoard();
                    });
                }

                // === BOARD BACKGROUND IMAGE ===
                let boardBgEnabled = localStorage.getItem('boardBgEnabled') === 'true';
                let boardBgData = localStorage.getItem('boardBgImage') || null;
                function applyBoardBg() {
                    let bw = document.getElementById('board-wrapper');
                    if (!bw) { console.warn('Board wrapper not found for bg'); return; }
                    if (boardBgEnabled && boardBgData) {
                        bw.style.backgroundImage = 'url(' + boardBgData + ')';
                        bw.style.backgroundSize = 'cover';
                        bw.style.backgroundPosition = 'center';
                        // Also remove solid color so image shows
                        bw.style.backgroundColor = 'transparent';
                        console.log('Board bg applied, data length:', boardBgData.length);
                    } else {
                        bw.style.backgroundImage = 'none';
                        bw.style.background = '';
                        console.log('Board bg cleared');
                    }
                }
                function toggleBoardBg(enabled) {
                    boardBgEnabled = enabled;
                    localStorage.setItem('boardBgEnabled', enabled);
                    if (!enabled) { boardBgData = null; localStorage.removeItem('boardBgImage'); }
                    applyBoardBg();
                    syncBoardBgToServer();
                }
                function setBoardBgImage(input) {
                    var file = input.files[0];
                    if (!file) return;
                    var reader = new FileReader();
                    reader.onload = function(e) {
                        boardBgData = e.target.result;
                        boardBgEnabled = true;
                        localStorage.setItem('boardBgEnabled', true);
                        localStorage.setItem('boardBgImage', boardBgData);
                        document.getElementById('board-bg-toggle').checked = true;
                        applyBoardBg();
                        syncBoardBgToServer();
                    };
                    reader.readAsDataURL(file);
                }
                function clearBoardBg() {
                    boardBgData = null;
                    boardBgEnabled = false;
                    localStorage.setItem('boardBgEnabled', false);
                    localStorage.removeItem('boardBgImage');
                    document.getElementById('board-bg-toggle').checked = false;
                    applyBoardBg();
                    syncBoardBgToServer();
                }
                function syncBoardBgToServer() {
                    fetch('/set_board_bg', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({enabled: boardBgEnabled, image: boardBgData || null})
                    }).catch(() => {});
                }

                function swapSidePanel() {
                    let sp1 = document.getElementById('sp-player1');
                    let sp2 = document.getElementById('sp-player2');
                    let spc1 = document.getElementById('sp-clock1');
                    let spc2 = document.getElementById('sp-clock2');
                    if (!sp1 || !sp2) return;
                    let tmpText = sp1.textContent;
                    sp1.textContent = sp2.textContent;
                    sp2.textContent = tmpText;
                    let tmpTime = spc1.textContent;
                    spc1.textContent = spc2.textContent;
                    spc2.textContent = tmpTime;
                    // Also swap server-side names via existing swap endpoint
                    fetch('/swap_names', { method: 'POST' });
                }

                let currentPgnText = '';

                function copyPgn() {
                    if (!currentPgnText) { return; }
                    navigator.clipboard.writeText(currentPgnText).then(() => {
                        let btn = document.querySelector('.pgn-btn-copy');
                        if (btn) { btn.textContent = 'Copiado!'; setTimeout(() => { btn.innerHTML = '&#128203; Copiar'; }, 1500); }
                    }).catch(() => {});
                }

                function manualSavePgn() {
                    if (!currentPgnText) { return; }
                    fetch('/pgn_save_manual', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({pgn: currentPgnText})
                    }).then(r => r.json()).then(d => {
                        let btn = document.getElementById('pgn-save-btn');
                        if (btn) {
                            btn.classList.add('flash');
                            btn.textContent = 'Guardado!';
                            setTimeout(() => { btn.classList.remove('flash'); btn.innerHTML = '&#128190; Guardar'; }, 2000);
                        }
                        if (d.filename) {
                            let notice = document.getElementById('pgn-saved-notice');
                            if (notice) {
                                notice.innerHTML = '&#128196; Guardado: ' + d.filename;
                                notice.style.display = 'block';
                                notice.style.animation = 'none';
                                notice.offsetHeight;
                                notice.style.animation = '';
                                setTimeout(() => { notice.style.display = 'none'; }, 4000);
                            }
                        }
                    }).catch(() => {});
                }

                function pollPgn() {
                    fetch('/pgn_data').then(r => r.json()).then(data => {
                        let liveEl = document.getElementById('pgn-live');
                        let countEl = document.getElementById('pgn-count');
                        let titleEl = document.querySelector('#pgn-overlay .pgn-title');

                        let method = data.active_method || 'adb';
                        let pgnText = method === 'adb' ? data.pgn_adb : data.pgn_firebase;
                        let active = method === 'adb' ? data.game_active_adb : data.game_active_firebase;
                        let movesCount = method === 'adb' ? data.moves_count_adb : data.moves_count_firebase;

                        currentPgnText = pgnText || '';

                        if (titleEl) {
                            titleEl.textContent = 'PGN (' + method.toUpperCase() + ')';
                        }
                        if (liveEl) {
                            if (!pgnText || pgnText.trim() === '') {
                                liveEl.innerHTML = '<div class="pgn-row"><span class="move-num"></span><span class="move-empty"></span><span class="move-empty"></span></div><span style="color:#888">Esperando movimientos...</span>';
                            } else {
                                var tokens = pgnText.trim().split(/\\s+/);
                                var html = '<span style="display:flex;flex-direction:column;gap:0">';
                                var moveIdx = 0;
                                for (var t = 0; t < tokens.length; ) {
                                    if (/^\\d+\\.$/.test(tokens[t])) {
                                        var moveNum = tokens[t];
                                        var white = tokens[t + 1] || '';
                                        var black = tokens[t + 2] || '';
                                        if (/[a-hKQRBNP0O]/i.test(black) && !/^\\d+\\.$/.test(black)) {
                                            t += 3;
                                        } else {
                                            black = '';
                                            t += 2;
                                        }
                                        var wIdx = moveIdx;
                                        var bIdx = black ? moveIdx + 1 : -1;
                                        moveIdx += black ? 2 : 1;
                                         html += '<div class="pgn-row">';
                                         html += '<span class="move-num">' + moveNum + '</span>';
                                         if (is_control) {
                                             html += '<span class="move-white" data-move="' + (wIdx + 1) + '" onclick="goToMove(' + (wIdx + 1) + ')">' + white + '</span>';
                                             html += '<span class="move-black" data-move="' + (bIdx >= 0 ? bIdx + 1 : '') + '"' + (bIdx >= 0 ? ' onclick="goToMove(' + (bIdx + 1) + ')"' : '') + '>' + black + '</span>';
                                         } else {
                                             html += '<span class="move-white">' + white + '</span>';
                                             html += '<span class="move-black">' + black + '</span>';
                                         }
                                         html += '</div>';
                                    } else {
                                        t++;
                                    }
                                }
                                html += '</span>';
                                liveEl.innerHTML = html || '<div class="pgn-row"><span class="move-num"></span><span class="move-empty"></span><span class="move-empty"></span></div><span style="color:#888">Esperando movimientos...</span>';
                                updateNavLabel();
                                if (currentMoveIndex > 0 && !isReplaying) {
                                    highlightMoveInPgn(currentMoveIndex);
                                }
                            }
                        }
                        if (countEl) {
                            if (active) {
                                countEl.textContent = movesCount + ' movimientos';
                                countEl.style.color = '#4CAF50';
                            } else {
                                countEl.textContent = 'Esperando partida...';
                                countEl.style.color = '#888';
                            }
                        }

                        let btnAdb = document.getElementById('pgn-btn-adb');
                        let btnFb = document.getElementById('pgn-btn-firebase');
                        if (btnAdb) btnAdb.className = method === 'adb' ? 'active' : '';
                        if (btnFb) btnFb.className = method === 'firebase' ? 'active' : '';

                        var pgnChanged = (pgnText !== lastPgnTextProcessed);
                        if (pgnChanged) {
                            var newTokens = parseMoveTokens(pgnText);
                            moveTokens = newTokens;
                            lastPgnTextProcessed = pgnText;
                        }

                        if (is_control) {
                            if (!isReplaying && pgnChanged) {
                                window._suppressAlerts = false;
                                updateBoardFromPGN(pgnText);
                            }
                        } else {
                            if (!data.replay_mode) {
                                if (pgnChanged) {
                                    window._suppressAlerts = false;
                                    updateBoardFromPGN(pgnText);
                                }
                            } else {
                                if (data.replay_move_index !== undefined && data.replay_move_index !== currentMoveIndex) {
                                    goToMove(data.replay_move_index);
                                }
                            }
                        }
                    }).catch(() => {});
                }

                setInterval(pollPgn, 250);
                pollPgn();

                // Chess board canvas (overlay on video)
                let chessGame = null;
                try { chessGame = new Chess(); } catch(e) { console.error('chess.js failed to load:', e); }
                let boardCanvas = document.getElementById('chess-board');
                boardWrapper = document.getElementById('board-wrapper');
                let boardCtx = boardCanvas ? boardCanvas.getContext('2d') : null;
                let boardAnimId = null;
                let currentFEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
                let lastMoveFrom = null;
                let lastMoveTo = null;
                let pieceImages = {};

                // Chess.com Neo theme
                const LIGHT_SQ = '#F0D9B5';
                const DARK_SQ = '#B58863';
                const LAST_MOVE_COLOR = 'rgba(255, 255, 0, 0.41)';
                const PIECE_URL = 'https://images.chesscomfiles.com/chess-themes/pieces/neo/150/';

                // Preload chess.com Neo piece images
                function preloadPieces() {
                    const pieceKeys = ['wP','wR','wN','wB','wQ','wK','bP','bR','bN','bB','bQ','bK'];
                    const chessComNames = ['wp','wr','wn','wb','wq','wk','bp','br','bn','bb','bq','bk'];
                    pieceKeys.forEach((key, i) => {
                        const img = new Image();
                        img.crossOrigin = 'anonymous';
                        img.src = PIECE_URL + chessComNames[i] + '.png';
                        img.onerror = function() {
                            // Fallback to chessboardjs pieces
                            const fb = new Image();
                            fb.crossOrigin = 'anonymous';
                            fb.src = 'https://chessboardjs.com/img/chesspieces/wikipedia/' + key + '.png';
                            pieceImages[key] = fb;
                        };
                        pieceImages[key] = img;
                    });
                }
                preloadPieces();

                // === ALERTAS TABLERO: CONFIG ===
                let alertSettings = {
                    mate: true,
                    check: true,
                    illegal: true,
                    soundTarget: 'none'
                };
                function loadAlertSettings() {
                    try {
                        const s = localStorage.getItem('chess_alerts');
                        if (s) { const p = JSON.parse(s); Object.assign(alertSettings, p); }
                    } catch(e) {}
                    const cMate = document.getElementById('alert-mate');
                    const cCheck = document.getElementById('alert-check');
                    const cIllegal = document.getElementById('alert-illegal');
                    const sSound = document.getElementById('alert-sound-target');
                    if (cMate) cMate.checked = alertSettings.mate;
                    if (cCheck) cCheck.checked = alertSettings.check;
                    if (cIllegal) cIllegal.checked = alertSettings.illegal;
                    if (sSound) sSound.value = alertSettings.soundTarget;
                }
                function saveAlertSetting(key, val) {
                    alertSettings[key] = val;
                    try { localStorage.setItem('chess_alerts', JSON.stringify(alertSettings)); } catch(e) {}
                }
                loadAlertSettings();

                // === AUDIO ===
                let audioCtx = null;
                function getAudioCtx() {
                    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
                    return audioCtx;
                }
                function shouldPlaySound() {
                    if (alertSettings.soundTarget === 'none') return false;
                    if (alertSettings.soundTarget === 'both') return true;
                    if (alertSettings.soundTarget === 'admin' && is_control) return true;
                    if (alertSettings.soundTarget === 'spectator' && !is_control) return true;
                    return false;
                }
                function playMateSound() {
                    if (!shouldPlaySound()) return;
                    try {
                        const ctx = getAudioCtx();
                        if (ctx.state === 'suspended') ctx.resume();
                        const now = ctx.currentTime;
                        const o1 = ctx.createOscillator(), o2 = ctx.createOscillator();
                        const g = ctx.createGain();
                        o1.connect(g); o2.connect(g); g.connect(ctx.destination);
                        o1.type = 'sine';
                        o1.frequency.setValueAtTime(523.25, now);
                        o1.frequency.setValueAtTime(659.25, now + 0.25);
                        o1.frequency.setValueAtTime(783.99, now + 0.5);
                        o2.type = 'sine';
                        o2.frequency.setValueAtTime(261.63, now);
                        o2.frequency.setValueAtTime(329.63, now + 0.25);
                        o2.frequency.setValueAtTime(392.00, now + 0.5);
                        g.gain.setValueAtTime(0.12, now);
                        g.gain.exponentialRampToValueAtTime(0.001, now + 0.9);
                        o1.start(); o2.start(); o1.stop(now + 0.95); o2.stop(now + 0.95);
                    } catch(e) {}
                }
                function playIllegalSound() {
                    if (!shouldPlaySound()) return;
                    try {
                        const ctx = getAudioCtx();
                        if (ctx.state === 'suspended') ctx.resume();
                        const now = ctx.currentTime;
                        const o = ctx.createOscillator(), g = ctx.createGain();
                        o.connect(g); g.connect(ctx.destination);
                        o.type = 'triangle';
                        o.frequency.setValueAtTime(370, now);
                        o.frequency.setValueAtTime(523.25, now + 0.06);
                        g.gain.setValueAtTime(0.1, now);
                        g.gain.exponentialRampToValueAtTime(0.001, now + 0.2);
                        o.start(); o.stop(now + 0.25);
                    } catch(e) {}
                }
                function playCheckSound() {
                    if (!shouldPlaySound()) return;
                    try {
                        const ctx = getAudioCtx();
                        if (ctx.state === 'suspended') ctx.resume();
                        const now = ctx.currentTime;
                        const o = ctx.createOscillator(), g = ctx.createGain();
                        o.connect(g); g.connect(ctx.destination);
                        o.type = 'sine';
                        o.frequency.setValueAtTime(440, now);
                        o.frequency.setValueAtTime(659.25, now + 0.12);
                        g.gain.setValueAtTime(0.08, now);
                        g.gain.exponentialRampToValueAtTime(0.001, now + 0.35);
                        o.start(); o.stop(now + 0.4);
                    } catch(e) {}
                }

                // === MODAL JAQUE MATE ===
                function showMateModal(winnerName) {
                    if (!alertSettings.mate) return;
                    document.getElementById('mateWinner').textContent = winnerName + ' ganan';
                    document.getElementById('mateModal').style.display = 'flex';
                    playMateSound();
                }
                function closeMateModal() {
                    document.getElementById('mateModal').style.display = 'none';
                }
                window.closeMateModal = closeMateModal;

                // === TOAST MOVIMIENTO ILEGAL ===
                let illegalToastTimer = null;
                function showIllegalToast(san) {
                    if (!alertSettings.illegal) return;
                    const el = document.getElementById('illegalToast');
                    el.textContent = '\u26A0 Movimiento ilegal: ' + san;
                    el.style.display = 'block';
                    playIllegalSound();
                    if (illegalToastTimer) clearTimeout(illegalToastTimer);
                    illegalToastTimer = setTimeout(() => { el.style.display = 'none'; }, 3500);
                }

                // === REY EN JAQUE: RESALTADO EN CANVAS ===
                let kingCheckSquare = null;
                let kingCheckTimestamp = 0;
                function highlightKingCheck(color) {
                    if (!alertSettings.check) { kingCheckSquare = null; return; }
                    if (!chessGame) return;
                    const fen = chessGame.fen().split(' ')[0];
                    const rows = fen.split('/');
                    const kingChar = color === 'w' ? 'K' : 'k';
                    for (let r = 0; r < 8; r++) {
                        let f = 0;
                        for (const ch of rows[r]) {
                            if (ch >= '1' && ch <= '8') { f += parseInt(ch); continue; }
                            if (ch === kingChar) {
                                kingCheckSquare = String.fromCharCode(97 + f) + (8 - r);
                                kingCheckTimestamp = Date.now();
                                return;
                            }
                            f++;
                        }
                    }
                }
                function clearKingCheck() { kingCheckSquare = null; }

                // === DETECTAR ESTADO DESPUÉS DE MOVER ===
                function detectGameState(suppressIllegalToast) {
                    if (!chessGame) return;
                    var alertsSuppressed = window._suppressAlerts || false;
                    if (chessGame.in_checkmate()) {
                        const winner = chessGame.turn() === 'w' ? 'Negras' : 'Blancas';
                        if (!alertsSuppressed) showMateModal(winner);
                        clearKingCheck();
                    } else if (chessGame.in_check()) {
                        if (!alertsSuppressed) {
                            highlightKingCheck(chessGame.turn());
                            playCheckSound();
                        } else {
                            clearKingCheck();
                        }
                    } else {
                        clearKingCheck();
                    }
                }

                let boardOrientation = 'white';
                try {
                    const saved = localStorage.getItem('boardOrientation');
                    if (saved === 'black' || saved === 'white') boardOrientation = saved;
                } catch(e) {}

                function toggleBoardOrientation() {
                    boardOrientation = boardOrientation === 'white' ? 'black' : 'white';
                    try { localStorage.setItem('boardOrientation', boardOrientation); } catch(e) {}
                    renderChessBoard();
                    const btn = document.getElementById('flip-board-btn');
                    if (btn) btn.textContent = boardOrientation === 'white' ? '♔ Blancas abajo' : '♚ Negras abajo';
                }

                // Render chessboard on canvas
                function renderChessBoard() {
                    try {
                        if (!boardCanvas || !boardCtx) {
                            // Try to recover canvas reference
                            boardCanvas = document.getElementById('board-canvas');
                            boardCtx = boardCanvas ? boardCanvas.getContext('2d') : null;
                            if (!boardCanvas || !boardCtx) { console.warn('Board canvas not ready'); return; }
                        }
                        const size = boardCanvas.clientWidth;
                        if (size === 0) { setTimeout(renderChessBoard, 100); return; }
                        const dpr = window.devicePixelRatio || 1;
                        const canvasSize = Math.max(200, size);
                        boardCanvas.width = canvasSize * dpr;
                        boardCanvas.height = canvasSize * dpr;
                        const ctx = boardCtx;
                        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
                        const sq = canvasSize / 8;
                        const isFlipped = boardOrientation === 'black';
                        const theme = BOARD_THEMES[currentBoardTheme] || BOARD_THEMES.classic;

                    // Draw squares
                    for (let r = 0; r < 8; r++) {
                        for (let f = 0; f < 8; f++) {
                            const drawR = isFlipped ? (7 - r) : r;
                            const drawF = isFlipped ? (7 - f) : f;
                            const isLight = (r + f) % 2 === 0;
                            ctx.fillStyle = isLight ? theme.light : theme.dark;
                            const x = drawF * sq;
                            const y = drawR * sq;
                            ctx.fillRect(x, y, sq, sq);
                            const coord = String.fromCharCode(97 + f) + (8 - r);
                            if (coord === lastMoveFrom || coord === lastMoveTo) {
                                ctx.fillStyle = LAST_MOVE_COLOR;
                                ctx.fillRect(x, y, sq, sq);
                            }
                        }
                    }

                    // Coordinates
                    ctx.font = `${Math.max(8, sq * 0.13)}px sans-serif`;
                    ctx.fillStyle = '#64748b';
                    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                    for (let i = 0; i < 8; i++) {
                        const fi = isFlipped ? (7 - i) : i;
                        ctx.fillText(String.fromCharCode(97 + fi), (i + 0.5) * sq, canvasSize - sq * 0.1);
                        const ri = isFlipped ? (i + 1) : (8 - i);
                        ctx.fillText('' + ri, sq * 0.1, (i + 0.5) * sq);
                    }

                    // Draw pieces
                    const fen = currentFEN.split(' ')[0];
                    const fenRows = fen.split('/');
                    const pieceMap = {'k':'bK','q':'bQ','r':'bR','b':'bB','n':'bN','p':'bP',
                                      'K':'wK','Q':'wQ','R':'wR','B':'wB','N':'wN','P':'wP'};
                    fenRows.forEach((row, r) => {
                        let f = 0;
                        for (const ch of row) {
                            if (ch >= '1' && ch <= '8') { f += parseInt(ch); continue; }
                            const key = pieceMap[ch];
                            const img = pieceImages[key];
                            const drawR = isFlipped ? (7 - r) : r;
                            const drawF = isFlipped ? (7 - f) : f;
                            const x = drawF * sq, y = drawR * sq;
                            const coord = String.fromCharCode(97 + f) + (8 - r);

                            // Rey en jaque: dibujar resaltado rojo debajo
                            if (kingCheckSquare && coord === kingCheckSquare) {
                                const pulse = Math.sin(Date.now() / 250) * 3 + 3;
                                ctx.save();
                                ctx.fillStyle = 'rgba(233, 69, 96, 0.6)';
                                ctx.shadowColor = '#e94560';
                                ctx.shadowBlur = 15 + pulse;
                                ctx.beginPath();
                                ctx.arc(x + sq/2, y + sq/2, sq/2 - 2, 0, Math.PI * 2);
                                ctx.fill();
                                ctx.restore();
                            }

                            if (img && img.complete && img.naturalWidth > 0) {
                                ctx.drawImage(img, x, y, sq, sq);
                            } else {
                                const unicode = {'K':'\u2654','Q':'\u2655','R':'\u2656','B':'\u2657','N':'\u2658','P':'\u2659',
                                                  'k':'\u265A','q':'\u265B','r':'\u265C','b':'\u265D','n':'\u265E','p':'\u265F'};
                                ctx.font = `${sq * 0.7}px 'Segoe UI Symbol', sans-serif`;
                                ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                                ctx.fillStyle = 'white';
                                ctx.fillText(unicode[ch] || '', (drawF + 0.5) * sq, (drawR + 0.5) * sq);
                            }
                            f++;
                        }
                    });

                    // Animar resaltado rey en jaque (re-render continuo)
                    if (kingCheckSquare) {
                        boardAnimId = requestAnimationFrame(() => renderChessBoard());
                    } else {
                        // Re-render if pieces still loading
                        boardAnimId = requestAnimationFrame(() => {
                            let allLoaded = true;
                            for (const key in pieceMap) {
                                const img = pieceImages[pieceMap[key]];
                                if (img && !img.complete) { allLoaded = false; break; }
                            }
                            if (!allLoaded) renderChessBoard();
                        });
                    }
                } catch (e) {
                    console.warn('Board render error, will retry:', e);
                    setTimeout(renderChessBoard, 500);
                }}

                // Move history for click navigation
                let moveTokens = [];
                let currentMoveIndex = -1;
                let isReplaying = false;
                let lastPgnTextProcessed = '';

                function normalizeTok(t) { return t.replace(/^0-0$/i, 'O-O').replace(/^0-0-0$/i, 'O-O-O'); }

                function parseMoveTokens(pgnText) {
                    if (!pgnText || pgnText.trim() === '') return [];
                    var cleanPgn = pgnText.replace(/\\{[^}]*\\}/g, '').replace(/\\([^)]*\\)/g, '').replace(/\\d+\\.\\.\\./g, '').replace(/;.*$/gm, '');
                    var tokens = cleanPgn.trim().split(/\\s+/);
                    var result = [];
                    for (var i = 0; i < tokens.length; i++) {
                        var tok = tokens[i];
                        if (!tok) continue;
                        if (/^\\d+\\.+$/.test(tok)) continue;
                        if (/^(1-0|0-1|1\\/2-1\\/2|\\*)$/.test(tok)) continue;
                        result.push(normalizeTok(tok));
                    }
                    return result;
                }

                function replayMoves(game, tokens, upTo, showIllegal) {
                    game.reset();
                    var lastF = null, lastT = null, failed = 0;
                    for (var m = 0; m < upTo; m++) {
                        try {
                            var move = game.move(tokens[m], { sloppy: true });
                            if (move) { lastF = move.from; lastT = move.to; }
                            else { failed++; if (showIllegal) showIllegalToast(tokens[m]); }
                        } catch(e) { failed++; if (showIllegal) showIllegalToast(tokens[m]); }
                    }
                    return { from: lastF, to: lastT, failed: failed };
                }

                function updateBoardFromPGN(pgnText, stopAtMove) {
                    try {
                        if (!chessGame) {
                            currentFEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
                            renderChessBoard();
                            return;
                        }
                        if (!pgnText || pgnText.trim() === '') {
                            currentFEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
                            moveTokens = [];
                            currentMoveIndex = 0;
                            lastMoveFrom = null; lastMoveTo = null;
                            renderChessBoard();
                            return;
                        }
                        var newTokens = parseMoveTokens(pgnText);
                        var pgnChanged = (pgnText !== lastPgnTextProcessed);
                        if (pgnChanged) {
                            moveTokens = newTokens;
                            lastPgnTextProcessed = pgnText;
                        }
                        var limit = (stopAtMove !== undefined && stopAtMove >= 0) ? Math.min(stopAtMove, moveTokens.length) : moveTokens.length;
                        if (pgnChanged || currentMoveIndex !== limit) {
                            // Incremental update: if we're just adding moves forward, don't replay from scratch
                            if (pgnChanged && limit > currentMoveIndex && currentMoveIndex > 0) {
                                // Check if previous moves still match (incremental path)
                                var prevFen = chessGame.fen();
                                var canIncrement = false;
                                try {
                                    var testGame = new Chess();
                                    var testRes = replayMoves(testGame, moveTokens, currentMoveIndex, false);
                                    if (testGame.fen() === prevFen) canIncrement = true;
                                } catch(e) {}
                                if (canIncrement) {
                                    var res = replayMoves(chessGame, moveTokens, limit, false);
                                    lastMoveFrom = res.from; lastMoveTo = res.to;
                                    currentMoveIndex = limit;
                                    currentFEN = chessGame.fen();
                                    renderChessBoard();
                                    detectGameState();
                                    return;
                                }
                            }
                            // Full replay fallback
                            var res = replayMoves(chessGame, moveTokens, limit, false);
                            lastMoveFrom = res.from; lastMoveTo = res.to;
                            currentMoveIndex = limit;
                            currentFEN = chessGame.fen();
                            renderChessBoard();
                            detectGameState();
                        }
                    } catch(e) { console.error('PGN parse error:', e); }
                }

                function goToMove(idx) {
                    if (idx < 0 || idx > moveTokens.length) return;
                    try {
                        if (idx < currentMoveIndex) {
                            var res = replayMoves(chessGame, moveTokens, idx, true);
                            lastMoveFrom = res.from; lastMoveTo = res.to;
                        } else if (idx > currentMoveIndex) {
                            for (var m = currentMoveIndex; m < idx; m++) {
                                try {
                                    var move = chessGame.move(moveTokens[m], { sloppy: true });
                                    if (move) { lastMoveFrom = move.from; lastMoveTo = move.to; }
                                } catch(e) {}
                            }
                        } else {
                            return;
                        }
                        currentMoveIndex = idx;
                        currentFEN = chessGame.fen();
                        renderChessBoard();
                        detectGameState();
                        highlightMoveInPgn(idx);
                        updateNavLabel();
                        syncReplayToServer();
                    } catch(e) {}
                }
                window.goToMove = goToMove;

                function goToFirst() {
                    if (!moveTokens.length) return;
                    chessGame.reset();
                    lastMoveFrom = null; lastMoveTo = null;
                    currentMoveIndex = 0;
                    currentFEN = chessGame.fen();
                    renderChessBoard();
                    detectGameState();
                    highlightMoveInPgn(0);
                    updateNavLabel();
                    syncReplayToServer();
                }
                window.goToFirst = goToFirst;

                function goToLast() {
                    if (!moveTokens.length) return;
                    var res = replayMoves(chessGame, moveTokens, moveTokens.length, true);
                    lastMoveFrom = res.from; lastMoveTo = res.to;
                    currentMoveIndex = moveTokens.length;
                    currentFEN = chessGame.fen();
                    renderChessBoard();
                    detectGameState();
                    highlightMoveInPgn(moveTokens.length);
                    updateNavLabel();
                    syncReplayToServer();
                }
                window.goToLast = goToLast;

                function goToPrev() {
                    if (!moveTokens.length || currentMoveIndex <= 0) return;
                    goToMove(currentMoveIndex - 1);
                }
                window.goToPrev = goToPrev;

                function goToNext() {
                    if (!moveTokens.length || currentMoveIndex >= moveTokens.length) return;
                    goToMove(currentMoveIndex + 1);
                }
                window.goToNext = goToNext;

                function updateNavLabel() {
                    var label = document.getElementById('pgn-nav-label');
                    if (label) {
                        label.textContent = currentMoveIndex + '/' + moveTokens.length;
                    }
                }
                window.updateNavLabel = updateNavLabel;

                function syncReplayToServer() {
                    if (!is_control) return;
                    var isAtEnd = (currentMoveIndex >= moveTokens.length);
                    fetch('/set_replay_position', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ replay_mode: !isAtEnd, move_index: currentMoveIndex })
                    }).catch(() => {});
                }
                window.syncReplayToServer = syncReplayToServer;

                function highlightMoveInPgn(idx) {
                    document.querySelectorAll('#pgn-live .pgn-row').forEach(function(row) {
                        row.style.background = '';
                        row.style.borderLeft = '';
                    });
                    var spans = document.querySelectorAll('#pgn-live span[data-move]');
                    spans.forEach(function(span) {
                        var dm = parseInt(span.getAttribute('data-move'));
                        if (dm === idx) {
                            span.style.background = 'rgba(233,69,96,0.3)';
                            span.style.borderLeft = '3px solid #e94560';
                            span.style.paddingLeft = '2px';
                            var row = span.closest('.pgn-row');
                            if (row) { row.style.background = 'rgba(233,69,96,0.12)'; }
                        } else {
                            span.style.background = '';
                            span.style.borderLeft = '';
                            span.style.paddingLeft = '';
                        }
                    });
                }

                function resizeBoard(factor) {
                    var bw = document.getElementById('board-wrapper');
                    if (!bw) return;
                    var curW = parseFloat(bw.style.width) || bw.offsetWidth;
                    var curH = parseFloat(bw.style.height) || bw.offsetHeight;
                    var newW = Math.max(200, Math.min(window.innerWidth * 0.9, curW * factor));
                    var newH = Math.max(200, Math.min(window.innerHeight * 0.9, curH * factor));
                    bw.style.width = newW + 'px';
                    bw.style.height = newH + 'px';
                    boardCustomSize = true;
                    if (boardCanvas) { renderChessBoard(); }
                }
                window.resizeBoard = resizeBoard;

                // Replay
                let replayTimer = null;
                function replayGame() {
                    if (!moveTokens.length) return;
                    window._suppressAlerts = true;
                    isReplaying = true;
                    var btn = document.getElementById('pgn-replay-btn');
                    var sBtn = document.getElementById('pgn-stop-btn');
                    if (btn) btn.style.display = 'none';
                    if (sBtn) sBtn.style.display = '';
                    currentMoveIndex = 0;
                    chessGame.reset();
                    lastMoveFrom = null; lastMoveTo = null;
                    currentFEN = chessGame.fen();
                    renderChessBoard();
                    highlightMoveInPgn(0);
                    updateNavLabel();
                    syncReplayToServer();
                    var step = 0;
                    var totalMoves = moveTokens.length;
                    var delay = totalMoves > 30 ? 600 : (totalMoves > 15 ? 800 : 1000);
                    replayTimer = setInterval(function() {
                        if (step >= totalMoves) {
                            stopReplay();
                            return;
                        }
                        try {
                            var move = chessGame.move(moveTokens[step], { sloppy: true });
                            if (move) { lastMoveFrom = move.from; lastMoveTo = move.to; }
                        } catch(e) {}
                        step++;
                        currentMoveIndex = step;
                        currentFEN = chessGame.fen();
                        renderChessBoard();
                        detectGameState();
                        highlightMoveInPgn(step);
                        updateNavLabel();
                        syncReplayToServer();
                        var liveEl = document.getElementById('pgn-live');
                        if (liveEl) {
                            var lastRow = liveEl.querySelector('.pgn-row:last-child');
                            if (lastRow) lastRow.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                        }
                    }, delay);
                }
                function stopReplay() {
                    if (replayTimer) { clearInterval(replayTimer); replayTimer = null; }
                    isReplaying = false;
                    window._suppressAlerts = false;
                    var btn = document.getElementById('pgn-replay-btn');
                    var sBtn = document.getElementById('pgn-stop-btn');
                    if (btn) btn.style.display = '';
                    if (sBtn) sBtn.style.display = 'none';
                    highlightMoveInPgn(currentMoveIndex);
                    updateNavLabel();
                    syncReplayToServer();
                }
                function swapNames() {
                    fetch('/swap_names', { method: 'POST' }).then(r => r.json()).then(d => {
                        if (d.status === 'ok') {
                            var p1 = document.getElementById('player1');
                            var p2 = document.getElementById('player2');
                            var c1 = document.getElementById('clock1');
                            var c2 = document.getElementById('clock2');
                            if (p1 && p2) { var tmp = p1.innerText; p1.innerText = p2.innerText; p2.innerText = tmp; }
                            if (c1 && c2) { var tmp2 = c1.innerText; c1.innerText = c2.innerText; c2.innerText = tmp2; }
                        }
                    });
                }

                // Buffer polling - fast detection for new moves
                let lastBufferMoveCount = 0;
                function pollPgnBuffer() {
                    fetch('/pgn_buffer').then(r => r.json()).then(data => {
                        if (data.moves && data.moves.length > 0 && data.moves.length !== lastBufferMoveCount) {
                            lastBufferMoveCount = data.moves.length;
                            pollPgn();
                        }
                    }).catch(() => {});
                }
                setInterval(pollPgnBuffer, 250);

                // === ALERTAS: EVENT LISTENERS ===
                const alertMateEl = document.getElementById('alert-mate');
                const alertCheckEl = document.getElementById('alert-check');
                const alertIllegalEl = document.getElementById('alert-illegal');
                const alertSoundEl = document.getElementById('alert-sound-target');
                function syncAlertToServer() {
                    fetch('/set_alert_settings', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify(alertSettings)
                    }).catch(() => {});
                }
                if (alertMateEl) alertMateEl.addEventListener('change', function() { saveAlertSetting('mate', this.checked); syncAlertToServer(); });
                if (alertCheckEl) alertCheckEl.addEventListener('change', function() { saveAlertSetting('check', this.checked); if (!this.checked) clearKingCheck(); syncAlertToServer(); });
                if (alertIllegalEl) alertIllegalEl.addEventListener('change', function() { saveAlertSetting('illegal', this.checked); syncAlertToServer(); });
                if (alertSoundEl) alertSoundEl.addEventListener('change', function() { saveAlertSetting('soundTarget', this.value); syncAlertToServer(); });

                 // Make board-wrapper draggable and resizable (control only)
                 if (is_control) {
                     dragElement(document.getElementById("player1"), "player1");
                     initResizeHandles(document.getElementById("player1"), "player1");
                      dragElement(document.getElementById("player2"), "player2");
                      initResizeHandles(document.getElementById("player2"), "player2");
                      if (document.getElementById("clock1")) {
                          dragElement(document.getElementById("clock1"), "clock1");
                          initResizeHandles(document.getElementById("clock1"), "clock1");
                      }
                      if (document.getElementById("clock2")) {
                          dragElement(document.getElementById("clock2"), "clock2");
                          initResizeHandles(document.getElementById("clock2"), "clock2");
                      }

                     dragElement(document.getElementById("board-wrapper"), "board-wrapper");
                     initResizeHandles(document.getElementById("board-wrapper"), "board-wrapper");

                      dragElement(document.getElementById("pgn-overlay"), "pgn-overlay");
                      // Resize handles for PGN overlay are always needed (both control and spectator)
                      initResizeHandles(document.getElementById("pgn-overlay"), "pgn-overlay");
                      // Add resize for video element (both control and spectator)
                      dragElement(document.getElementById("video"), "video");
                      initResizeHandles(document.getElementById("video"), "video");
                   } else {
                   // Spectator mode: enable resize handles for PGN overlay and video
                   initResizeHandles(document.getElementById("pgn-overlay"), "pgn-overlay");
                   initResizeHandles(document.getElementById("video"), "video");
                  }

                // Make side panel elements individually draggable
                function makeSideDraggable(el) {
                    if (!el) return;
                    el.onmousedown = function(e) {
                        e.preventDefault();
                        let startX = e.clientX;
                        let startY = e.clientY;
                        let origLeft = el.offsetLeft;
                        let origTop = el.offsetTop;

                        function onMove(ev) {
                            el.style.position = 'relative';
                            el.style.left = (origLeft + ev.clientX - startX) + 'px';
                            el.style.top = (origTop + ev.clientY - startY) + 'px';
                        }
                        function onUp() {
                            document.onmousemove = null;
                            document.onmouseup = null;
                        }
                        document.onmousemove = onMove;
                        document.onmouseup = onUp;
                    };
                }
                if (is_control) {
                    ['sp-player1','sp-player2','sp-clock1','sp-clock2'].forEach(id => {
                        makeSideDraggable(document.getElementById(id));
                    });
                }

// Initial board render (starting position)
                setTimeout(function() {
                    updateBoardFromPGN('');
                    applyDisplayMode({% if is_control %}{{ display_mode|tojson }}{% else %}"video"{% endif %});
                    applyBoardBg();
                }, 100);

        // SAFETY NET: ensure critical listeners are always registered
        document.addEventListener('DOMContentLoaded', function() {
            var st = document.getElementById('settings-toggle');
            if (st && !st._listenerAttached) {
                st.addEventListener('click', function() {
                    var p = document.getElementById('settings-panel');
                    if (p) p.classList.toggle('open');
                });
                st._listenerAttached = true;
            }
        });
        // Also run immediately in case DOMContentLoaded already fired
        (function() {
            var st = document.getElementById('settings-toggle');
            if (st && !st._listenerAttached) {
                st.addEventListener('click', function() {
                    var p = document.getElementById('settings-panel');
                    if (p) p.classList.toggle('open');
                });
                st._listenerAttached = true;
            }
        })();
        </script>
        <!-- Modal Jaque Mate -->
        <div id="mateModal">
          <div class="mate-card">
            <h2>\u2654 Jaque Mate</h2>
            <p id="mateWinner">Blancas ganan</p>
            <button class="mate-close" onclick="closeMateModal()">&times; Cerrar</button>
          </div>
        </div>
        <!-- Toast Movimiento Ilegal -->
        <div id="illegalToast"></div>
      </body>
    </html>
"""

# ============================================================
# FLASK ROUTES
# ============================================================
@app.route('/clock_update', methods=['POST'])
def clock_update():
    global clock_top_time, clock_bottom_time, clock_active, game_time_minutes
    data = request.json
    if not data:
        return Response(json.dumps({'status': 'ok'}), mimetype='application/json')
    with clock_lock:
        if 'p1' in data:
            clock_top_time = data['p1']
        if 'p2' in data:
            clock_bottom_time = data['p2']
        if 'active' in data:
            clock_active = data['active']
        if 'total' in data:
            try:
                parts = data['total'].split(':')
                game_time_minutes = max(1, int(parts[0]))
            except Exception:
                pass
    # Si hay una transmision B3 activa, los relojes se reenvian a los
    # espectadores (el canal es aparte de la partida).
    try:
        b3_publish_clock()
    except Exception:
        pass
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/set_alert_settings', methods=['POST'])
def set_alert_settings():
    global alert_settings
    data = request.json
    if data:
        for k in ('mate', 'check', 'illegal', 'soundTarget'):
            if k in data:
                alert_settings[k] = data[k]
    return Response(json.dumps({'status': 'ok', 'settings': alert_settings}), mimetype='application/json')


@app.route('/get_alert_settings')
def get_alert_settings():
    return Response(json.dumps(alert_settings), mimetype='application/json')


@app.route('/set_name_preset', methods=['POST'])
def set_name_preset():
    global name_preset_idx
    data = request.json
    name_preset_idx = data.get('preset', 3)
    print(f"[PRESET] Nombre preset cambiado a {name_preset_idx}")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/set_game_time', methods=['POST'])
def set_game_time():
    global game_time_minutes
    data = request.json
    game_time_minutes = data.get('minutes', 10)
    print(f"[GAME] Tiempo de partida: {game_time_minutes} min")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/toggle_clocks', methods=['POST'])
def toggle_clocks():
    global clocks_visible
    clocks_visible = not clocks_visible
    print(f"[CLOCKS] Visibles: {clocks_visible}")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok', 'visible': clocks_visible}), mimetype='application/json')


@app.route('/')
def index():
    config = get_all()
    return render_template_string(get_html_template(),
        p1=player_top_name, p2=player_bottom_name,
        clock_top=clock_top_time, clock_bottom=clock_bottom_time,
        is_control=False, font_size=font_size, clock_font_size=clock_font_size,
        pgn_font_size=pgn_font_size,
        has_clock=bool(ADB_SERIAL_MOVIL2),
        name_preset_idx=name_preset_idx, game_time_minutes=game_time_minutes,
        display_mode=display_mode, board_theme=board_theme,
        firebase_active=transmitir_firebase,
        pgn_adb_speed=pgn_adb_speed,
        config=config,
        b3_enabled=b3_enabled,
        clocks_visible=clocks_visible)

@app.route('/control')
def control():
    config = get_all()
    return render_template_string(get_html_template(),
        p1=player_top_name, p2=player_bottom_name,
        clock_top=clock_top_time, clock_bottom=clock_bottom_time,
        is_control=True, font_size=font_size, clock_font_size=clock_font_size,
        pgn_font_size=pgn_font_size,
        has_clock=bool(ADB_SERIAL_MOVIL2),
        name_preset_idx=name_preset_idx, game_time_minutes=game_time_minutes,
        display_mode=display_mode, board_theme=board_theme,
        firebase_active=transmitir_firebase,
        pgn_adb_speed=pgn_adb_speed,
        config=config,
        b3_enabled=b3_enabled,
        clocks_visible=clocks_visible)


@app.route('/get_data')
def get_data():
    with pgn_lock:
        moves_adb = list(pgn_moves_adb)
    pgn_adb = format_pgn_from_pairs(moves_adb) if moves_adb else ""
    return Response(json.dumps({
        'top_name': player_top_name,
        'bottom_name': player_bottom_name,
        'white': player_top_name,
        'black': player_bottom_name,
        'pos_top': pos_top,
        'pos_bottom': pos_bottom,
        'font_size': font_size,
        'clock_top': clock_top_time,
        'clock_bottom': clock_bottom_time,
        'clock_white': clock_top_time,
        'clock_black': clock_bottom_time,
        'active_clock': clock_active,
        'pos_clock_top': pos_clock_top,
        'pos_clock_bottom': pos_clock_bottom,
        'pos_pgn': pos_pgn,
        'pgn_width': pgn_width,
        'pgn_height': pgn_height,
        'pos_board': pos_board,
        'pos_video': pos_video,
        'video_width': video_width,
        'video_height': video_height,
        'clock_font_size': clock_font_size,
        'font_sizes': {
            'player1': font_size,
            'player2': font_size,
            'clock1': clock_font_size,
            'clock2': clock_font_size,
            'pgn-overlay': pgn_font_size,
        },
        'clock_active': clock_active,
        'name_preset_idx': name_preset_idx,
        'game_time_minutes': game_time_minutes,
        'clocks_visible': clocks_visible,
        'display_mode': display_mode,
        'board_theme': board_theme,
        'pgn': pgn_adb,
        'replay_mode': replay_mode,
        'replay_move_index': replay_move_index,
        'alert_settings': alert_settings,
        'board_bg_enabled': board_bg_enabled,
        'board_bg_image': board_bg_image,
        'capture_method': pgn_adb_speed,
        'tesseract_ok': TESSERACT_OK,
    }), mimetype='application/json')


@app.route('/update_pos', methods=['POST'])
def update_pos():
    global pos_top, pos_bottom, pos_clock_top, pos_clock_bottom, pos_pgn, pos_board
    data = request.json
    elem = data.get('element', '')
    new_pos = {'top': data.get('top'), 'left': data.get('left')}
    if elem == 'player1':
        pos_top = new_pos
    elif elem == 'player2':
        pos_bottom = new_pos
    elif elem == 'clock1':
        pos_clock_top = new_pos
    elif elem == 'clock2':
        pos_clock_bottom = new_pos
    elif elem == 'pgn-overlay':
        pos_pgn = new_pos
        # Update width/height if provided
        global pgn_width, pgn_height
        if 'width' in data:
            pgn_width = data.get('width')
        if 'height' in data:
            pgn_height = data.get('height')
    elif elem == 'video':
        # Update video position and size
        global pos_video, video_width, video_height
        pos_video = new_pos
        if 'width' in data:
            video_width = data.get('width')
        if 'height' in data:
            video_height = data.get('height')
    elif elem == 'board-wrapper':
        pos_board = new_pos
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/swap_names', methods=['POST'])
def swap_names():
    global player_top_name, player_bottom_name
    global pos_top, pos_bottom, pos_clock_top, pos_clock_bottom
    global clock_top_time, clock_bottom_time

    player_top_name, player_bottom_name = player_bottom_name, player_top_name
    pos_top, pos_bottom = pos_bottom, pos_top
    clock_top_time, clock_bottom_time = clock_bottom_time, clock_top_time
    pos_clock_top, pos_clock_bottom = pos_clock_bottom, pos_clock_top

    print(f"[SWAP] Intercambiado: '{player_top_name}' arriba, '{player_bottom_name}' abajo")
    sys.stdout.flush()

    return Response(json.dumps({
        'status': 'ok',
        'pos_top': pos_top,
        'pos_bottom': pos_bottom,
        'pos_clock_top': pos_clock_top,
        'pos_clock_bottom': pos_clock_bottom,
    }), mimetype='application/json')


@app.route('/set_font_size', methods=['POST'])
def set_font_size():
    global font_size, clock_font_size, pgn_font_size
    data = request.json
    elem = data.get('element', 'player1')
    delta = data.get('delta', 2)
    absolute = data.get('absolute', None)
    if absolute is not None:
        new_size = max(8, min(120, int(absolute)))
    else:
        if elem in ('player1', 'player2'):
            font_size = max(12, min(120, font_size + delta))
            new_size = font_size
        elif elem == 'pgn-overlay':
            pgn_font_size = max(8, min(60, pgn_font_size + delta))
            new_size = pgn_font_size
        else:
            clock_font_size = max(12, min(120, clock_font_size + delta))
            new_size = clock_font_size
    return Response(json.dumps({'status': 'ok', 'font_size': new_size}), mimetype='application/json')


@app.route('/update_names', methods=['POST'])
def update_names():
    global player_top_name, player_bottom_name
    data = request.json
    if 'top' in data:
        player_top_name = data['top']
    if 'bottom' in data:
        player_bottom_name = data['bottom']
    print(f"[NAMES] Actualizados: '{player_top_name}' / '{player_bottom_name}'")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/pgn_data')
def pgn_data():
    with pgn_lock:
        moves_adb = list(pgn_moves_adb)
        moves_firebase = list(pgn_moves_firebase)
    pgn_adb = format_pgn_from_pairs(moves_adb) if moves_adb else ""
    pgn_fb = format_pgn_from_pairs(moves_firebase) if moves_firebase else ""
    return Response(json.dumps({
        'pgn_adb': pgn_adb,
        'pgn_firebase': pgn_fb,
        'active_method': 'adb',
        'game_active_adb': pgn_game_active_adb,
        'game_active_firebase': pgn_game_active_firebase,
        'game_index': pgn_game_index,
        'moves_count_adb': len(moves_adb),
        'moves_count_firebase': len(moves_firebase),
        'firebase_data': firebase_game_data if firebase_game_data else None,
        'replay_mode': replay_mode,
        'replay_move_index': replay_move_index,
    }), mimetype='application/json')


@app.route('/pgn_buffer')
def pgn_buffer():
    """Devuelve los movimientos recientes del buffer thread-safe para polling fluido"""
    moves = []
    try:
        # Extraer hasta 50 movimientos del buffer sin bloquear
        for _ in range(min(50, pgn_move_buffer.qsize())):
            try:
                moves.append(pgn_move_buffer.get_nowait())
            except queue.Empty:
                break
    except Exception:
        pass
    return Response(json.dumps({
        'moves': moves,
        'buffer_size': pgn_move_buffer.qsize()
    }), mimetype='application/json')


@app.route('/pgn_set_method', methods=['POST'])
def pgn_set_method():
    global pgn_capture_method
    data = request.json
    method = data.get('method', 'adb')
    if method in ('adb', 'firebase'):
        pgn_capture_method = method
        print(f"[PGN] Metodo cambiado a: {method}")
        sys.stdout.flush()
    return Response(json.dumps({'status': 'ok', 'method': pgn_capture_method}), mimetype='application/json')


@app.route('/pgn_history')
def pgn_history():
    files = []
    if os.path.exists(HISTORIAL_DIR):
        for f in sorted(os.listdir(HISTORIAL_DIR)):
            if f.endswith('.pgn'):
                fp = os.path.join(HISTORIAL_DIR, f)
                size = os.path.getsize(fp)
                files.append({'name': f, 'size': size})
    return Response(json.dumps(files), mimetype='application/json')


@app.route('/pgn_file/<filename>')
def pgn_file(filename):
    safe = re.sub(r'[^\w\-_\.]', '', filename)
    fp = os.path.join(HISTORIAL_DIR, safe)
    if os.path.exists(fp):
        content = open(fp, 'r', encoding='utf-8').read()
        return Response(content, mimetype='text/plain')
    return Response(json.dumps({'error': 'not found'}), status=404, mimetype='application/json')


@app.route('/pgn_save_manual', methods=['POST'])
def pgn_save_manual():
    global pgn_game_index
    data = request.json
    pgn_text = data.get('pgn', '').strip()
    if not pgn_text:
        return Response(json.dumps({'status': 'error', 'msg': 'PGN vacio'}), mimetype='application/json')
    with pgn_lock:
        pgn_game_index += 1
        idx = pgn_game_index
    filename = save_pgn_file(pgn_text, player_top_name, player_bottom_name, idx, "*")
    print(f"[PGN] Guardado manual: {filename}")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok', 'filename': filename}), mimetype='application/json')


# Función para enviar PGN a Firebase (usa REST API)
def push_pgn_to_firebase(pgn_text, game_id=None):
    """Envía el PGN a Firebase via REST API si la transmisión está activa.
    Usa un game_id incremental para la partida terminada."""
    global transmitir_firebase, firebase_game_counter
    if not transmitir_firebase:
        return
    # Si se proporciona game_id, se usa ese (para partidas finalizadas)
    # Si no, usar el counter incrementado
    if game_id is None:
        firebase_game_counter += 1
        game_id = firebase_game_counter
    url = f"https://chesstransmitter-default-rtdb.firebaseio.com/games/{game_id}.json"
    data = {
        "pgn": pgn_text,
        "white": player_top_name,
        "black": player_bottom_name,
        "clock_white": clock_top_time,
        "clock_black": clock_bottom_time,
        "active_clock": clock_active,
        "game_time_minutes": game_time_minutes,
        "status": "active",
        "updated_at": int(time.time())
    }
    try:
        r = requests.put(url, json=data, timeout=5)
        if r.status_code == 200:
            print("[OK] PGN enviado a Firebase: " + pgn_text[:50] + "...")
        else:
            print("[ERROR] Firebase HTTP " + str(r.status_code) + ": " + r.text)
    except Exception as e:
        print("[ERROR] Error al enviar PGN a Firebase: " + str(e))


def firebase_realtime_loop():
    """Envía datos en tiempo real a Firebase: nombres, relojes, PGN y estado."""
    global transmitir_firebase, current_game_id
    global player_top_name, player_bottom_name
    global clock_top_time, clock_bottom_time, clock_active, game_time_minutes
    time.sleep(5)
    print("[FIREBASE-RT] Hilo de transmisión en tiempo real iniciado")
    print(f"[FIREBASE-RT] URL: https://chesstransmitter-default-rtdb.firebaseio.com/games/{current_game_id}.json")
    print(f"[FIREBASE-RT] Transmisión activa: {transmitir_firebase}")
    sys.stdout.flush()
    error_count = 0
    while True:
        try:
            if transmitir_firebase:
                with pgn_lock:
                    moves_adb = list(pgn_moves_adb)
                pgn_adb = format_pgn_from_pairs(moves_adb) if moves_adb else ""
                game_id = current_game_id or "partida_principal"
                url = f"https://chesstransmitter-default-rtdb.firebaseio.com/games/{game_id}.json"
                data = {
                    "pgn": pgn_adb,
                    "white": player_top_name,
                    "black": player_bottom_name,
                    "clock_white": clock_top_time,
                    "clock_black": clock_bottom_time,
                    "active_clock": clock_active,
                    "game_time_minutes": game_time_minutes,
                    "name_preset": name_preset_idx,
                    "clocks_visible": clocks_visible,
                    "display_mode": display_mode,
                    "status": "active",
                    "updated_at": int(time.time())
                }
                try:
                    r = requests.put(url, json=data, timeout=5)
                    if r.status_code == 200:
                        error_count = 0
                        print(f"[FIREBASE-RT] OK | {player_top_name} vs {player_bottom_name} | PGN: {len(pgn_adb)} chars | Relojes: {clock_top_time}/{clock_bottom_time}")
                        sys.stdout.flush()
                    else:
                        error_count += 1
                        if error_count <= 3 or error_count % 30 == 0:
                            print(f"[FIREBASE-RT] Error HTTP {r.status_code}: {r.text[:200]}")
                            sys.stdout.flush()
                except requests.exceptions.ConnectionError as e:
                    error_count += 1
                    if error_count <= 3 or error_count % 30 == 0:
                        print(f"[FIREBASE-RT] Sin conexión a Firebase: {e}")
                        sys.stdout.flush()
                except requests.exceptions.Timeout:
                    error_count += 1
                    if error_count <= 3 or error_count % 30 == 0:
                        print("[FIREBASE-RT] Timeout conectando a Firebase")
                        sys.stdout.flush()
                except Exception as e:
                    error_count += 1
                    if error_count <= 3 or error_count % 30 == 0:
                        print(f"[FIREBASE-RT] Error: {e}")
                        sys.stdout.flush()
            else:
                time.sleep(2)
                continue
        except Exception as e:
            print(f"[FIREBASE-RT] Error general: {e}")
            sys.stdout.flush()
        time.sleep(1)


@app.route('/toggle_firebase', methods=['POST'])
def toggle_firebase():
    """Activa o desactiva la transmisión a Firebase."""
    global transmitir_firebase
    transmitir_firebase = not transmitir_firebase
    status = {
        "firebase_active": transmitir_firebase,
        "game_id": current_game_id
    }
    return jsonify(status)


# ============================================================
# API de transmision B3 (B-Chess APK / escritorio / web)
# ============================================================
@app.route('/api/b3/status', methods=['GET'])
def api_b3_status():
    """Estado de la transmision B3."""
    if b3_publisher:
        return jsonify(b3_publisher.status())
    return jsonify({
        "running": False,
        "connected": False,
        "relayUrl": get('b3.relayUrl', 'ws://127.0.0.1:5892'),
        "streamId": get('b3.streamId', 'SCREENCUT'),
        "moves": 0,
        "spectators": 0,
    })


@app.route('/api/b3/start', methods=['POST'])
def api_b3_start():
    """Arranca la transmision B3 con la configuracion guardada."""
    try:
        data = request.json or {}
    except Exception:
        data = {}
    if data.get('relayUrl'):
        set_config('b3.relayUrl', str(data['relayUrl']).strip())
    if data.get('streamId'):
        set_config('b3.streamId', str(data['streamId']).strip().upper())
    if 'password' in data:
        set_config('b3.password', data.get('password') or '')
    ok, message = b3_start()
    return jsonify({"status": "ok" if ok else "error", "message": message}), (200 if ok else 400)


@app.route('/api/b3/stop', methods=['POST'])
def api_b3_stop():
    """Detiene la transmision B3."""
    ok, message = b3_stop()
    return jsonify({"status": "ok" if ok else "error", "message": message})


# Config API endpoints
@app.route('/api/config', methods=['GET'])
def api_config_get():
    """Obtener configuración actual."""
    try:
        config = get_all()
        return jsonify(config)
    except Exception as e:
        print(f"[CONFIG] Error getting config: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/api/config', methods=['POST'])
def api_config_post():
    """Guardar configuración."""
    try:
        data = request.json
        if not data:
            return jsonify({"error": "No data provided"}), 400
        
        # Validate and save each key
        allowed_keys = [
            'firebase.databaseURL', 'firebase.gameId',
            'video.mode', 'video.adbPath', 'video.scrcpyPath',
            'display.mode', 'display.boardTheme', 'display.fontSize',
            'display.clockFontSize', 'display.pgnFontSize', 'display.pgnHistFontSize',
            'names.presetIndex',
            'game.timeMinutes', 'game.clocksVisible', 'game.autoDeleteDays',
            'pgn.captureMethod', 'pgn.fontSize',
            'b3.relayUrl', 'b3.streamId', 'b3.password'
        ]
        
        for key, value in data.items():
            if key in allowed_keys:
                set_config(key, value)
            else:
                print(f"[CONFIG] Ignoring unknown config key: {key}")
        
        # Update global variables that are used at runtime
        global VIDEO_MODE, current_game_id, display_mode, board_theme
        global font_size, clock_font_size, pgn_font_size, pgn_hist_font_size
        global name_preset_idx, game_time_minutes, clocks_visible
        global auto_delete_days, display_mode, board_theme, pgn_capture_method
        global ADB_PATH, SCRCPY_PATH, current_game_id, name_preset_idx
        global game_time_minutes, clocks_visible, auto_delete_days, pgn_capture_method
        global font_size, clock_font_size, pgn_font_size, pgn_hist_font_size
        global name_preset_idx, game_time_minutes
        
        VIDEO_MODE = get('video.mode', 'mobile')
        current_game_id = get('firebase.gameId', 'partida_principal')
        display_mode = get('display.mode', 'video')
        board_theme = get('display.boardTheme', 'classic')
        font_size = get('display.fontSize', 32)
        clock_font_size = get('display.clockFontSize', 32)
        pgn_font_size = get('display.pgnFontSize', 12)
        pgn_hist_font_size = get('display.pgnHistFontSize', 10)
        name_preset_idx = get('names.presetIndex', 3)
        game_time_minutes = get('game.timeMinutes', 10)
        clocks_visible = get('game.clocksVisible', True)
        auto_delete_days = get('game.autoDeleteDays', 0)
        display_mode = get('display.mode', 'video')
        board_theme = get('display.boardTheme', 'classic')
        pgn_capture_method = get('pgn.captureMethod', 'adb')
        ADB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), get('video.adbPath', 'adb.exe'))
        SCRCPY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), get('video.scrcpyPath', 'scrcpy.exe'))
        current_game_id = get('firebase.gameId', 'partida_principal')
        name_preset_idx = get('names.presetIndex', 3)
        game_time_minutes = get('game.timeMinutes', 10)
        clocks_visible = get('game.clocksVisible', True)
        auto_delete_days = get('game.autoDeleteDays', 0)
        pgn_capture_method = get('pgn.captureMethod', 'adb')
        font_size = get('display.fontSize', 32)
        clock_font_size = get('display.clockFontSize', 32)
        pgn_font_size = get('display.pgnFontSize', 12)
        pgn_hist_font_size = get('display.pgnHistFontSize', 10)
        name_preset_idx = get('names.presetIndex', 3)
        game_time_minutes = get('game.timeMinutes', 10)
        
        print(f"[CONFIG] Configuración actualizada: {list(data.keys())}")
        sys.stdout.flush()
        return jsonify({"status": "ok", "updated": list(data.keys())})
    except Exception as e:
        print(f"[CONFIG] Error saving config: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/api/config/reset', methods=['POST'])
def api_config_reset():
    """Resetear configuración a valores por defecto."""
    try:
        from config import reset_config
        reset_config()
        print("[CONFIG] Configuración reiniciada a defaults")
        sys.stdout.flush()
        return jsonify({"status": "ok", "message": "Configuración reiniciada a valores por defecto"})
    except Exception as e:
        print(f"[CONFIG] Error resetting config: {e}")
        return jsonify({"error": str(e)}), 500


@app.route('/open_history', methods=['GET'])
def open_history():
    try:
        if sys.platform == "win32":
            # Windows: abrir carpeta en explorador
            os.system(f'explorer "{HISTORIAL_DIR}"')
        elif sys.platform == "darwin":
            # macOS: open command
            os.system(f'open "{HISTORIAL_DIR}"')
        else:
            # Linux: xdg-open
            os.system(f'xdg-open "{HISTORIAL_DIR}"')
        return Response(json.dumps({'status': 'ok'}), mimetype='application/json')
    except Exception as e:
        print(f"[HISTORY] Error al abrir carpeta: {e}")
        return Response(json.dumps({'status': 'error', 'msg': str(e)}), mimetype='application/json')


@app.route('/delete_pgn', methods=['POST'])
def delete_pgn():
    data = request.json
    filepath = os.path.join(HISTORIAL_DIR, data.get('file', ''))
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
            print(f"[PGN] Eliminado: {data['file']}")
            sys.stdout.flush()
            return Response(json.dumps({'status': 'ok'}), mimetype='application/json')
        except Exception as e:
            print(f"[PGN] Error al eliminar: {e}")
            return Response(json.dumps({'status': 'error', 'msg': str(e)}), status=500, mimetype='application/json')
    return Response(json.dumps({'status': 'error', 'msg': 'not found'}), status=404, mimetype='application/json')


@app.route('/delete_pgn_batch', methods=['POST'])
def delete_pgn_batch():
    data = request.json
    files = data.get('files', [])
    deleted = 0
    errors = []
    for fname in files:
        filepath = os.path.join(HISTORIAL_DIR, fname)
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
                deleted += 1
            except Exception as e:
                errors.append(fname)
    print(f"[PGN] Batch delete: {deleted} eliminados, {len(errors)} errores")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok', 'deleted': deleted, 'errors': errors}), mimetype='application/json')


@app.route('/set_auto_delete', methods=['POST'])
def set_auto_delete():
    global auto_delete_days
    data = request.json
    auto_delete_days = int(data.get('days', 0))
    print(f"[AUTO-DELETE] Eliminación automática: {auto_delete_days} días")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/end_game', methods=['POST'])
def end_game():
    global pgn_moves_adb, pgn_moves_firebase, pgn_game_active_adb, pgn_game_active_firebase
    with pgn_lock:
        pgn_moves_adb = []
        pgn_moves_firebase = []
        pgn_game_active_adb = False
        pgn_game_active_firebase = False
    print("[GAME] Partida terminada por el usuario")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/set_board_view', methods=['POST'])
def set_board_view():
    data = request.json
    view = data.get('view', 'video')
    # Se maneja en frontend, pero se puede persistir si se quiere
    return Response(json.dumps({'status': 'ok', 'view': view}), mimetype='application/json')


@app.route('/set_display_mode', methods=['POST'])
def set_display_mode():
    global display_mode
    data = request.json
    mode = data.get('mode', 'video')
    if mode in ('video', 'board', 'both'):
        display_mode = mode
        print(f"[DISPLAY] Modo de visualizacion: {display_mode}")
        sys.stdout.flush()
    return Response(json.dumps({'status': 'ok', 'mode': display_mode}), mimetype='application/json')


@app.route('/set_replay_position', methods=['POST'])
def set_replay_position():
    global replay_mode, replay_move_index
    data = request.json
    replay_mode = data.get('replay_mode', False)
    replay_move_index = data.get('move_index', 0)
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


@app.route('/set_board_theme', methods=['POST'])
def set_board_theme():
    global board_theme
    data = request.json
    theme = data.get('theme', 'classic')
    board_theme = theme
    print(f"[THEME] Tema de tablero: {board_theme}")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok', 'theme': board_theme}), mimetype='application/json')


board_bg_enabled = False
board_bg_image = None

@app.route('/set_board_bg', methods=['POST'])
def set_board_bg():
    global board_bg_enabled, board_bg_image
    data = request.json
    board_bg_enabled = data.get('enabled', False)
    board_bg_image = data.get('image', None)
    print(f"[BOARD-BG] Fondo tablero: {'activado' if board_bg_enabled else 'desactivado'}")
    sys.stdout.flush()
    return Response(json.dumps({'status': 'ok'}), mimetype='application/json')


def cleanup_old_pgns():
    global auto_delete_days
    if auto_delete_days <= 0 or not os.path.exists(HISTORIAL_DIR):
        return
    cutoff = time.time() - (auto_delete_days * 24 * 60 * 60)
    deleted_total = 0
    for filename in os.listdir(HISTORIAL_DIR):
        filepath = os.path.join(HISTORIAL_DIR, filename)
        try:
            t_modified = os.path.getmtime(filepath)
            if t_modified < cutoff:
                os.remove(filepath)
                deleted_total += 1
        except Exception:
            pass
    if deleted_total > 0:
        print(f"[AUTO-DELETE] Eliminados {deleted_total} archivos de más de {auto_delete_days} días")
        sys.stdout.flush()


def run_auto_cleanup():
    while True:
        cleanup_old_pgns()
        time.sleep(3600)  # Cada 1 hora


@app.route('/set_capture_method', methods=['POST'])
def set_capture_method():
    global pgn_adb_speed
    data = request.json
    method = data.get('method', 'uiautomator')
    if method in ('uiautomator', 'screencap'):
        pgn_adb_speed = method
        print(f"[PGN] Método de captura cambiado a: {method}")
        sys.stdout.flush()
        return Response(json.dumps({'status': 'ok', 'method': method, 'tesseract_ok': TESSERACT_OK}), mimetype='application/json')
    return Response(json.dumps({'status': 'error', 'msg': 'Método inválido'}), status=400, mimetype='application/json')


@app.route('/load_pgn/<filename>')
def load_pgn(filename):
    safe = re.sub(r'[^\w\-_\.]', '', filename)
    fp = os.path.join(HISTORIAL_DIR, safe)
    if not os.path.exists(fp):
        return Response(json.dumps({'status': 'error', 'msg': 'Archivo no encontrado'}), status=404, mimetype='application/json')
    content = open(fp, 'r', encoding='utf-8').read()
    metadata = {}
    import re
    for line in content.split('\n'):
        m = re.match(r'^\[(\w+)\s+"(.+)"\]$', line)
        if m:
            metadata[m.group(1).lower()] = m.group(2)
    in_moves = False
    move_text = ''
    for line in content.split('\n'):
        if line.startswith('1.'):
            in_moves = True
        if in_moves:
            move_text += line + ' '
    move_text = move_text.strip()
    white = metadata.get('white', 'Blancas')
    black = metadata.get('black', 'Negras')
    time_control = metadata.get('timecontrol', '')
    tc_minutes = 10
    if time_control:
        m = re.match(r'^(\d+)', time_control)
        if m:
            tc_minutes = int(m.group(1))
    return Response(json.dumps({
        'status': 'ok',
        'content': content,
        'white': white,
        'black': black,
        'time_control': tc_minutes,
        'result': metadata.get('result', '*'),
        'date': metadata.get('date', ''),
        'pgn_moves': move_text
    }), mimetype='application/json')


def run_web_server(initial_top, initial_bottom):
    global player_top_name, player_bottom_name
    player_top_name = initial_top
    player_bottom_name = initial_bottom

    logging.getLogger('werkzeug').setLevel(logging.ERROR)

    hostname = socket.gethostname()
    local_ip = socket.gethostbyname(hostname)

    print('')
    print('=' * 60)
    print(' SERVIDOR WEB INICIADO')
    print('=' * 60)
    print(f' ESPECTADOR -> http://{local_ip}:5000')
    print(' CONTROL    -> http://127.0.0.1:5000/control')
    print(' RELOJ      -> Esperando conexion desde APK (POST /clock_update)')
    print('=' * 60)
    sys.stdout.flush()

    webbrowser.open('http://127.0.0.1:5000/control')
    app.run(host='0.0.0.0', port=5000, debug=False, use_reloader=False)


# ============================================================
# ADB DEVICE DETECTION
# ============================================================
def detect_adb_devices():
    global ADB_SERIAL_MOVIL1, ADB_SERIAL_MOVIL2
    result = subprocess.run([ADB_PATH, 'devices', '-l'], capture_output=True, text=True)
    all_devices = []
    for line in result.stdout.strip().split('\n')[1:]:
        if 'device' in line and 'offline' not in line:
            parts = line.split()
            serial = parts[0]
            if ':' in serial:
                all_devices.append(serial)

    print(f'[ADB] Dispositivos WiFi detectados: {all_devices}')
    sys.stdout.flush()

    movil1 = None
    movil2 = None

    for serial in all_devices:
        try:
            pkg_check = subprocess.run(
                [ADB_PATH, '-s', serial, 'shell', 'pm', 'list', 'packages'],
                capture_output=True, text=True, timeout=5
            )
            packages = pkg_check.stdout
            if 'com.chessclock' in packages:
                movil2 = serial
                print(f'[ADB] {serial} -> Movil 2 (chess clock detectado)')
            elif 'com.idchess.idchess' in packages:
                movil1 = serial
                print(f'[ADB] {serial} -> Movil 1 (idChess detectado)')
        except Exception as e:
            print(f'[ADB] Error identificando {serial}: {e}')

    if not movil1 and not movil2:
        if len(all_devices) >= 1:
            movil1 = all_devices[0]
        if len(all_devices) >= 2:
            movil2 = all_devices[1]
        print(f'[ADB] No se pudo identificar paquetes. Asignando por orden: {movil1} / {movil2}')

    ADB_SERIAL_MOVIL1 = movil1
    ADB_SERIAL_MOVIL2 = movil2
    sys.stdout.flush()
    return movil1, movil2


SAN_MOVE_RE = re.compile(
    r'^(?:[KQRBNR]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[\+#]?|[0O]-[0O](?:-[0O])?)[\?\!]*$'
)

CASTLING_RE = re.compile(r'^[0O]-[0O](?:-[0O])?$', re.IGNORECASE)


def adb_dump_ui_pgn():
    serial_args = ["-s", ADB_SERIAL_MOVIL1] if ADB_SERIAL_MOVIL1 else []
    dump_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pgn_dump.xml")
    try:
        subprocess.run(
            [ADB_PATH] + serial_args + ["shell", "uiautomator", "dump", "/sdcard/pgn_dump.xml"],
            capture_output=True, timeout=30
        )
        r = subprocess.run(
            [ADB_PATH] + serial_args + ["pull", "/sdcard/pgn_dump.xml", dump_path],
            capture_output=True, timeout=15
        )
        if r.returncode == 0 and os.path.exists(dump_path):
            xml = open(dump_path, "r", encoding="utf-8", errors="ignore").read()
            os.remove(dump_path)
            return xml
        else:
            print(f"[PGN-ADB] Pull failed: ret={r.returncode}")
            sys.stdout.flush()
    except Exception as e:
        print(f"[PGN-ADB] Dump error: {e}")
        sys.stdout.flush()
    return None


def adb_dump_ui_screencap():
    """Option B: Capture screen via adb screencap and OCR the PGN area."""
    if not TESSERACT_OK or not ADB_SERIAL_MOVIL1:
        return None
    serial_args = ["-s", ADB_SERIAL_MOVIL1] if ADB_SERIAL_MOVIL1 else []
    try:
        r = subprocess.run(
            [ADB_PATH] + serial_args + ["exec-out", "screencap", "-p"],
            capture_output=True, timeout=15
        )
        if r.returncode != 0 or len(r.stdout) < 100:
            return None
        from PIL import Image, ImageFilter
        import io
        img = Image.open(io.BytesIO(r.stdout))
        w, h = img.size
        # Crop to the PGN area (bottom-right quadrant)
        crop = img.crop((w // 2, h // 2, w, h))
        crop = crop.convert('L')
        crop = crop.filter(ImageFilter.SHARPEN)
        import pytesseract as pt
        pt.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
        text = pt.image_to_string(crop, config='--psm 6 -c tessedit_char_whitelist="0123456789.KQRBNabcdefghOo-+#=x!? "')
        if not text.strip():
            return None
        # Build an XML-like structure from OCR text
        lines = text.strip().split('\n')
        xml_lines = ['<?xml version="1.0" encoding="utf-8"?><hierarchy>']
        for line in lines:
            line = line.strip()
            if not line:
                continue
            safe = line.replace('"', '&quot;')
            xml_lines.append(f'<node text="{safe}" content-desc=""/>')
        xml_lines.append('</hierarchy>')
        xml_content = '\n'.join(xml_lines)
        print(f"[PGN-SCREENCAP] OCR exitoso: {len(lines)} lines")
        sys.stdout.flush()
        return xml_content
    except Exception as e:
        print(f"[PGN-SCREENCAP] Error: {e}")
        sys.stdout.flush()
    return None


def _is_san_move(text):
    text = text.strip()
    if CASTLING_RE.match(text):
        return True
    return bool(SAN_MOVE_RE.match(text))


def parse_pgn_from_xml(xml_content):
    texts = []
    try:
        root = ET.fromstring(xml_content)
        for elem in root.iter():
            cd = elem.attrib.get("content-desc", "").strip()
            txt = elem.attrib.get("text", "").strip()
            if cd and len(cd) >= 1:
                texts.append(cd)
            if txt and len(txt) >= 1:
                texts.append(txt)
    except ET.ParseError:
        return [], False, ""

    is_recognizing = False
    result = ""

    for t in texts:
        if "Reconocimiento" in t or "en curso" in t or "recogni" in t.lower():
            is_recognizing = True
        if re.match(r"^(1-0|0-1|1/2-1/2|\*)$", t.strip()):
            result = t.strip()

    raw_tokens = []
    for t in texts:
        t = t.strip()
        if not t:
            continue
        if len(t) > 200:
            continue
        if re.match(r"^(1-0|0-1|1/2-1/2|\*)$", t):
            continue
        if "Reconocimiento" in t or "en curso" in t or "recogni" in t.lower():
            continue

        if _is_san_move(t):
            raw_tokens.append(t)
            continue

        m = re.match(r"^(\d+)\.\s*([a-hKQRBN0O0o].*)$", t, re.IGNORECASE)
        if m:
            raw_tokens.append(m.group(1) + ".")
            rest = m.group(2).strip()
            parts = re.split(r'\s+', rest)
            for p in parts:
                if _is_san_move(p):
                    raw_tokens.append(p)
            continue

        move_matches = re.findall(r'(?:\d+\.)?\s*(?:[0O]-[0O](?:-[0O])?|[KQRBNP]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?)', t, re.IGNORECASE)
        if move_matches:
            for mm in move_matches:
                mm = mm.strip()
                if re.match(r"^\d+\.$", mm):
                    raw_tokens.append(mm)
                elif _is_san_move(mm):
                    raw_tokens.append(mm)

    pairs = []
    current_num = None
    current_white = None

    for token in raw_tokens:
        num_m = re.match(r"^(\d+)\.$", token)
        if num_m:
            if current_num and current_white:
                pairs.append((current_num, current_white, ""))
            current_num = num_m.group(1)
            current_white = None
            continue
        if _is_san_move(token):
            if current_num is not None:
                if current_white is None:
                    current_white = token
                else:
                    pairs.append((current_num, current_white, token))
                    current_num = None
                    current_white = None
            else:
                pairs.append((str(len(pairs) + 1), token, ""))

    if current_num and current_white:
        pairs.append((current_num, current_white, ""))

    def _pair_sort_key(p):
        try:
            return int(re.sub(r'[^0-9]', '', p[0]) or '0')
        except:
            return 0
    pairs.sort(key=_pair_sort_key)

    if pairs:
        print(f"[PGN-ADB] parse: {len(pairs)} pares, tokens_raw={len(raw_tokens)}, texts={len(texts)}")
        print(f"[PGN-ADB] PGN: {format_pgn_from_pairs(pairs)}")
        sys.stdout.flush()

    return pairs, is_recognizing, result


def format_pgn_from_pairs(pairs, result="*"):
    if not pairs:
        return ""
    lines = []
    for num, white, black in pairs:
        if white and black:
            lines.append(f"{num}. {white} {black}")
        elif white:
            lines.append(f"{num}. {white}")
    pgn = " ".join(lines)
    if result and result != "*":
        pgn += f" {result}"
    return pgn


def save_pgn_file(pgn_text, white_name, black_name, game_index, result="*"):
    now = datetime.now()
    idx = f"{game_index:03d}"
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H-%M-%S")
    safe_white = re.sub(r'[^\w\-]', '_', white_name)[:20]
    safe_black = re.sub(r'[^\w\-]', '_', black_name)[:20]
    filename = f"{idx}_{date_str}_{time_str}_{safe_white}_vs_{safe_black}.pgn"
    filepath = os.path.join(HISTORIAL_DIR, filename)

    header = (
        f'[Event "idChess Reconocimiento"]\n'
        f'[Site "ScreenCutRelay"]\n'
        f'[Date "{now.strftime("%Y.%m.%d")}]"]\n'
        f'[Round "{game_index}"]\n'
        f'[White "{white_name}"]\n'
        f'[Black "{black_name}"]\n'
        f'[Result "{result}"]\n'
        f'[TimeControl "{game_time_minutes}+0"]\n'
        f'[WhiteElo "?"]\n'
        f'[BlackElo "?"]\n'
        f'[ECO "?"]\n\n'
    )
    full_pgn = header + pgn_text + f" {result}\n"
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(full_pgn)
    print(f"[PGN] Guardado: {filename} ({white_name} vs {black_name}, {game_time_minutes}min)")
    sys.stdout.flush()
    return filename

# Guardado temporal de PGN mientras la partida está en curso
def save_temp_pgn(pgn_text, white_name, black_name, game_index):
    filename = f"temp_{game_index}.pgn"
    filepath = os.path.join(TEMP_PGN_DIR, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(pgn_text)
    return filename


def pgn_capture_loop():
    global pgn_moves_adb, pgn_game_active_adb, pgn_game_index
    global pgn_last_save_adb, pgn_adb_last_moves_str, pgn_adb_last_result
    global pgn_adb_speed

    time.sleep(3)
    print(f"[PGN-ADB] Iniciado. ADB={ADB_PATH} Serial={ADB_SERIAL_MOVIL1} Speed={pgn_adb_speed}")
    sys.stdout.flush()

    last_pairs = []
    last_auto_save_str = ""
    capture_failures = 0

    while True:
        try:
            if not ADB_SERIAL_MOVIL1:
                print("[PGN-ADB] No hay movil 1, esperando...")
                sys.stdout.flush()
                time.sleep(5)
                continue

            if pgn_adb_speed == 'screencap':
                xml = adb_dump_ui_screencap()
            else:
                xml = adb_dump_ui_pgn()

            if not xml:
                capture_failures += 1
                fallback_interval = 0.5 if capture_failures < 5 else 2.0
                time.sleep(fallback_interval)
                continue
            capture_failures = 0

            pairs, is_recognizing, result = parse_pgn_from_xml(xml)
            current_moves_str = format_pgn_from_pairs(pairs)

            if is_recognizing:
                if not pgn_game_active_adb:
                    pgn_game_active_adb = True
                    last_pairs = []
                    last_auto_save_str = ""
                    with pgn_lock:
                        pgn_moves_adb = []
                    print("[PGN-ADB] Nueva partida detectada")
                    sys.stdout.flush()
                    # Transmision B3: se anuncia la partida a los espectadores.
                    try:
                        if b3_publisher:
                            b3_publisher.publish_start()
                            b3_publisher.publish_snapshot()
                            b3_publish_clock()
                    except Exception as e:
                        print(f"[B3] Error al anunciar partida: {e}")
                        sys.stdout.flush()

                if result:
                    pgn_adb_last_result = result

                with pgn_lock:
                    for pair in pairs:
                        found = False
                        for i, existing in enumerate(pgn_moves_adb):
                            if existing[0] == pair[0]:
                                if pair[1] and not existing[1]:
                                    pgn_moves_adb[i] = pair
                                    try:
                                        b3_publish_move(i * 2, pair[1])
                                    except Exception:
                                        pass
                                elif pair[2] and not existing[2]:
                                    pgn_moves_adb[i] = pair
                                    try:
                                        b3_publish_move(i * 2 + 1, pair[2])
                                    except Exception:
                                        pass
                                found = True
                                break
                        if not found and pair[1]:
                            pgn_moves_adb.append(pair)
                            try:
                                b3_publish_move(len(pgn_moves_adb) * 2 - 2, pair[1])
                            except Exception:
                                pass
                            try:
                                pgn_move_buffer.put_nowait({
                                    'move_num': pair[0],
                                    'white': pair[1],
                                    'black': pair[2],
                                    'timestamp': time.time()
                                })
                            except queue.Full:
                                pass
                    pgn_adb_last_moves_str = current_moves_str

                    auto_pgn = format_pgn_from_pairs(pgn_moves_adb)
                    if auto_pgn and auto_pgn != last_auto_save_str:
                        last_auto_save_str = auto_pgn
                        try:
                            pgn_game_index += 1
                            save_pgn_file(auto_pgn, player_top_name, player_bottom_name, pgn_game_index, pgn_adb_last_result or "*")
                        except Exception as e:
                            print(f"[PGN-ADB] Auto-save error: {e}")
                            sys.stdout.flush()
            else:
                if pgn_game_active_adb:
                    pgn_text = ''
                    with pgn_lock:
                        if pgn_moves_adb:
                            pgn_text = format_pgn_from_pairs(pgn_moves_adb)
                            if pgn_text.strip() and pgn_text != last_auto_save_str:
                                pgn_game_index += 1
                                save_pgn_file(pgn_text, player_top_name, player_bottom_name, pgn_game_index, pgn_adb_last_result or "*")
                                push_pgn_to_firebase(pgn_text)
                        pgn_moves_adb = []
                        pgn_adb_last_moves_str = ""
                        pgn_adb_last_result = ""
                    pgn_game_active_adb = False
                    last_pairs = []
                    last_auto_save_str = ""
                    print("[PGN-ADB] Partida finalizada, PGN guardado")
                    sys.stdout.flush()
                    # Transmision B3: fin de partida para los espectadores.
                    try:
                        b3_publish_end('draw', 'Partida finalizada en ScreenCutRelay', pgn_text)
                    except Exception:
                        pass

        except Exception as e:
            print(f"[PGN-ADB] Error: {e}")
            sys.stdout.flush()

        time.sleep(0.5)


def firebase_poll_loop():
    global firebase_game_data, firebase_poll_thread_running, pgn_moves_firebase
    global pgn_game_active_firebase, pgn_game_index, pgn_last_save_firebase

    firebase_poll_thread_running = True
    time.sleep(5)
    print("[PGN-FB] Firebase polling desactivado - base de datos 'idchess-friflex' fue desactivada (HTTP 423)")
    print("[PGN-FB] Solo el metodo ADB esta disponible")
    sys.stdout.flush()

    firebase_url = "https://idchess-friflex.firebaseio.com"
    error_logged = False

    while True:
        try:
            resp = requests.get(f"{firebase_url}/.json", timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                if data and isinstance(data, dict):
                    firebase_game_data = data
                    error_logged = False
            else:
                if not error_logged:
                    print(f"[PGN-FB] Firebase no disponible (HTTP {resp.status_code}): {resp.text[:100]}")
                    sys.stdout.flush()
                    error_logged = True
        except Exception as e:
            if not error_logged:
                print(f"[PGN-FB] Firebase no disponible: {e}")
                sys.stdout.flush()
                error_logged = True

        time.sleep(30)


def run_scrcpy_daemon():
    cmd = [SCRCPY_PATH]
    if ADB_SERIAL_MOVIL1:
        cmd.extend(['-s', ADB_SERIAL_MOVIL1])
    w, h, x, y = CROP_COORDS
    crop_arg = f'{w}:{h}:{x}:{y}'
    cmd.extend(['--crop', crop_arg, '--window-title', 'ScrcpyWebCrop'])
    print(f'[SCRCPY] scrcpy para vista local: {" ".join(cmd)}')
    sys.stdout.flush()

    def run_loop():
        while True:
            proc = subprocess.Popen(cmd)
            print(f'[SCRCPY] scrcpy iniciado (PID: {proc.pid})')
            sys.stdout.flush()
            time.sleep(1)
            try:
                hwnd = win32gui.FindWindow(None, 'ScrcpyWebCrop')
                if hwnd:
                    DWMWA_USE_IMMERSIVE_DARK_MODE = 20
                    value = ctypes.c_int(1)
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE,
                        ctypes.byref(value), ctypes.sizeof(value)
                    )
                    print('[SCRCPY] Barra de titulo oscura aplicada')
                    sys.stdout.flush()
            except Exception as e:
                print(f'[SCRCPY] Error al aplicar barra oscura: {e}')
                sys.stdout.flush()
            proc.wait()
            print('[SCRCPY] scrcpy cerrado, reiniciando en 3s...')
            sys.stdout.flush()
            time.sleep(3)

    threading.Thread(target=run_loop, daemon=True).start()


def main():
    global VIDEO_MODE, CROP_COORDS

    movil1, movil2 = detect_adb_devices()

    root_dialog = tk.Tk()
    dialog = StartupDialog(root_dialog)
    root_dialog.mainloop()

    if not dialog.choice:
        print('Operacion cancelada.')
        return

    VIDEO_MODE = dialog.choice
    print(f'Iniciando modo: {VIDEO_MODE}')
    sys.stdout.flush()

    if VIDEO_MODE == 'mobile':
        if not movil1:
            print('[ADB] Movil 1 (idChess): No detectado')
        else:
            print(f'[ADB] Movil 1 (idChess): {movil1}')
        if movil2:
            print(f'[ADB] Movil 2 detectado: {movil2}')
            print('[CLOCK] El reloj se conecta via HTTP (desde la app, ingresa la IP de esta PC)')
        else:
            print('[ADB] Movil 2 no detectado.')
        sys.stdout.flush()

        print('Obteniendo captura de pantalla del movil 1...')
        sys.stdout.flush()
        img = get_screenshot_adb(movil1)
        if not img:
            print('ERROR: No se detecta movil 1. Revisa la conexion.')
            sys.stdout.flush()
            return

    else:
        print('Iniciando Camara Web...')
        sys.stdout.flush()
        img = get_screenshot_webcam()
        if not img:
            print('ERROR: No se detecto Camara Web.')
            sys.stdout.flush()
            return

    root = tk.Tk()
    selector = CropSelector(root, img)
    root.lift()
    root.attributes('-topmost', True)
    root.after_idle(root.attributes, '-topmost', False)
    root.mainloop()

    if not selector.crop_coords:
        print('Operacion cancelada en el menu de recorte.')
        return

    CROP_COORDS = selector.crop_coords
    w, h, x, y = CROP_COORDS
    print(f'Iniciando transmision en zona: {w}x{h} en ({x}, {y})')
    sys.stdout.flush()

    if VIDEO_MODE == 'mobile':
        run_scrcpy_daemon()
        time.sleep(1)

    if VIDEO_MODE == 'mobile' and ADB_SERIAL_MOVIL1:
        t_pgn_adb = threading.Thread(target=pgn_capture_loop, daemon=True)
        t_pgn_adb.start()
        print('[PGN-ADB] Hilo de captura ADB iniciado')
        sys.stdout.flush()

    t_pgn_fb = threading.Thread(target=firebase_poll_loop, daemon=True)
    t_pgn_fb.start()
    print('[PGN-FB] Hilo de Firebase polling iniciado')
    sys.stdout.flush()

    t_firebase_rt = threading.Thread(target=firebase_realtime_loop, daemon=True)
    t_firebase_rt.start()
    print('[FIREBASE-RT] Hilo de Firebase tiempo real iniciado')
    sys.stdout.flush()

    run_web_server(selector.p_top, selector.p_bottom)


if __name__ == '__main__':
    main()
