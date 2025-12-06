import os
import subprocess
import traceback
import requests
import logging
import json
import math
import time
import base64
from datetime import datetime
import threading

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

# Replit Object Storage
from replit.object_storage import Client as ReplitObjectStoreClient

# For Replit: to ensure HTTPS scheme behind proxy
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv()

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
# Replit Object Store Client
################################################################

################################################################
# Database Setup (Postgres via Neon)
################################################################

app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DB_URI")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

################################################################
# Models
################################################################

################################################################
# Replit Object Store Client
################################################################

object_store = ReplitObjectStoreClient()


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
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(50),
                       default="active")  # active, completed, error
    duration = db.Column(db.Integer, nullable=True)
    is_test_session = db.Column(db.Boolean, default=False)

    # Replit Object Store references
    audio_key = db.Column(db.String(255),
                          nullable=True)  # e.g., "session_13_full_audio.webm"
    transcription_key = db.Column(
        db.String(255), nullable=True)  # e.g., "session_13_transcript.txt"


class AudioChunk(db.Model):
    __tablename__ = "audio_chunk"
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer,
                           db.ForeignKey("session.id"),
                           nullable=False)
    sequence_number = db.Column(db.Integer, nullable=False)
    chunk_data = db.Column(db.LargeBinary, nullable=False)
    processed = db.Column(db.Boolean, default=False)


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


def save_session_audio_to_object_store(user_id, audio_blob, is_test=False):
    """
    Create a new session, upload audio_blob to Replit Object Store,
    store the key in session.audio_key, compute duration, etc.
    """
    new_session = Session(user_id=user_id, is_test_session=is_test)
    db.session.add(new_session)
    db.session.flush()  # get the new_session.id

    # Upload the full audio to object store
    object_key = f"session_{new_session.id}_full_audio.webm"
    object_store.upload_from_bytes(object_key, audio_blob)
    new_session.audio_key = object_key

    # Compute duration using ffprobe on a temp file
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as tmp_in:
        tmp_in.write(audio_blob)
        tmp_in.flush()
        input_path = tmp_in.name

    try:
        result = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", input_path
        ],
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,
                                text=True)
        duration = int(float(result.stdout.strip()))
        new_session.duration = duration
    except Exception as e:
        app.logger.error(f"Error getting audio duration: {str(e)}")
    finally:
        if os.path.exists(input_path):
            os.remove(input_path)

    db.session.commit()

    # Optionally store chunked audio

    app.logger.info(f"Saving audio chunks for session {new_session.id}")
    save_audio_chunks_in_object_store(new_session.id, audio_blob)

    # Cleanup old sessions
    cleanup_old_sessions(user_id)

    return new_sessions


def save_audio_chunks_in_object_store(session_id, audio_blob):
    app.logger.info(f"Called save_audio_chunks_in_object_store.")
    chunk_size = 1024 * 1024  # 1MB
    total_chunks = (len(audio_blob) + chunk_size - 1) // chunk_size
    app.logger.info(
        f"Saving {total_chunks} chunks in object store for session {session_id}"
    )
    for i in range(total_chunks):
        start = i * chunk_size
        end = min(start + chunk_size, len(audio_blob))
        chunk_data = audio_blob[start:end]

        # Create a unique key for each chunk
        chunk_key = f"session_{session_id}_chunk_{i}"

        # Save the chunk to the bucket using the Replit Object Storage client

        app.logger.info(f"Printing audio chunk {chunk_data}.")

        client.upload_from_bytes(chunk_key, chunk_data)

        # Optionally, record this chunk in the database
        audio_chunk = AudioChunk(session_id=session_id,
                                 sequence_number=i,
                                 processed=False)
        db.session.add(audio_chunk)

    db.session.commit()
    app.logger.info(f"Chunks saved in object store for session {session_id}.")


def cleanup_old_sessions(user_id):
    """Keep only the 5 most recent sessions per user, removing older object store data."""
    sessions = Session.query.filter_by(user_id=user_id).order_by(
        Session.created_at.desc()).all()
    if len(sessions) > 5:
        app.logger.info(
            f"Cleaning up old sessions for user {user_id}. Found {len(sessions)}, keep 5."
        )
        for old_session in sessions[5:]:
            # Delete full audio from object store
            if old_session.audio_key:
                try:
                    object_store.delete(old_session.audio_key)
                    app.logger.info(
                        f"Deleted object store key: {old_session.audio_key}")
                except:
                    pass

            # Delete chunk keys
            all_chunks = AudioChunk.query.filter_by(
                session_id=old_session.id).all()
            for c in all_chunks:
                try:
                    object_store.delete(c.chunk_key)
                    app.logger.info(f"Deleted chunk key: {c.chunk_key}")
                except:
                    pass
                db.session.delete(c)

            db.session.delete(old_session)
            app.logger.info(f"Deleted old session {old_session.id}")

        db.session.commit()


