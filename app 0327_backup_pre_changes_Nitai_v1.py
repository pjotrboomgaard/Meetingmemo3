import os
import subprocess
import traceback
import requests
import logging
import json
import math
import time
import base64
import tiktoken
import random
import io
import wave

from datetime import datetime
import threading
from typing import List
from flask import (Flask, request, jsonify, send_file, send_from_directory,
                   session, redirect, url_for)
from flask_cors import CORS
from flask_socketio import SocketIO, emit
from dotenv import load_dotenv

# For Database + Google OAuth
from flask_sqlalchemy import SQLAlchemy
from flask_dance.contrib.google import make_google_blueprint, google

# For docx generation
from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from bs4 import BeautifulSoup, NavigableString

# For PDF or DOCX text extraction
import subprocess

# Google Speech (if you still need it)
from google.cloud import speech_v1p1beta1 as speech
from google.oauth2 import service_account

# For Replit: to ensure HTTPS scheme behind proxy
from werkzeug.middleware.proxy_fix import ProxyFix

# You do NOT import whisper local library here,
# since we want to rely purely on the OpenAI API.

load_dotenv()

################################################################
# Feature Flags
################################################################

# By default, disable Google live transcription:
DISABLE_GOOGLE_LIVE_TRANSCRIPTION = True

################################################################
# Flask App Configuration
################################################################

app = Flask(__name__, static_folder="build", static_url_path="/")
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["PREFERRED_URL_SCHEME"] = "https"

# Use a secret key for sessions
app.secret_key = os.getenv("SECRET_KEY", "some-random-secret")
CORS(app)

# Socket.IO with optimized settings for large audio streams
socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    max_http_buffer_size=50 * 1024 * 1024,  # 50MB buffer size
    ping_timeout=60,
    ping_interval=25,
    async_mode="threading"
)

################################################################
# Logging Configuration
################################################################

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# We also keep a global list to store log messages
log_messages = []

class ListHandler(logging.Handler):
    def emit(self, record):
        log_messages.append(self.format(record))

list_handler = ListHandler()
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
list_handler.setFormatter(formatter)
logger.addHandler(list_handler)

################################################################
# Database Setup
################################################################

app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DB_URI")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)
print("Using DB URI:", app.config["SQLALCHEMY_DATABASE_URI"])

################################################################
# Models
################################################################

class User(db.Model):
    __tablename__ = "user"
    id = db.Column(db.Integer, primary_key=True)
    google_id = db.Column(db.String(255), unique=True)
    email = db.Column(db.String(255), unique=True)
    name = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Session(db.Model):
    __tablename__ = "session"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(50), default="active")
    audio_path = db.Column(db.String(255), nullable=True)
    duration = db.Column(db.Integer, nullable=True)
    is_test_session = db.Column(db.Boolean, default=False)


class AudioChunk(db.Model):
    __tablename__ = "audio_chunk"
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("session.id"), nullable=False)
    sequence_number = db.Column(db.Integer, nullable=False)
    chunk_data = db.Column(db.LargeBinary, nullable=False)
    processed = db.Column(db.Boolean, default=False)
    transcription_text = db.Column(db.Text, nullable=True)


class MeetingMemo(db.Model):
    __tablename__ = "meeting_memo"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


with app.app_context():
    db.create_all()

################################################################
# Google OAuth with Flask-Dance
################################################################

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")

google_bp = make_google_blueprint(
    client_id=GOOGLE_CLIENT_ID,
    client_secret=GOOGLE_CLIENT_SECRET,
    scope=["openid", "https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/userinfo.profile"],
    redirect_url="/google_login_callback",
)
app.register_blueprint(google_bp, url_prefix="/api/oauth")


@app.route("/google_login_callback")
def google_login_callback():
    if not google.authorized:
        return redirect(url_for("google.login"))

    resp = google.get("/oauth2/v2/userinfo")
    if not resp.ok:
        return "Failed to fetch user info from Google", 400

    data = resp.json()
    google_id = data["id"]
    email = data.get("email")
    name = data.get("name", "")

    user = User.query.filter_by(google_id=google_id).first()
    if not user:
        user = User(google_id=google_id, email=email, name=name)
        db.session.add(user)
        db.session.commit()

    session["user_id"] = user.id
    return redirect("/")


@app.route("/api/whoami", methods=["GET"])
def whoami():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"isLoggedIn": False}), 200
    user = User.query.get(user_id)
    if not user:
        return jsonify({"isLoggedIn": False}), 200
    return jsonify({
        "isLoggedIn": True,
        "user": {
            "id": user.id,
            "google_id": user.google_id,
            "email": user.email,
            "name": user.name,
        }
    }), 200


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"success": True})


