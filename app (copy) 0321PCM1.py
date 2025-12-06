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
import whisper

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
import io
from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from bs4 import BeautifulSoup, NavigableString

# For PDF or DOCX text extraction
import subprocess

# Google Speech
from google.cloud import speech_v1p1beta1 as speech
from google.oauth2 import service_account

# For Replit: to ensure HTTPS scheme behind proxy
from werkzeug.middleware.proxy_fix import ProxyFix

# Importing bucket client
from replit.object_storage import Client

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
    async_mode="threading")

################################################################
# Logging Configuration
################################################################

logging.basicConfig(level=logging.INFO)

# Create a global list to store log messages
log_messages = []


# Custom logging handler to append logs to the list
class ListHandler(logging.Handler):

    def emit(self, record):
        log_messages.append(self.format(record))


logger = logging.getLogger()
logger.setLevel(logging.INFO)
list_handler = ListHandler()
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
list_handler.setFormatter(formatter)
logger.addHandler(list_handler)

################################################################
# Database Setup (Postgres via Neon)
################################################################

app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DB_URI")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

print("Using DB URI:", app.config["SQLALCHEMY_DATABASE_URI"])

################################################################
# Models
################################################################
# Load a Whisper model once (options: "tiny", "base", "small", etc.)
model = whisper.load_model("base")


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
    # Now nullable=True so it's optional
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(50), default="active")
    audio_path = db.Column(db.String(255), nullable=True)
    duration = db.Column(db.Integer, nullable=True)
    is_test_session = db.Column(db.Boolean, default=False)


class AudioChunk(db.Model):
    __tablename__ = "audio_chunk"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer,
                           db.ForeignKey("session.id"),
                           nullable=False)
    sequence_number = db.Column(db.Integer, nullable=False)
    chunk_data = db.Column(db.LargeBinary, nullable=False)
    processed = db.Column(db.Boolean, default=False)

    # ADD THIS:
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
    scope=[
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/userinfo.profile",
    ],
    redirect_url="/google_login_callback",
)
app.register_blueprint(google_bp, url_prefix="/api/oauth")


@app.route("/google_login_callback")
def google_login_callback():
    # If user is not authorized, redirect to google login
    if not google.authorized:
        return redirect(url_for("google.login"))

    # Fetch user info from Google
    resp = google.get("/oauth2/v2/userinfo")
    if not resp.ok:
        return "Failed to fetch user info from Google", 400

    data = resp.json()
    google_id = data["id"]
    email = data.get("email", None)
    name = data.get("name", "")

    # Check if user with this google_id already exists
    user = User.query.filter_by(google_id=google_id).first()
    if not user:
        # If new, create
        user = User(google_id=google_id, email=email, name=name)
        db.session.add(user)
        db.session.commit()

    # Store user_id in session
    session["user_id"] = user.id
    return redirect("/")  # back to React front-end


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
# Load Google Credentials for Speech
################################################################

encoded_credentials = os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")
if not encoded_credentials:
    raise Exception("GOOGLE_APPLICATION_CREDENTIALS_JSON is not set.")

credentials_json = base64.b64decode(encoded_credentials).decode("utf-8")
credentials_dict = json.loads(credentials_json)
credentials = service_account.Credentials.from_service_account_info(
    credentials_dict)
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


def save_session_audio(user_id, audio_blob, is_test=False):
    """Save full audio file and create a session record."""
    # Create a new session
    new_session = Session(user_id=user_id, is_test_session=is_test)
    db.session.add(new_session)
    db.session.flush()  # Get the session ID without committing

    # Create directory for session audio if it doesn't exist
    SESSION_AUDIO_DIR = os.path.join(UPLOAD_DIR, "session_audio")
    if not os.path.exists(SESSION_AUDIO_DIR):
        os.makedirs(SESSION_AUDIO_DIR)

    # Save the full audio file
    raw_path = os.path.join(SESSION_AUDIO_DIR,
                            f"session_{new_session.id}_audio.webm")
    with open(raw_path, "wb") as f:
        f.write(audio_blob)

    # Update session with file path
    new_session.audio_path = raw_path

    # Get audio duration
    try:
        result = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", raw_path
        ],
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,
                                text=True)
        duration = int(float(result.stdout.strip()))
        new_session.duration = duration
    except Exception as e:
        app.logger.error(f"Error getting audio duration: {str(e)}")

    db.session.commit()

    # Save audio blob chunks in the database
    save_audio_chunks(new_session.id, audio_blob)

    # Limit sessions to 5 most recent per user
    cleanup_old_sessions(user_id)

    return new_session, raw_path


def save_audio_chunks(session_id, audio_blob):
    """Save audio into chunks in the database for the given session."""
    # Divide the audio blob into chunks of a reasonable size (e.g., 1MB)
    chunk_size = 1024 * 1024  # 1MB
    total_chunks = (len(audio_blob) + chunk_size - 1) // chunk_size

    app.logger.info(
        f"Saving audio in {total_chunks} chunks for session {session_id}")

    for i in range(total_chunks):
        start = i * chunk_size
        end = min(start + chunk_size, len(audio_blob))
        chunk_data = audio_blob[start:end]

        # Create and save the audio chunk
        audio_chunk = AudioChunk(session_id=session_id,
                                 sequence_number=i,
                                 chunk_data=chunk_data,
                                 processed=False)
        db.session.add(audio_chunk)

    db.session.commit()
    app.logger.info(
        f"Successfully saved {total_chunks} audio chunks for session {session_id}"
    )