def convert_to_wav_in_memory(audio_bytes):
    """
    Write the bytes to temp, use ffmpeg to produce .wav, return WAV bytes in memory.
    """
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as tmp_in:
        tmp_in.write(audio_bytes)
        tmp_in.flush()
        input_path = tmp_in.name

    tmp_out = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    output_path = tmp_out.name
    tmp_out.close()

    command = [
        "ffmpeg", "-y", "-i", input_path, "-ar", "16000", "-ac", "1", "-c:a",
        "pcm_s16le", output_path
    ]
    try:
        subprocess.run(command,
                       check=True,
                       stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as e:
        app.logger.error(f"FFmpeg error: {e.stderr.decode()}")
        raise e

    with open(output_path, "rb") as f_wav:
        wav_bytes = f_wav.read()

    # cleanup
    if os.path.exists(input_path):
        os.remove(input_path)
    if os.path.exists(output_path):
        os.remove(output_path)

    return wav_bytes


def transcribe_in_memory(wav_bytes):
    """
    Writes WAV bytes to a temp file, calls transcribe_audio(file_path).
    """
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp.write(wav_bytes)
        tmp.flush()
        path = tmp.name

    transcription, lang_code = transcribe_audio(path)

    if os.path.exists(path):
        os.remove(path)

    return transcription, lang_code


def split_audio_file(file_path, chunk_duration=240):
    """Split audio file into chunks of specified duration (default 240s = 4min)."""

    CHUNKS_DIR = os.path.join(UPLOAD_DIR, "chunks")
    if not os.path.exists(CHUNKS_DIR):
        os.makedirs(CHUNKS_DIR)

    # Get audio duration
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
        "default=noprint_wrappers=1:nokey=1", file_path
    ],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            text=True)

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
                "ffmpeg", "-y", "-i", file_path, "-ss",
                str(start_time), "-t",
                str(duration_left), "-ar", "16000", "-ac", "1", "-c:a",
                "pcm_s16le", output_file
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-i", file_path, "-ss",
                str(start_time), "-t",
                str(chunk_duration), "-ar", "16000", "-ac", "1", "-c:a",
                "pcm_s16le", output_file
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
                "ffmpeg", "-y", "-i", chunk_path, "-ar", "16000", "-ac", "1",
                "-c:a", "libvorbis", "-q:a", "2", compressed_path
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
                        "ffmpeg", "-y", "-i", chunk_path, "-ar", "16000",
                        "-ac", "1", "-c:a", "libvorbis", "-q:a", "0",
                        higher_compress_path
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


def send_openai_request(transcription, header, lang_code):
    """Sends a request to GPT to transform the transcription for a given section header."""
    if header.strip().lower() in ["transcript", "transcription"]:
        return transcription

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
# API Endpoints
################################################################