################################################################
# Load Google Credentials for Speech (unused if DISABLE_GOOGLE_LIVE_TRANSCRIPTION)
################################################################

encoded_credentials = os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")
if not encoded_credentials:
    raise Exception("GOOGLE_APPLICATION_CREDENTIALS_JSON is not set.")

credentials_json = base64.b64decode(encoded_credentials).decode("utf-8")
credentials_dict = json.loads(credentials_json)
credentials = service_account.Credentials.from_service_account_info(credentials_dict)
speech_client = speech.SpeechClient(credentials=credentials)

api_key = os.getenv("OPENAI_API_KEY")
if not api_key:
    raise Exception("Please set OPENAI_API_KEY in environment.")

UPLOAD_DIR = "./uploads"
if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)

################################################################
# Helper Functions
################################################################

def save_audio_chunks(session_id, audio_blob):
    """Save binary data in DB if desired. Omitted if not needed."""
    # your existing logic to store .webm in DB if you want
    pass

def cleanup_old_sessions(user_id):
    """Keep only the 5 most recent sessions per user, if you want."""
    pass


@app.route("/api/create_session", methods=["POST"])
def create_session():
    user_id = session.get("user_id")
    new_session = Session(user_id=user_id, status="active")
    db.session.add(new_session)
    db.session.commit()
    return jsonify({"session_id": new_session.id}), 200


################################################################
# Converting PCM to WAV and sending to OpenAI
################################################################

def pcm_to_wav(pcm_data, sample_rate=16000, num_channels=1, sample_width=2):
    """
    Convert raw PCM bytes (int16) into an in-memory WAV file.
    """
    with io.BytesIO() as buf:
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(num_channels)
            wf.setsampwidth(sample_width)  # 2 bytes = 16-bit
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_data)
        return buf.getvalue()

def store_temp_wav_file(wav_bytes):
    """
    Save the WAV bytes to a local file for 30-second chunk.
    """
    if not os.path.exists(UPLOAD_DIR):
        os.makedirs(UPLOAD_DIR)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"temp_{timestamp}.wav"
    path = os.path.join(UPLOAD_DIR, filename)
    with open(path, "wb") as f:
        f.write(wav_bytes)
    return path

def transcribe_with_openai_api(wav_file_path) -> str:
    """
    Calls OpenAI Whisper API for a single short .wav.
    Returns the transcribed text.
    """
    # Check if file > 20MB => possibly compress, but let's skip for brevity
    with open(wav_file_path, "rb") as audio_file:
        audio_data = audio_file.read()

    headers = {"Authorization": f"Bearer {api_key}"}
    files = {
        "file": (os.path.basename(wav_file_path), audio_data, "audio/wav")
    }
    data = {
        "model": "whisper-1",
        "response_format": "verbose_json"
    }

    resp = requests.post(
        "https://api.openai.com/v1/audio/transcriptions",
        headers=headers,
        files=files,
        data=data,
        timeout=300
    )
    if resp.status_code == 200:
        jd = resp.json()
        text = jd.get("text", "")
        return text.strip() if text else "[No speech detected]"
    else:
        try:
            err_data = resp.json()
            err_msg = err_data.get("error", {}).get("message", "")
            logger.error(f"OpenAI Whisper API error: {resp.status_code} => {err_msg}")
        except:
            logger.error(f"OpenAI Whisper API error: {resp.status_code} => {resp.content[:200]}")
        return "[Error in transcription]"


################################################################
# Socket.IO: Real-Time PCM -> 30-sec chunk -> Whisper API
################################################################

clients = {}

@socketio.on("connect")
def handle_connect():
    sid = request.sid
    print(f"Client connected: {sid}")
    clients[sid] = {
        "audio_buffer": bytearray(),
        "transcribe": False,
        "sample_rate": 16000,
        "thread": None
    }

@socketio.on("disconnect")
def handle_disconnect():
    sid = request.sid
    print(f"Client disconnected: {sid}")
    if sid in clients:
        clients[sid]["transcribe"] = False
        clients[sid]["audio_buffer"] = bytearray()
        clients[sid]["thread"] = None
        del clients[sid]

@socketio.on("start_whisper_stream")
def start_whisper_stream(data):
    sid = request.sid
    print(f"[{sid}] start_whisper_stream")
    clients[sid]["transcribe"] = True
    clients[sid]["sample_rate"] = data.get("sampleRate", 16000)

    if not clients[sid]["thread"]:
        t = socketio.start_background_task(whisper_transcribe_loop, sid)
        clients[sid]["thread"] = t

@socketio.on("stop_whisper_stream")
def stop_whisper_stream():
    sid = request.sid
    print(f"[{sid}] stop_whisper_stream")
    if sid in clients:
        clients[sid]["transcribe"] = False

