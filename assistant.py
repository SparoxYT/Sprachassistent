import sounddevice as sd
import numpy as np
import subprocess
import threading
import time
import sys
import os
import re
import math
import ollama
from datetime import datetime
from faster_whisper import WhisperModel  # https://github.com/SYSTRAN/faster-whisper
from openwakeword.model import Model     # https://github.com/dscripka/openWakeWord
from web_tools import web_suche


# Verhindert dass das Skript mehrfach gleichzeitig läuft
LOCKFILE = "/tmp/assistant.lock"
if os.path.exists(LOCKFILE):
    with open(LOCKFILE) as f:
        old_pid = f.read().strip()
    subprocess.run(["kill", old_pid], stderr=subprocess.DEVNULL)
    time.sleep(0.8)
with open(LOCKFILE, "w") as f:
    f.write(str(os.getpid()))


# Konfiguration
FS_MIC         = 16000
MIC_DEVICE     = "default"
CHUNK          = 1280           # openWakeWord erwartet genau 1280 Samples (80ms bei 16kHz)
AUFNAHME_DAUER = 7
PIPER_CMD      = "/home/januhlendorf/piper/piper/piper"
PIPER_MODEL_DE = "/home/januhlendorf/piper/de_DE-thorsten-high.onnx"
WWD_MODEL      = "/home/januhlendorf/assistant/models/hey_jarvis.onnx"
BT_SINK        = "bluez_sink.50_5E_5C_FD_DD_A2.handsfree_head_unit"
BT_SOURCE      = "bluez_source.50_5E_5C_FD_DD_A2.handsfree_head_unit"
LLM_MODEL      = "gemma2:2b-instruct-q4_K_M"
WOCHENTAGE     = ["Montag","Dienstag","Mittwoch","Donnerstag","Freitag","Samstag","Sonntag"]

ZAHLWOERTER = {
    "null":"0","ein":"1","eins":"1","zwei":"2","drei":"3","vier":"4",
    "fünf":"5","fuenf":"5","sechs":"6","sieben":"7","acht":"8","neun":"9",
    "zehn":"10","elf":"11","zwölf":"12","zwoelf":"12","zwanzig":"20",
    "dreißig":"30","vierzig":"40","fünfzig":"50","sechzig":"60",
    "siebzig":"70","achtzig":"80","neunzig":"90","hundert":"100","tausend":"1000"
}


# Bluetooth-Audiogerät einrichten (mit KI entwickelt)
# Quelle PulseAudio-Befehle: https://www.freedesktop.org/wiki/Software/PulseAudio/Documentation/User/CLI/
subprocess.run(["pactl", "set-default-sink",   BT_SINK],          stderr=subprocess.DEVNULL)
subprocess.run(["pactl", "set-default-source", BT_SOURCE],        stderr=subprocess.DEVNULL)
subprocess.run(["pactl", "set-sink-volume",    BT_SINK,   "30%"], stderr=subprocess.DEVNULL)
subprocess.run(["pactl", "set-source-mute",    BT_SOURCE, "0"],   stderr=subprocess.DEVNULL)
subprocess.run(["pactl", "set-source-volume",  BT_SOURCE, "80%"], stderr=subprocess.DEVNULL)


print(">>> Lade Modelle...")
whisper_model = WhisperModel("base", device="cpu", compute_type="int8")
wwd_model = Model(wakeword_model_paths=[WWD_MODEL])


def speak(text: str):
    clean = text.replace('"','').replace("'",'').replace('\n',' ').replace('*','').strip()
    if not clean:
        return
    # Mikrofon stumm schalten damit Whisper nicht die eigene Antwort aufnimmt
    subprocess.run(["pactl", "set-source-mute", BT_SOURCE, "1"], stderr=subprocess.DEVNULL)
    # Piper gibt PCM-Rohdaten aus, die direkt per Pipe an aplay weitergeleitet werden
    # Quelle Piper: https://github.com/rhasspy/piper#usage
    cmd = (f'echo "{clean}" | {PIPER_CMD} --model {PIPER_MODEL_DE} '
           f'--output_raw | aplay -r 22050 -f S16_LE -t raw -B 2000000')
    subprocess.run(cmd, shell=True, stderr=subprocess.DEVNULL)
    time.sleep(0.2)
    subprocess.run(["pactl", "set-source-mute", BT_SOURCE, "0"], stderr=subprocess.DEVNULL)


def restart():
    try:
        os.remove(LOCKFILE)
    except FileNotFoundError:
        pass
    print(">>> Neustart...\n")
    time.sleep(1.5)
    subprocess.Popen([sys.executable] + sys.argv)
    sys.exit(0)


def woerter_zu_zahlen(text: str) -> str:
    t = text.lower()
    for wort, ziffer in ZAHLWOERTER.items():
        t = re.sub(rf'\b{wort}\b', ziffer, t)
    return t