def cleanup_old_sessions(user_id):
    """Keep only the 5 most recent sessions per user."""
    sessions = Session.query.filter_by(user_id=user_id).order_by(
        Session.created_at.desc()).all()

    if len(sessions) > 5:
        app.logger.info(
            f"Cleaning up old sessions for user {user_id}. Found {len(sessions)} sessions, keeping 5."
        )
        for old_session in sessions[5:]:
            # Delete the audio file
            if old_session.audio_path and os.path.exists(
                    old_session.audio_path):
                try:
                    os.remove(old_session.audio_path)
                    app.logger.info(
                        f"Removed audio file: {old_session.audio_path}")
                except Exception as e:
                    app.logger.error(
                        f"Error removing old session audio: {str(e)}")

            # Delete associated chunks
            chunk_count = AudioChunk.query.filter_by(
                session_id=old_session.id).count()
            AudioChunk.query.filter_by(session_id=old_session.id).delete()
            app.logger.info(
                f"Deleted {chunk_count} audio chunks for session {old_session.id}"
            )

            # Delete the session
            db.session.delete(old_session)
            app.logger.info(f"Deleted session {old_session.id}")

        db.session.commit()
        app.logger.info("Cleanup completed successfully")


def convert_to_wav(input_file_path, output_file_path):
    # First check if the input file has audio
    probe_command = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=codec_name",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        input_file_path,
    ]
    try:
        result = subprocess.run(probe_command,
                                check=True,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,
                                text=True)
        audio_codec = result.stdout.strip()
        if not audio_codec:
            app.logger.error(f"No audio stream found in {input_file_path}")
            raise Exception("No audio stream found in the uploaded file")
        app.logger.info(f"Detected audio codec: {audio_codec}")
    except subprocess.CalledProcessError as e:
        app.logger.error(f"FFprobe error: {e.stderr}")
        raise Exception(f"Unable to analyze audio file: {e.stderr}")

    # Convert to WAV with proper audio settings
    command = [
        "ffmpeg",
        "-y",
        "-i",
        input_file_path,
        "-ar",
        "16000",  # 16kHz sample rate
        "-ac",
        "1",  # mono
        "-c:a",
        "pcm_s16le",  # 16-bit PCM
        output_file_path,
    ]
    try:
        result = subprocess.run(command,
                                check=True,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        app.logger.debug(result.stdout.decode())
        app.logger.debug(result.stderr.decode())
    except subprocess.CalledProcessError as e:
        app.logger.error(f"FFmpeg error: {e.stderr.decode()}")
        raise e


def split_audio_file(file_path, chunk_duration=240):
    """Split audio file into chunks of specified duration (default 240s = 4min)."""

    CHUNKS_DIR = os.path.join(UPLOAD_DIR, "chunks")
    if not os.path.exists(CHUNKS_DIR):
        os.makedirs(CHUNKS_DIR)

    # Get audio duration
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", file_path
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        duration = float(result.stdout.strip())
        app.logger.info(f"Audio duration: {duration} seconds")
    except ValueError:
        app.logger.error(
            f"Could not determine audio duration: {result.stderr}")
        return [file_path]  # fallback: return the single file

    if duration <= chunk_duration:
        return [file_path]

    num_chunks = math.ceil(duration / chunk_duration)
    app.logger.info(f"Splitting audio into {num_chunks} chunks")

    chunk_files = []
    for i in range(num_chunks):
        start_time = i * chunk_duration
        output_file = os.path.join(CHUNKS_DIR, f"chunk_{i}.wav")

        if i == num_chunks - 1:
            # last chunk
            duration_left = duration - start_time
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                file_path,
                "-ss",
                str(start_time),
                "-t",
                str(duration_left),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                output_file,
            ]
        else:
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                file_path,
                "-ss",
                str(start_time),
                "-t",
                str(chunk_duration),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                output_file,
            ]

        try:
            subprocess.run(cmd,
                           check=True,
                           stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
            chunk_files.append(output_file)
        except subprocess.CalledProcessError as e:
            app.logger.error(f"Error splitting audio chunk {i}: {e.stderr}")

    return chunk_files


def transcribe_audio(file_path):
    """Transcribes audio file, splitting into chunks if needed for API limits."""
    chunk_files = split_audio_file(file_path)
    app.logger.info(f"Processing {len(chunk_files)} audio chunks")

    combined_transcription = ""
    detected_lang_code = "en"  # default

    for i, chunk_path in enumerate(chunk_files):
        app.logger.info(f"Transcribing chunk {i+1}/{len(chunk_files)}")

        # Check file size
        file_size = os.path.getsize(chunk_path) / (1024 * 1024)  # MB
        compressed_path = chunk_path

        app.logger.info(f"Chunk {i+1} size: {file_size:.2f} MB")

        # OpenAI limit ~25MB; if >20MB, compress
        if file_size > 20:
            compressed_path = f"{chunk_path}.compressed.wav"
            compress_cmd = [
                "ffmpeg",
                "-y",
                "-i",
                chunk_path,
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "libvorbis",
                "-q:a",
                "2",
                compressed_path,
            ]
            try:
                result = subprocess.run(compress_cmd,
                                        check=True,
                                        stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE)
                compressed_size = os.path.getsize(compressed_path) / (1024 *
                                                                      1024)
                app.logger.info(
                    f"Compressed chunk {i+1} from {file_size:.2f}MB to {compressed_size:.2f}MB"
                )
                if compressed_size > 25:
                    # try higher compression
                    higher_compress_path = f"{chunk_path}.higher_compressed.wav"
                    higher_compress_cmd = [
                        "ffmpeg",
                        "-y",
                        "-i",
                        chunk_path,
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        "-c:a",
                        "libvorbis",
                        "-q:a",
                        "0",
                        higher_compress_path,
                    ]
                    subprocess.run(higher_compress_cmd,
                                   check=True,
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
                    higher_compressed_size = os.path.getsize(
                        higher_compress_path) / (1024 * 1024)
                    app.logger.info(
                        f"Further compressed chunk {i+1} to {higher_compressed_size:.2f}MB"
                    )
                    if higher_compressed_size < compressed_size:
                        compressed_path = higher_compress_path
                    else:
                        if os.path.exists(higher_compress_path):
                            os.remove(higher_compress_path)
            except Exception as e:
                app.logger.warning(f"Could not compress chunk {i+1}: {str(e)}")
                compressed_path = chunk_path  # fallback

        headers = {
            "Authorization": f"Bearer {api_key}",
        }

        try:
            with open(compressed_path, "rb") as audio_file:
                audio_data = audio_file.read()

            files = {
                "file":
                (os.path.basename(compressed_path), audio_data, "audio/wav")
            }
            data = {"model": "whisper-1", "response_format": "verbose_json"}

            response = requests.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers=headers,
                files=files,
                data=data,
                timeout=300)

            app.logger.info(
                f"Chunk {i+1}/{len(chunk_files)} API response status: {response.status_code}"
            )
            if response.status_code == 200:
                try:
                    data = response.json()
                    if not data.get("text") or data.get("text").strip() == "":
                        app.logger.error(
                            f"API returned empty transcription for chunk {i+1}"
                        )
                        combined_transcription += f" [No speech detected in part {i+1}] "
                        continue

                    if i == 0:
                        # set detected_lang_code if provided
                        lang = data.get("language", "english").lower()
                        language_mapping = {
                            "english": "en",
                            "dutch": "nl",
                            "spanish": "es",
                            "french": "fr",
                            "german": "de",
                            "italian": "it",
                            "portuguese": "pt",
                            "japanese": "ja",
                            "korean": "ko",
                            "chinese": "zh",
                        }
                        detected_lang_code = language_mapping.get(lang, "en")

                    chunk_text = data.get("text", "")
                    combined_transcription += chunk_text + " "
                except Exception as e:
                    app.logger.error(
                        f"Error parsing OpenAI response for chunk {i+1}: {str(e)}"
                    )
                    combined_transcription += f" [Error parsing API response in part {i+1}] "
            else:
                error_msg = f"API returned status code {response.status_code}"
                try:
                    error_data = response.json()
                    if 'error' in error_data:
                        error_msg += f": {error_data['error'].get('message', '')}"
                except:
                    if response.content:
                        error_msg += f": {response.content.decode('utf-8', errors='replace')[:200]}"
                app.logger.error(
                    f"Error transcribing chunk {i+1}: {error_msg}")
                combined_transcription += f" [Error transcribing part {i+1}] "
        except Exception as e:
            app.logger.error(f"Error transcribing chunk {i+1}: {str(e)}")
            app.logger.error(f"Exception details: {traceback.format_exc()}")
            combined_transcription += f" [Error transcribing part {i+1}] "

        # Clean up chunk/compressed files if not the original
        if chunk_path != file_path:
            try:
                os.remove(chunk_path)
                if compressed_path != chunk_path and os.path.exists(
                        compressed_path):
                    os.remove(compressed_path)
            except Exception as e:
                app.logger.warning(
                    f"Could not remove chunk file {chunk_path}: {str(e)}")

    app.logger.info(
        f"Completed transcription, detected language: {detected_lang_code}")
    return combined_transcription.strip(), detected_lang_code


def chunk_transcription(transcription, CHUNK_SIZE=10):
    """Splits transcription into chunks for API limits."""
    return [
        transcription[i:i + CHUNK_SIZE]
        for i in range(0, len(transcription), CHUNK_SIZE)
    ]


def send_openai_request(transcription, header, lang_code):
    """Sends a request to GPT to transform the transcription for a given section header."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    prompt = f"""
I want you to act as a meeting assistant. Based on the following transcription of a meeting, please generate the content for the section titled '{header}'. The content should be appropriate for that section and derived from the transcription.

Your response should be in the same language as the transcription.

Please provide only the content for the section '{header}', without including the header itself.

Transcription:
{transcription}
"""

    request_body = {
        "model":
        "gpt-4",
        "messages": [
            {
                "role":
                "system",
                "content":
                ("You are a helpful assistant that generates content "
                 "for given sections based on a transcription."),
            },
            {
                "role": "user",
                "content": prompt
            },
        ],
        "max_tokens":
        2048,
    }

    response = requests.post("https://api.openai.com/v1/chat/completions",
                             headers=headers,
                             json=request_body)
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


################################################################
# Chunked Recording Endpoints (New)
################################################################


def transcribe_single_chunk(file_path):
    """
    Transcribe a single short audio file with OpenAI Whisper. 
    Returns just the text (no language detection needed unless you want it).
    Includes compression if file > 20MB.
    """
    try:
        file_size = os.path.getsize(file_path) / (1024 * 1024)  # MB
        compressed_path = file_path

        # If >20MB, compress
        if file_size > 20:
            compressed_path = f"{file_path}.compressed.wav"
            compress_cmd = [
                "ffmpeg",
                "-y",
                "-i",
                file_path,
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "libvorbis",
                "-q:a",
                "2",
                compressed_path,
            ]
            try:
                subprocess.run(compress_cmd,
                               check=True,
                               stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)
                compressed_size = os.path.getsize(compressed_path) / (1024 *
                                                                      1024)
                app.logger.info(
                    f"Compressed chunk from {file_size:.2f}MB to {compressed_size:.2f}MB"
                )

                # If still >25MB, try higher compression
                if compressed_size > 25:
                    higher_compress_path = f"{file_path}.higher_compressed.wav"
                    higher_compress_cmd = [
                        "ffmpeg",
                        "-y",
                        "-i",
                        file_path,
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        "-c:a",
                        "libvorbis",
                        "-q:a",
                        "0",
                        higher_compress_path,
                    ]
                    subprocess.run(higher_compress_cmd,
                                   check=True,
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
                    higher_compressed_size = os.path.getsize(
                        higher_compress_path) / (1024 * 1024)
                    app.logger.info(
                        f"Further compressed chunk to {higher_compressed_size:.2f}MB"
                    )
                    if higher_compressed_size < compressed_size:
                        compressed_path = higher_compress_path
                    else:
                        if os.path.exists(higher_compress_path):
                            os.remove(higher_compress_path)

            except Exception as e:
                app.logger.warning(f"Could not compress chunk: {str(e)}")
                compressed_path = file_path  # fallback

        headers = {"Authorization": f"Bearer {api_key}"}
        with open(compressed_path, "rb") as audio_file:
            audio_data = audio_file.read()

        files = {
            "file":
            (os.path.basename(compressed_path), audio_data, "audio/wav")
        }
        data = {"model": "whisper-1", "response_format": "verbose_json"}

        response = requests.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers=headers,
            files=files,
            data=data,
            timeout=300)

        if response.status_code == 200:
            resp_data = response.json()
            text = resp_data.get("text", "")
            if not text.strip():
                return "[No speech detected]"
            return text.strip()
        else:
            error_msg = f"OpenAI API error, status={response.status_code}"
            try:
                err_data = response.json()
                if "error" in err_data:
                    error_msg += f": {err_data['error'].get('message', '')}"
            except:
                pass
            app.logger.error(error_msg)
            return "[Error transcribing chunk]"

    except Exception as e:
        app.logger.error(
            f"Exception during single-chunk transcription: {str(e)}")
        app.logger.error(traceback.format_exc())
        return "[Error transcribing chunk]"


@app.route("/api/create_session", methods=["POST"])
def create_session():
    """
    Creates a new session (optionally tied to a user, but user_id can be None).
    """
    # Grab user_id if present, but not required
    user_id = session.get("user_id")

    # Create a new session with or without a logged-in user
    new_session = Session(user_id=user_id, status="active")
    db.session.add(new_session)
    db.session.commit()

    return jsonify({"session_id": new_session.id}), 200


@app.route("/api/upload_audio_chunk/<int:session_id>", methods=["POST"])
def upload_audio_chunk(session_id):
    """
    Receives an audio chunk (webm/ogg/etc.), saves it locally AND stores
    chunk_data in the DB as well. Then it converts that chunk to WAV,
    sends it to Whisper for immediate transcription, and returns the
    single-chunk transcription as "transcriptionchunk".
    Also updates the AudioChunk row with the transcription text.
    """
    # First, confirm the session actually exists
    db_session = Session.query.filter_by(id=session_id).first()
    if not db_session:
        return jsonify({"error": "Session not found"}), 404

    if "chunk" not in request.files:
        return jsonify({"error": "No 'chunk' file provided"}), 400

    chunk_file = request.files["chunk"]
    chunk_data = chunk_file.read()

    # Determine sequence_number by looking at last chunk
    last_chunk = (AudioChunk.query.filter_by(session_id=session_id).order_by(
        AudioChunk.sequence_number.desc()).first())
    next_seq = (last_chunk.sequence_number + 1) if last_chunk else 0

    # ==============================
    # 1) SAVE LOCALLY TO DISK
    # ==============================
    chunk_dir = os.path.join(UPLOAD_DIR, f"session_{session_id}_chunks")
    os.makedirs(chunk_dir, exist_ok=True)

    chunk_filename = f"chunk_{next_seq}.webm"
    chunk_path = os.path.join(chunk_dir, chunk_filename)

    with open(chunk_path, "wb") as f:
        f.write(chunk_data)

    # ==============================
    # 2) STORE IN DATABASE
    # ==============================
    new_chunk = AudioChunk(
        session_id=session_id,
        sequence_number=next_seq,
        chunk_data=chunk_data,
        processed=False,
        # We'll fill in transcription_text below
        transcription_text=None,
    )
    db.session.add(new_chunk)
    db.session.commit()

    # ==============================
    # 3) CONVERT TO WAV & TRANSCRIBE
    # ==============================
    wav_filename = f"chunk_{next_seq}.wav"
    wav_path = os.path.join(chunk_dir, wav_filename)

    try:
        convert_to_wav(chunk_path, wav_path)
    except Exception as e:
        app.logger.error(f"Error converting chunk to WAV: {str(e)}")
        return jsonify({
            "success": True,
            "message":
            f"Chunk {next_seq} saved locally and in DB, but error converting to WAV.",
            "local_path": chunk_path,
            "transcriptionchunk": "[Error in WAV conversion]"
        }), 200

    # Transcribe this single WAV chunk
    transcription_text = transcribe_single_chunk(wav_path)

    # 4) Update the AudioChunk record with the transcription text
    new_chunk.transcription_text = transcription_text
    db.session.commit()

    return jsonify({
        "success": True,
        "message": f"Chunk {next_seq} saved locally and in DB.",
        "local_path": chunk_path,
        "transcriptionchunk": transcription_text
    }), 200


################################################################
# API Endpoints (Old)
################################################################


def recombine_notules(notules_list: List[List[dict]]) -> str:
    """
    Uses GPT to recombine all chunk-level notules (sections) into a single cohesive notule.
    Each item in notules_list is a list of section dicts for one chunk.
    """
    import json
    chunks_json = json.dumps(notules_list, indent=2)

    combine_prompt = f"""
We have multiple chunks of meeting notes, each chunk is a list of sections with headers and text.
Please combine all these chunk-level notes into one cohesive set of meeting notes, ensuring no duplication and maintaining a logical flow.

Here are the chunk-level notes in JSON:
{chunks_json}

Return a final single consolidated text.
"""

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    request_body = {
        "model":
        "gpt-4",
        "messages": [
            {
                "role":
                "system",
                "content":
                "You are a meeting assistant that merges chunk-level notes into a final cohesive set of meeting notes."
            },
            {
                "role": "user",
                "content": combine_prompt
            },
        ],
        "max_tokens":
        2048,
    }
    response = requests.post("https://api.openai.com/v1/chat/completions",
                             headers=headers,
                             json=request_body)
    response.raise_for_status()
    final_content = response.json()["choices"][0]["message"]["content"]
    return final_content.strip()


@app.route("/api/process_audio", methods=["POST"])
def process_audio():
    raw_path = None
    wav_path = None

    try:
        app.logger.info("POST /api/process_audio")
        if "audio" not in request.files:
            return jsonify({"error": "No audio file provided"}), 400

        file = request.files["audio"]
        is_test = request.form.get("is_test") == "true"
        user_id = session.get("user_id")

        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        temp_path = os.path.join(UPLOAD_DIR, f"temp_audio_{timestamp}.webm")
        file.save(temp_path)

        # Read file to store it in DB if logged in
        with open(temp_path, "rb") as f:
            audio_blob = f.read()

        if user_id:
            db_session, raw_path = save_session_audio(user_id, audio_blob,
                                                      is_test)
        else:
            raw_path = temp_path

        app.logger.info(f"Saved raw file as {raw_path}")
        file_size_mb = os.path.getsize(raw_path) / (1024 * 1024)
        app.logger.info(f"Raw file size: {file_size_mb:.2f} MB")

        # Convert to WAV
        wav_path = os.path.join(UPLOAD_DIR, f"received_audio_{timestamp}.wav")
        convert_to_wav(raw_path, wav_path)
        app.logger.info(f"Converted file to WAV: {wav_path}")
        wav_size_mb = os.path.getsize(wav_path) / (1024 * 1024)
        app.logger.info(f"WAV file size: {wav_size_mb:.2f} MB")

        # 1) Transcribe the WAV
        transcription, lang_code = transcribe_audio(wav_path)

        # 2) Chunk if it’s huge
        def calculate_token_count(transcript):
            """
            Counts number of tokens in the transcription
            """
            tokenizer = tiktoken.get_encoding("cl100k_base")

            # If transcript is a list, join it into a single string
            if isinstance(transcript, list):
                transcript = "".join(transcript)

            return len(tokenizer.encode(transcript))

        token_limit = 150
        token_count = calculate_token_count(transcription)
        if token_count > token_limit:
            transcription_chunks = chunk_transcription(transcription)
        else:
            transcription_chunks = [transcription]

        # 3) Prepare headers
        headers_json = request.form.get("headers")
        if headers_json:
            headers_list = json.loads(headers_json)
        else:
            headers_list = []

        if not headers_list:
            # Provide default headers if none are given
            headers_list = [
                "Key Points", "Action Items", "Summary", "Transcript"
            ]

        # 4) Generate notules for each chunk
        notules_list = []
        for i, chunk_text in enumerate(transcription_chunks, start=1):
            app.logger.info(
                f"Processing chunk {i} of {len(transcription_chunks)}")

            # Skip empty chunk
            if not chunk_text.strip():
                notules_list.append([{"header": "Empty", "text": ""}])
                continue

            # For this chunk, generate text for each requested header
            chunk_sections = []
            for header in headers_list:
                try:
                    text_for_section = send_openai_request(
                        chunk_text, header, lang_code)
                    chunk_sections.append({
                        "header": header,
                        "text": text_for_section
                    })
                except Exception as e_section:
                    app.logger.error(
                        f"Error generating content for header '{header}': {str(e_section)}"
                    )
                    chunk_sections.append({
                        "header": header,
                        "text": f"Error: {str(e_section)}"
                    })

            notules_list.append(chunk_sections)

        # 5) If multiple chunks, recombine them into one final note
        if len(notules_list) > 1:
            final_notule_text = recombine_notules(notules_list)
            # Return a single final section
            sections = [{
                "header": "FinalCombinedNotule",
                "text": final_notule_text
            }]
        else:
            # Only one chunk => no need to recombine
            sections = notules_list[0]

        # Cleanup
        try:
            if raw_path and os.path.exists(raw_path) and raw_path != temp_path:
                os.remove(raw_path)
            if wav_path and os.path.exists(wav_path):
                os.remove(wav_path)
            if temp_path and os.path.exists(
                    temp_path) and temp_path != raw_path:
                os.remove(temp_path)

            chunks_dir = os.path.join(UPLOAD_DIR, "chunks")
            if os.path.exists(chunks_dir):
                for chunk_file in os.listdir(chunks_dir):
                    if chunk_file.startswith("chunk_"):
                        try:
                            os.remove(os.path.join(chunks_dir, chunk_file))
                        except Exception as clean_err:
                            app.logger.warning(
                                f"Could not remove chunk file {chunk_file}: {str(clean_err)}"
                            )
        except Exception as cleanup_error:
            app.logger.warning(f"Error during cleanup: {str(cleanup_error)}")

        # Final response
        return jsonify({"sections": sections, "language": lang_code})

    except Exception as e:
        app.logger.error(f"Error processing audio: {str(e)}")
        app.logger.error(f"Traceback: {traceback.format_exc()}")
        try:
            if raw_path and os.path.exists(raw_path):
                os.remove(raw_path)
            if wav_path and os.path.exists(wav_path):
                os.remove(wav_path)
        except:
            pass

        return jsonify({
            "error": "An error occurred during audio processing.",
            "details": str(e),
            "traceback": traceback.format_exc(),
        }), 500


@app.route("/api/generate_docx", methods=["POST"])
def generate_docx():
    try:
        data = request.get_json()
        app.logger.info(f"POST /api/generate_docx with data: {data}")

        document_content = data["documentContent"]
        currentDate = datetime.now().strftime("%d-%m-%Y")

        doc = Document()
        style = doc.styles["Normal"]
        font = style.font
        font.name = "Arial"
        font.size = Pt(12)

        soup = BeautifulSoup(document_content, "html.parser")

        for element in soup.recursiveChildGenerator():
            if isinstance(element, NavigableString):
                continue
            elif element.name == "h1":
                doc.add_heading(element.get_text(), level=1)
            elif element.name in ["h2"]:
                doc.add_heading(element.get_text(), level=2)
            elif element.name in ["h3", "b", "strong"]:
                doc.add_heading(element.get_text(), level=3)
            elif element.name == "p":
                doc.add_paragraph(element.get_text())
            elif element.name == "br":
                doc.add_paragraph("")

        doc_io = io.BytesIO()
        doc.save(doc_io)
        doc_io.seek(0)

        return send_file(
            doc_io,
            mimetype=
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            as_attachment=True,
            download_name=f"MeetingMemo_{currentDate}.docx",
        )
    except Exception as e:
        app.logger.error(f"Error generating DOCX: {str(e)}")
        traceback.print_exc()
        return jsonify({
            "error": "An error occurred generating the DOCX file.",
            "details": str(e),
            "traceback": traceback.format_exc(),
        }), 500


def extract_text_from_pdf(file_path):
    import PyPDF2
    text = ""
    with open(file_path, "rb") as f:
        reader = PyPDF2.PdfReader(f)
        for page_num in range(len(reader.pages)):
            text += reader.pages[page_num].extract_text()
    return text


def extract_text_from_docx(file_path):
    from docx import Document as DocxDocument
    doc = DocxDocument(file_path)
    return "\n".join(para.text for para in doc.paragraphs)


def process_text_with_headers(extracted_text):
    """Ask GPT to identify headers and wrap them in HTML tags."""
    try:
        max_chunk_size = 12000
        text_length = len(extracted_text)
        num_chunks = math.ceil(text_length / max_chunk_size)
        chunks = [
            extracted_text[i * max_chunk_size:(i + 1) * max_chunk_size]
            for i in range(num_chunks)
        ]
        processed_chunks = []

        for chunk in chunks:
            prompt = f"""
Please process the following text:

1. Identify all the headers (lines that are bold or indicate new sections).
2. Wrap each header with <b>...</b>.
3. Wrap each paragraph with <p>...</p>.
4. For lists, wrap items with <li> inside <ul> or <ol>.
5. Ensure consistent readable spacing.

Text:
{chunk}

Output ONLY the modified text with <b> for headers, <p> for paragraphs, <ul>/<li> or <ol>/<li> for lists. No extra explanation.
"""
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            req_body = {
                "model": "gpt-4",
                "messages": [{
                    "role": "user",
                    "content": prompt
                }],
                "temperature": 0,
                "max_tokens": 4096,
            }

            r = requests.post("https://api.openai.com/v1/chat/completions",
                              headers=headers,
                              json=req_body)
            r.raise_for_status()
            result = r.json()["choices"][0]["message"]["content"]
            processed_chunks.append(result.strip())

        return "\n".join(processed_chunks)

    except Exception as e:
        app.logger.error(f"Error processing text with headers: {str(e)}")
        raise e


@app.route("/api/upload_document", methods=["POST"])
def upload_document():
    try:
        app.logger.info("POST /api/upload_document")
        if "document" not in request.files:
            return jsonify({"error": "No document file provided"}), 400

        file = request.files["document"]
        filename = file.filename
        file_path = os.path.join(UPLOAD_DIR, filename)
        file.save(file_path)

        if filename.lower().endswith(".pdf"):
            extracted_text = extract_text_from_pdf(file_path)
        elif filename.lower().endswith(".docx"):
            extracted_text = extract_text_from_docx(file_path)
        else:
            return jsonify({"error": "Unsupported file type"}), 400

        # Remove the file after extraction
        os.remove(file_path)

        # Process text with headers
        processed_text = process_text_with_headers(extracted_text)

        return jsonify({
            "extractedText": extracted_text,
            "processedText": processed_text
        })
    except Exception as e:
        app.logger.error(f"Error processing document: {str(e)}")
        traceback.print_exc()
        return jsonify({
            "error": "An error occurred during document processing.",
            "details": str(e),
            "traceback": traceback.format_exc(),
        }), 500


@app.route("/api/backend_logs", methods=["GET"])
def get_backend_logs():
    return jsonify(log_messages)


# --- KEEP THIS SINGLE VERSION ONLY. Removed the duplicate route. ---
@app.route("/api/process_session_audio/<int:session_id>", methods=["POST"])
def process_session_audio(session_id):
    # Get session by ID without requiring login
    db_session = Session.query.filter_by(id=session_id).first()
    if not db_session:
        return jsonify({"error": "Session not found"}), 404

    if not db_session.audio_path or not os.path.exists(db_session.audio_path):
        return jsonify({"error": "Audio file not found"}), 404

    try:
        # Convert to WAV format
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        wav_path = os.path.join(UPLOAD_DIR,
                                f"session_{session_id}_{timestamp}.wav")
        convert_to_wav(db_session.audio_path, wav_path)

        # Transcribe
        transcription, lang_code = transcribe_audio(wav_path)

        # Headers
        headers_json = request.json.get("headers")
        if headers_json:
            headers_list = headers_json
        else:
            headers_list = [
                "Key Points", "Action Items", "Summary", "Transcript"
            ]

        # Generate content for each section
        sections = []
        for header in headers_list:
            try:
                text_for_section = send_openai_request(transcription, header,
                                                       lang_code)
                sections.append({"header": header, "text": text_for_section})
            except Exception as section_error:
                app.logger.error(
                    f"Error generating content for header '{header}': {str(section_error)}"
                )
                sections.append({
                    "header":
                    header,
                    "text":
                    f"Error generating content: {str(section_error)}"
                })

        # Clean up the temp WAV
        if os.path.exists(wav_path):
            os.remove(wav_path)

        return jsonify({"sections": sections, "language": lang_code})

    except Exception as e:
        app.logger.error(f"Error processing session audio: {str(e)}")
        return jsonify({
            "error": "An error occurred during audio processing.",
            "details": str(e),
            "traceback": traceback.format_exc(),
        }), 500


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

    memos = (MeetingMemo.query.filter_by(user_id=user_id).order_by(
        MeetingMemo.created_at.desc()).all())

    result = []
    for m in memos:
        result.append({
            "id": m.id,
            "created_at": m.created_at.isoformat(),
            "content": m.content,
        })
    return jsonify(result)


################################################################
# Socket.IO Handlers for Live Transcription
################################################################

# Keep track of client sessions
clients = {}


@socketio.on("connect")
def on_connect():
    sid = request.sid
    print(f"Client connected: {sid}")
    clients[sid] = {
        "audio_buffer": bytearray(),  # store raw PCM
        "transcribe": False,
        "sample_rate": 16000,  # default or from user
        "thread": None,
    }


@socketio.on("disconnect")
def on_disconnect():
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

    # Start background thread if not already
    if not clients[sid]["thread"]:
        t = socketio.start_background_task(transcribe_loop, sid)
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
    if sid not in clients:
        return
    if not clients[sid]["transcribe"]:
        return
    # data is raw int16 samples from browser
    clients[sid]["audio_buffer"].extend(data)


def transcribe_loop(sid):
    """
    Continuously check the audio_buffer. 
    Whenever we have >= ~2s of audio, transcribe with Whisper.
    """
    print(f"[{sid}] transcribe_loop started")
    while True:
        if sid not in clients or not clients[sid]["transcribe"]:
            print(f"[{sid}] transcribe_loop stopping")
            break

        # If we have 2 seconds of audio at sample_rate
        sample_rate = clients[sid]["sample_rate"]
        bytes_per_second = sample_rate * 2  # mono 16-bit => 2 bytes/frame
        chunk_size = bytes_per_second * 2  # 2 seconds of audio

        if len(clients[sid]["audio_buffer"]) >= chunk_size:
            # Slice off chunk_size
            raw_data = clients[sid]["audio_buffer"][:chunk_size]
            del clients[sid]["audio_buffer"][:chunk_size]

            # Convert PCM -> WAV in memory
            wav_bytes = pcm_to_wav(raw_data, sample_rate)

            # Whisper transcribe
            try:
                result = model.transcribe(io.BytesIO(wav_bytes), fp16=False)
                text = result.get("text", "").strip()
                print(f"[{sid}] Whisper partial: {text}")
                # Send partial transcript to user
                socketio.emit("whisper_transcript", {
                    "text": text,
                    "is_final": True
                },
                              room=sid)
            except Exception as e:
                print(f"[{sid}] Whisper error: {e}")
        else:
            time.sleep(0.25)  # Wait until more data arrives

    print(f"[{sid}] transcribe_loop exited")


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


@app.route("/")
def index():
    return "Socket.IO server running"


################################################################
# Socket.IO Handlers for Live Transcription
################################################################

# clients = {}

# def audio_generator(sid):
#     app.logger.info(f"Audio generator started for sid: {sid}")
#     buffer_size = 0
#     max_buffer_size = 1024 * 1024 * 5  # ~5MB max in-memory buffer

#     while clients[sid]["transcribe"]:
#         if clients[sid]["audio_stream"]:
#             if buffer_size > max_buffer_size and len(
#                     clients[sid]["audio_stream"]) > 10:
#                 app.logger.warning(
#                     f"Buffer overflow for sid {sid}, dropping older chunks")
#                 clients[sid]["audio_stream"] = clients[sid]["audio_stream"][
#                     -5:]

#             chunk = clients[sid]["audio_stream"].pop(0)
#             buffer_size += len(chunk) if hasattr(chunk, '__len__') else 0
#             yield chunk
#         else:
#             time.sleep(0.1)

# def requests_generator(sid, end_time):
#     for chunk in audio_generator(sid):
#         if not clients[sid]["transcribe"]:
#             break
#         if time.time() > end_time:
#             break
#         yield speech.StreamingRecognizeRequest(audio_content=chunk)

# def recognize(sid, base_streaming_config):
#     app.logger.info(f"Starting chunked recognize function for sid: {sid}")
#     reconnect_attempts = 0
#     max_reconnect_attempts = 5

#     while True:
#         if not clients[sid]["transcribe"]:
#             break

#         # ~3 minutes per chunk
#         chunk_duration = 3 * 60
#         end_time = time.time() + chunk_duration

#         try:
#             responses = speech_client.streaming_recognize(
#                 base_streaming_config, requests_generator(sid, end_time))
#             app.logger.info(
#                 f"Streaming recognition chunk started for sid: {sid}")
#             reconnect_attempts = 0

#             for response in responses:
#                 if not response.results:
#                     continue
#                 result = response.results[0]
#                 transcript = result.alternatives[0].transcript
#                 is_final = result.is_final
#                 app.logger.info(
#                     f"Transcription for sid {sid}: {transcript} (final={is_final})"
#                 )
#                 socketio.emit(
#                     "transcription",
#                     {
#                         "text": transcript,
#                         "is_final": is_final
#                     },
#                     room=sid,
#                 )
#         except Exception as e:
#             app.logger.error(
#                 f"Error in streaming recognition for sid {sid}: {e}")
#             reconnect_attempts += 1
#             if reconnect_attempts >= max_reconnect_attempts:
#                 app.logger.error(
#                     f"Max reconnection attempts reached for sid {sid}, stopping recognition"
#                 )
#                 break

#             # Clear the buffer
#             if sid in clients and "audio_stream" in clients[sid]:
#                 clients[sid]["audio_stream"] = []

#             time.sleep(2)
#             app.logger.info(
#                 f"Attempting reconnect (#{reconnect_attempts}) for sid {sid}")
#             continue

#     app.logger.info(f"Exiting recognize() loop for sid: {sid}")

# @socketio.on("connect")
# def handle_connect():
#     sid = request.sid
#     app.logger.info(f"Client connected: {sid}")
#     if sid not in clients:
#         clients[sid] = {
#             "transcribe": False,
#             "audio_stream": [],
#             "sample_rate": 44100,
#             "connected": True,
#             "last_activity": time.time()
#         }
#     else:
#         clients[sid]["connected"] = True
#         clients[sid]["last_activity"] = time.time()

# @app.route("/api/recent_sessions", methods=["GET"])
# def get_recent_sessions():
#     user_id = session.get("user_id")

#     # Get the 5 most recent sessions regardless of user
#     if user_id:
#         # If logged in, show user's sessions
#         recent_sessions = Session.query.filter_by(user_id=user_id).order_by(
#             Session.created_at.desc()).limit(5).all()
#     else:
#         # If not logged in, show most recent sessions from any user
#         recent_sessions = Session.query.order_by(
#             Session.created_at.desc()).limit(5).all()

#     result = []
#     for s in recent_sessions:
#         chunk_count = AudioChunk.query.filter_by(session_id=s.id).count()

#         result.append({
#             "id": s.id,
#             "created_at": s.created_at.isoformat(),
#             "status": s.status,
#             "duration": s.duration or 0,
#             "is_test_session": s.is_test_session,
#             "chunk_count": chunk_count
#         })

#     return jsonify(result)

# @socketio.on("start_transcription")
# def handle_start_transcription(data):
#     sid = request.sid
#     app.logger.info(f"Transcription requested for client {sid}")

#     # If the feature flag is set, simply emit a notice and return
#     if DISABLE_GOOGLE_LIVE_TRANSCRIPTION:
#         app.logger.info(
#             f"Google live transcription is disabled. Client {sid} will not receive transcription."
#         )
#         emit("transcription_disabled",
#              {"message": "Live transcription is currently disabled."},
#              room=sid)
#         return

#     if sid not in clients:
#         clients[sid] = {
#             "transcribe": False,
#             "audio_stream": [],
#             "sample_rate": 44100
#         }

#     sample_rate = data.get("sampleRate", 44100)
#     language_code = data.get("languageCode", "en-US")
#     alt_langs = data.get("alternativeLanguages", ["nl-NL", "fr-FR", "es-ES"])

#     clients[sid]["transcribe"] = True
#     clients[sid]["sample_rate"] = sample_rate

#     config = speech.RecognitionConfig(
#         encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
#         sample_rate_hertz=sample_rate,
#         language_code=language_code,
#         alternative_language_codes=alt_langs,
#     )
#     streaming_config = speech.StreamingRecognitionConfig(
#         config=config, interim_results=True, single_utterance=False)

#     threading.Thread(target=recognize, args=(sid, streaming_config)).start()

# @socketio.on("audio_chunk")
# def handle_audio_chunk(data):
#     sid = request.sid
#     if sid not in clients:
#         app.logger.info(f"Auto-adding sid {sid}")
#         clients[sid] = {
#             "transcribe": False,
#             "audio_stream": [],
#             "sample_rate": 44100,
#         }

#     # If live transcription is disabled or transcribe=False, ignore the chunk
#     if DISABLE_GOOGLE_LIVE_TRANSCRIPTION or not clients[sid]["transcribe"]:
#         app.logger.debug(
#             f"Ignoring audio chunk from {sid}, live transcription disabled or transcribe=False."
#         )
#         return

#     max_queue_size = 1000
#     if len(clients[sid]["audio_stream"]) < max_queue_size:
#         clients[sid]["audio_stream"].append(data)
#     else:
#         if len(clients[sid["audio_stream"]) % 100 == 0:
# app.logger.warning(
#     f"Audio chunk queue full for {sid}, skipping chunks")

# @socketio.on("stop_transcription")
# def handle_stop_transcription():
#     sid = request.sid
#     if sid in clients:
#         clients[sid]["transcribe"] = False
#         app.logger.info(f"Transcription stopped for client {sid}")

# @socketio.on("disconnect")
# def handle_disconnect():
#     sid = request.sid
#     app.logger.info(f"Client disconnected: {sid}")
#     if sid in clients:
#         clients[sid]["transcribe"] = False
#         clients[sid]["connected"] = False
#         clients[sid]["audio_stream"] = []

#         def delayed_cleanup(sid):
#             time.sleep(300)  # 5 minutes
#             if sid in clients and not clients[sid]["connected"]:
#                 del clients[sid]
#                 app.logger.info(f"Cleaned up client data for {sid}")

#         threading.Thread(target=delayed_cleanup, args=(sid,)).start()

################################################################
# Client Cleanup and Monitoring
################################################################


def cleanup_inactive_clients():
    """Remove inactive clients to prevent memory leaks."""
    while True:
        time.sleep(300)  # Check every 5 minutes
        current_time = time.time()
        to_remove = []

        for sid, client in list(clients.items()):
            if "last_activity" in client and current_time - client[
                    "last_activity"] > 1800:
                to_remove.append(sid)

        for sid in to_remove:
            if sid in clients:
                del clients[sid]
                app.logger.info(f"Removed inactive client {sid}")

        app.logger.info(f"Active clients: {len(clients)}")


################################################################
# Run
################################################################

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    print(f"Flask is running on port {port}")

    # Start the client cleanup thread
    cleanup_thread = threading.Thread(target=cleanup_inactive_clients,
                                      daemon=True)
    cleanup_thread.start()

    socketio.run(
        app,
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=True,
        allow_unsafe_werkzeug=True,
    )