@socketio.on("whisper_audio_chunk")
def handle_whisper_audio_chunk(data):
    sid = request.sid
    if sid not in clients or not clients[sid]["transcribe"]:
        return
    clients[sid]["audio_buffer"].extend(data)


def whisper_transcribe_loop(sid):
    """
    We accumulate ~30s of audio in memory, write it to a temp .wav,
    call the OpenAI Whisper API, emit partial transcript, repeat.
    """
    print(f"[{sid}] transcribe_loop started")

    while True:
        if sid not in clients or not clients[sid]["transcribe"]:
            print(f"[{sid}] transcribe_loop stopping")
            break

        sample_rate = clients[sid]["sample_rate"]
        bytes_per_second = sample_rate * 2  # 16-bit mono
        chunk_size = bytes_per_second * 30  # ~30 seconds

        if len(clients[sid]["audio_buffer"]) >= chunk_size:
            # Slice out 30s of audio
            raw_data = clients[sid]["audio_buffer"][:chunk_size]
            del clients[sid]["audio_buffer"][:chunk_size]

            # Convert PCM -> WAV (in memory)
            wav_bytes = pcm_to_wav(raw_data, sample_rate)
            # Store a temporary .wav file
            local_wav_path = store_temp_wav_file(wav_bytes)

            # Call the OpenAI Whisper API
            try:
                text = transcribe_with_openai_api(local_wav_path)
                print(f"[{sid}] Transcribed 30s chunk => {text}")
                socketio.emit("whisper_transcript", {
                    "text": text,
                    "is_final": True
                }, room=sid)
            except Exception as e:
                print(f"[{sid}] Error calling OpenAI Whisper: {e}")
                socketio.emit("whisper_transcript", {
                    "text": "[Error transcribing chunk]",
                    "is_final": True
                }, room=sid)

            # Remove local file
            if os.path.exists(local_wav_path):
                os.remove(local_wav_path)
        else:
            time.sleep(0.25)

    print(f"[{sid}] transcribe_loop exited")


################################################################
# Additional Routes
################################################################

@app.route("/api/recent_sessions", methods=["GET"])
def get_recent_sessions():
    """
    Example route to list 5 recent sessions from DB, if you use them.
    """
    user_id = session.get("user_id")
    if user_id:
        recent_sessions = Session.query.filter_by(user_id=user_id).order_by(
            Session.created_at.desc()).limit(5).all()
    else:
        recent_sessions = Session.query.order_by(
            Session.created_at.desc()).limit(5).all()

    result = []
    for s in recent_sessions:
        chunk_count = AudioChunk.query.filter_by(session_id=s.id).count()
        result.append({
            "id": s.id,
            "created_at": s.created_at.isoformat(),
            "status": s.status,
            "duration": s.duration or 0,
            "is_test_session": s.is_test_session,
            "chunk_count": chunk_count
        })
    return jsonify(result)


@app.route("/api/backend_logs", methods=["GET"])
def get_backend_logs():
    return jsonify(log_messages)


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_react_app(path):
    if path != "" and os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    else:
        return send_from_directory(app.static_folder, "index.html")


################################################################
# Save & List Meeting Memos
################################################################

@app.route("/api/save_meeting_memo", methods=["POST"])
def save_meeting_memo():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Not logged in"}), 401

    data = request.get_json()
    content = data.get("content", "").strip()
    if not content:
        return jsonify({"error": "No meeting memo content provided"}), 400

    try:
        memo = MeetingMemo(user_id=user_id, content=content)
        db.session.add(memo)
        db.session.commit()
        return jsonify({"success": True, "meetingMemoID": memo.id}), 200
    except Exception as e:
        app.logger.error(f"Error saving meeting memo: {str(e)}")
        return jsonify({"error": "Failed to save meeting memo"}), 500

@app.route("/api/list_meeting_memos", methods=["GET"])
def list_meeting_memos():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Not logged in"}), 401

    memos = (MeetingMemo.query.filter_by(user_id=user_id)
             .order_by(MeetingMemo.created_at.desc())
             .all())
    result = []
    for m in memos:
        result.append({
            "id": m.id,
            "created_at": m.created_at.isoformat(),
            "content": m.content,
        })
    return jsonify(result)


################################################################
# Cleanup Thread
################################################################

def cleanup_inactive_clients():
    """Remove inactive clients or older data if you want."""
    while True:
        time.sleep(300)
        # In a real app you might remove old items from clients dict
        app.logger.info(f"Active clients: {len(clients)}")

################################################################
# Main
################################################################

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    print(f"Flask is running on port {port}")

    # Start the client cleanup thread
    cleanup_thread = threading.Thread(target=cleanup_inactive_clients, daemon=True)
    cleanup_thread.start()

    socketio.run(
        app,
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=True,
        allow_unsafe_werkzeug=True,
    )