def rechner(text: str) -> str:
    """Erkennt einfache Rechenaufgaben im Text und löst sie lokal."""
    t = woerter_zu_zahlen(text)

    def zahl(s):
        return float(s.replace(',', '.'))

    def ergebnis_formatieren(wert):
        if wert == int(wert):
            return int(wert)
        return round(wert, 4)

    operationen = {
        'mal':     r'(\d+[\d.,]*)\s*mal\s*(\d+[\d.,]*)',
        'plus':    r'(\d+[\d.,]*)\s*plus\s*(\d+[\d.,]*)',
        'minus':   r'(\d+[\d.,]*)\s*minus\s*(\d+[\d.,]*)',
        'durch':   r'(\d+[\d.,]*)\s*(?:geteilt durch|durch)\s*(\d+[\d.,]*)',
        'hoch':    r'(\d+[\d.,]*)\s*hoch\s*(\d+[\d.,]*)',
        'wurzel':  r'(?:quadrat)?wurzel\s+(?:aus\s+)?(\d+[\d.,]*)',
        'prozent': r'(\d+[\d.,]*)\s*prozent\s+von\s*(\d+[\d.,]*)',
    }

    for name, pattern in operationen.items():
        treffer = re.search(pattern, t)
        if not treffer:
            continue

        try:
            gruppen = treffer.groups()
            a = zahl(gruppen[0])
            b = zahl(gruppen[1]) if len(gruppen) > 1 else None

            if name == 'mal':
                resultat = a * b
            elif name == 'plus':
                resultat = a + b
            elif name == 'minus':
                resultat = a - b
            elif name == 'durch':
                resultat = a / b
            elif name == 'hoch':
                resultat = a ** b
            elif name == 'wurzel':
                resultat = math.sqrt(a)
            elif name == 'prozent':
                resultat = a / 100 * b

            resultat = ergebnis_formatieren(resultat)
            print(f">>> Rechner: {treffer.group()} = {resultat}")
            return f"[Rechenergebnis: {resultat}]\n{text}"

        except Exception:
            pass

    return text


def system_prompt() -> str:
    jetzt = datetime.now()
    return (
        f"Du bist ein Sprachassistent. Heute ist {WOCHENTAGE[jetzt.weekday()]}, "
        f"{jetzt.strftime('%d.%m.%Y')}, es ist {jetzt.strftime('%H:%M')} Uhr. "
        "Antworte in maximal 2 kurzen Saetzen auf Deutsch. "
        "Keine Formatierung, keine Aufzaehlungen, nur normaler Text. "
        "Wenn ein Rechenergebnis oder Web-Info im Kontext steht, nutze nur diese Information."
    )


# Wake Word Erkennung läuft im Hintergrund über einen Audio-Callback
triggered  = threading.Event()                  
wwd_buffer = np.zeros(0, dtype=np.float32)      
wwd_lock   = threading.Lock()                   # Verhindert gleichzeitigen Zugriff aus Callback und Hauptprogramm

def audio_callback(indata, frames, time_info, status):
    global wwd_buffer
    if triggered.is_set():                      # Nach Erkennung keine weiteren Checks nötig
        return

    audio = np.clip(indata[:, 0].copy() * 3, -1.0, 1.0)  # x3 weil BT-Mikrofon leise ist, clip begrenzt auf gültigen Bereich

    with wwd_lock:
        wwd_buffer = np.concatenate([wwd_buffer, audio])   # Neues Audio an den Puffer anhängen

        if len(wwd_buffer) >= 1280:             # openWakeWord braucht exakt 1280 Samples (= 80ms bei 16kHz)
            chunk      = wwd_buffer[:1280].astype(np.float32)
            wwd_buffer = np.zeros(0, dtype=np.float32)     # Puffer leeren für den nächsten Durchlauf

            # Float32 (-1.0 bis 1.0) in INT16 (-32767 bis 32767) umrechnen, da das Modell INT16 erwartet
            score = list(wwd_model.predict((chunk * 32767).astype(np.int16)).values())[0]
            if score > 0.5:                     # 0.5 vermeidet Fehlauslösungen
                triggered.set()
                print(f"\n>>> Hey Jarvis! (Score: {score:.2f})")


print("\n>>> Bereit. Sag 'Hey Jarvis'...")
with sd.InputStream(samplerate=FS_MIC, channels=1, dtype="float32",
                    blocksize=CHUNK, callback=audio_callback, device=MIC_DEVICE):
    while not triggered.is_set():
        sd.sleep(100)                           # Hauptprogramm schläft, Callback läuft im Hintergrund


# Aufnahme starten – Mikrofon war noch stumm vom letzten Durchlauf
subprocess.run(["pactl", "set-source-mute", BT_SOURCE, "0"], stderr=subprocess.DEVNULL)
print(f">>> Aufnahme läuft ({AUFNAHME_DAUER}s)...")
audio_rec = sd.rec(int(AUFNAHME_DAUER * FS_MIC), samplerate=FS_MIC,
                   channels=1, dtype="float32", device=MIC_DEVICE)
speak("Ja?")                                    # Bestätigung an den Nutzer, Aufnahme läuft bereits parallel
sd.wait()                                       # Blockiert bis die Aufnahme abgeschlossen ist

# Transkription – language="de" verhindert dass Whisper auf Englisch umschaltet
print(">>> Transkribiere...")
segments, _ = whisper_model.transcribe(audio_rec.flatten(), language="de")
user_text   = " ".join([s.text for s in segments]).strip()

if not user_text or len(user_text) < 3:
    speak("Ich habe dich leider nicht verstanden.")
    restart()

print(f"Du:  {user_text}")

# Erst Web prüfen, dann Rechner, dann LLM – so bleibt die Latenz niedrig
web_ergebnis = web_suche(user_text)
if web_ergebnis:
    prompt = f"[Web-Info: {web_ergebnis}]\n{user_text}"
else:
    prompt = rechner(user_text)

# LLM Antwort streamen – Quelle: https://github.com/ollama/ollama-python
print("KI:  ", end="", flush=True)
full_response = ""
stream = ollama.chat(
    model=LLM_MODEL,
    messages=[
        {"role": "system", "content": system_prompt()},
        {"role": "user",   "content": prompt}
    ],
    stream=True
)
for chunk in stream:
    inhalt = chunk["message"]["content"]
    print(inhalt, end="", flush=True)
    full_response += inhalt
print()

speak(full_response)
restart()