@app.route("/api/process_audio", methods=["POST"])
def process_audio_endpoint():
    """
    Replaces your previous /api/process_audio.  
    Uses Replit Object Store, no longer writes the final audio to local disk.
    """
    try:
        app.logger.info("POST /api/process_audio")
        if "audio" not in request.files:
            return jsonify({"error": "No audio file provided"}), 400

        file = request.files["audio"]
        is_test = request.form.get("is_test") == "true"
        user_id = session.get("user_id")

        audio_blob = file.read()

        # If user is logged in, store in DB + Object Store
        db_session = None
        if user_id:
            db_session = save_session_audio_to_object_store(
                user_id, audio_blob, is_test)
            app.logger.info(
                f"Session {db_session.id}: stored audio with key {db_session.audio_key}"
            )
        else:
            app.logger.info(
                "User not logged in; skipping DB storage for audio.")

        # Convert to WAV in-memory
        wav_bytes = convert_to_wav_in_memory(audio_blob)

        # Transcribe
        transcription, lang_code = transcribe_in_memory(wav_bytes)

        if not transcription.strip():
            app.logger.warning("No valid transcription data available.")

        # Headers from request
        headers_json = request.form.get("headers")
        headers_list = json.loads(headers_json) if headers_json else []

        # Generate content for each header
        sections = []
        if transcription.strip():
            for header in headers_list:
                try:
                    text_for_section = send_openai_request(
                        transcription, header, lang_code)
                    sections.append({
                        "header": header,
                        "text": text_for_section
                    })
                except Exception as e_section:
                    app.logger.error(
                        f"Error generating content for header '{header}': {str(e_section)}"
                    )
                    sections.append({
                        "header": header,
                        "text": f"Error: {str(e_section)}"
                    })
        else:
            # fallback
            for header in headers_list:
                if header.lower() == "transcript":
                    sections.append({"header": header, "text": transcription})
                else:
                    sections.append({
                        "header": header,
                        "text": "No valid transcription available."
                    })

        return jsonify({"sections": sections, "language": lang_code})

    except Exception as e:
        app.logger.error(f"Error processing audio: {str(e)}")
        app.logger.error(f"Traceback: {traceback.format_exc()}")
        return jsonify({
            "error": "An error occurred during audio processing.",
            "details": str(e),
            "traceback": traceback.format_exc(),
        }), 500


def verify_chunk(session_id, chunk_index):
    chunk_key = f"session_{session_id}_chunk_{chunk_index}"
    try:
        chunk_bytes = client.download_as_bytes(chunk_key)
        app.logger.info(
            f"Downloaded chunk {chunk_index} for session {session_id}: {len(chunk_bytes)} bytes."
        )
    except Exception as e:
        app.logger.error(
            f"Error downloading chunk {chunk_index} for session {session_id}: {str(e)}"
        )


# Example usage: verify the first chunk for a session
verify_chunk(session_id=123, chunk_index=0)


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
    """
    Example “re-process session” endpoint that:
    1) Fetches the session from DB
    2) Downloads audio from Replit Object Store
    3) Converts to WAV, transcribes, etc.
    """
    db_session = Session.query.filter_by(id=session_id).first()
    if not db_session:
        return jsonify({"error": "Session not found"}), 404
    if not db_session.audio_key:
        return jsonify({"error": "No audio key found in object store"}), 400

    try:
        audio_data = object_store.download_as_bytes(db_session.audio_key)
        wav_bytes = convert_to_wav_in_memory(audio_data)
        transcription, lang_code = transcribe_in_memory(wav_bytes)

        headers_json = request.json.get("headers")
        headers_list = headers_json if headers_json else [
            "Key Points", "Action Items", "Summary", "Transcript"
        ]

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

clients = {}


def audio_generator(sid):
    app.logger.info(f"Audio generator started for sid: {sid}")
    buffer_size = 0
    max_buffer_size = 1024 * 1024 * 5  # ~5MB max in-memory buffer

    while clients[sid]["transcribe"]:
        if clients[sid]["audio_stream"]:
            if buffer_size > max_buffer_size and len(
                    clients[sid]["audio_stream"]) > 10:
                app.logger.warning(
                    f"Buffer overflow for sid {sid}, dropping older chunks")
                clients[sid]["audio_stream"] = clients[sid]["audio_stream"][
                    -5:]

            chunk = clients[sid]["audio_stream"].pop(0)
            buffer_size += len(chunk) if hasattr(chunk, '__len__') else 0
            yield chunk
        else:
            time.sleep(0.1)


def requests_generator(sid, end_time):
    for chunk in audio_generator(sid):
        if not clients[sid]["transcribe"]:
            break
        if time.time() > end_time:
            break
        yield speech.StreamingRecognizeRequest(audio_content=chunk)

    def recognize(sid, base_streaming_config):
        app.logger.info(f"Starting chunked recognize function for sid: {sid}")
        reconnect_attempts = 0
        max_reconnect_attempts = 5

        while True:
            if not clients[sid]["transcribe"]:
                break

            # ~3 minutes per chunk
            chunk_duration = 3 * 60
            end_time = time.time() + chunk_duration

            try:
                responses = speech_client.streaming_recognize(
                    base_streaming_config, requests_generator(sid, end_time))
                app.logger.info(
                    f"Streaming recognition chunk started for sid: {sid}")
                reconnect_attempts = 0

                for response in responses:
                    if not response.results:
                        continue
                    result = response.results[0]
                    transcript = result.alternatives[0].transcript
                    is_final = result.is_final
                    app.logger.info(
                        f"Transcription for sid {sid}: {transcript} (final={is_final})"
                    )
                    socketio.emit("transcription", {
                        "text": transcript,
                        "is_final": is_final
                    },
                                  room=sid)

            except Exception as e:
                app.logger.error(
                    f"Error in streaming recognition for sid {sid}: {e}")
                reconnect_attempts += 1
                if reconnect_attempts >= max_reconnect_attempts:
                    app.logger.error(
                        f"Max reconnection attempts reached for sid {sid}, stopping recognition"
                    )
                    break

                # Clear buffer
                if sid in clients and "audio_stream" in clients[sid]:
                    clients[sid]["audio_stream"] = []

                time.sleep(2)
                app.logger.info(
                    f"Attempting reconnect (#{reconnect_attempts}) for sid {sid}"
                )
                continue

        app.logger.info(f"Exiting recognize() loop for sid: {sid}")


@socketio.on("connect")
def handle_connect():
    sid = request.sid
    app.logger.info(f"Client connected: {sid}")
    if sid not in clients:
        clients[sid] = {
            "transcribe": False,
            "audio_stream": [],
            "sample_rate": 44100,
            "connected": True,
            "last_activity": time.time()
        }
    else:
        clients[sid]["connected"] = True
        clients[sid]["last_activity"] = time.time()


@app.route("/api/recent_sessions", methods=["GET"])
def get_recent_sessions():
    user_id = session.get("user_id")
    # Return 5 most recent sessions
    if user_id:
        sessions = Session.query.filter_by(user_id=user_id).order_by(
            Session.created_at.desc()).limit(5).all()
    else:
        sessions = Session.query.order_by(
            Session.created_at.desc()).limit(5).all()

    result = []
    for s in sessions:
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


@socketio.on("start_transcription")
def handle_start_transcription(data):
    sid = request.sid
    app.logger.info(f"Transcription started for client {sid}")

    if sid not in clients:
        clients[sid] = {
            "transcribe": False,
            "audio_stream": [],
            "sample_rate": 44100
        }

    sample_rate = data.get("sampleRate", 44100)
    language_code = data.get("languageCode", "en-US")
    alt_langs = data.get("alternativeLanguages", ["nl-NL", "fr-FR", "es-ES"])

    clients[sid]["transcribe"] = True
    clients[sid]["sample_rate"] = sample_rate

    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=sample_rate,
        language_code=language_code,
        alternative_language_codes=alt_langs,
    )
    streaming_config = speech.StreamingRecognitionConfig(
        config=config, interim_results=True, single_utterance=False)

    threading.Thread(target=recognize, args=(sid, streaming_config)).start()


@socketio.on("audio_chunk")
def handle_audio_chunk(data):
    sid = request.sid
    if sid not in clients:
        app.logger.info(f"Auto-adding sid {sid}")
        clients[sid] = {
            "transcribe": False,
            "audio_stream": [],
            "sample_rate": 44100
        }

    if clients[sid]["transcribe"]:
        max_queue_size = 1000
        if len(clients[sid]["audio_stream"]) < max_queue_size:
            clients[sid]["audio_stream"].append(data)
        else:
            if len(clients[sid]["audio_stream"]) % 100 == 0:
                app.logger.warning(
                    f"Audio chunk queue full for {sid}, skipping chunks")
    else:
        app.logger.debug(f"Ignoring audio chunk from {sid}, transcribe=False")


@socketio.on("stop_transcription")
def handle_stop_transcription():
    sid = request.sid
    if sid in clients:
        clients[sid]["transcribe"] = False
        app.logger.info(f"Transcription stopped for client {sid}")


@socketio.on("disconnect")
def handle_disconnect():
    sid = request.sid
    app.logger.info(f"Client disconnected: {sid}")
    if sid in clients:
        clients[sid]["transcribe"] = False
        clients[sid]["connected"] = False
        clients[sid]["audio_stream"] = []

        def delayed_cleanup(sid):
            time.sleep(300)  # 5 minutes
            if sid in clients and not clients[sid]["connected"]:
                del clients[sid]
                app.logger.info(f"Cleaned up client data for {sid}")

        threading.Thread(target=delayed_cleanup, args=(sid, )).start()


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
