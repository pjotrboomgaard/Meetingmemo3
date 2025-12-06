################################################################
# Imports
################################################################

from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import os
import subprocess
import traceback
import requests
import logging
from dotenv import load_dotenv
from datetime import datetime
import io
from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
import json
import math
from bs4 import BeautifulSoup, NavigableString
from flask_socketio import SocketIO, emit
from google.cloud import speech_v1p1beta1 as speech
from google.oauth2 import service_account
import threading
import time
import base64

################################################################
# Flask App Configuration
################################################################

app = Flask(__name__, static_folder='build', static_url_path='/')
CORS(app)

# Set up Socket.IO
socketio = SocketIO(app, cors_allowed_origins="*")

################################################################
# Logging Configuration
################################################################

# Set up logging
logging.basicConfig(level=logging.DEBUG)

# Create a global list to store log messages
log_messages = []


# Custom logging handler to append logs to the list
class ListHandler(logging.Handler):

    def emit(self, record):
        log_messages.append(self.format(record))


# Configure logging to use the custom handler
logger = logging.getLogger()
logger.setLevel(logging.DEBUG)

list_handler = ListHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
list_handler.setFormatter(formatter)

logger.addHandler(list_handler)

################################################################
# Load Environment Variables
################################################################

# Load environment variables from .env file
load_dotenv()

# Access the environment variable
api_key = os.getenv('OPENAI_API_KEY')
if not api_key:
    raise Exception(
        "Please set your OpenAI API key in the OPENAI_API_KEY environment variable."
    )

################################################################
# Directories and Credentials Setup
################################################################

UPLOAD_DIR = './uploads'
if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)

# Retrieve the base64-encoded credentials
encoded_credentials = os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")
if not encoded_credentials:
    raise Exception(
        "GOOGLE_APPLICATION_CREDENTIALS_JSON is not set in the environment.")

# Decode and parse the JSON credentials
credentials_json = base64.b64decode(encoded_credentials).decode('utf-8')
credentials_dict = json.loads(credentials_json)

# Load the credentials
credentials = service_account.Credentials.from_service_account_info(
    credentials_dict)
speech_client = speech.SpeechClient(credentials=credentials)

################################################################
# Helper Functions
################################################################


def convert_to_wav(input_file_path, output_file_path):
    command = ['ffmpeg', '-y', '-i', input_file_path, output_file_path]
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


def transcribe_audio_google_stream(audio_generator):
    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=48000,  # Set to 48000 to match the audio sample rate
        language_code=language_code,  # Dynamic language code
    )
    streaming_config = speech.StreamingRecognitionConfig(config=config,
                                                         interim_results=True)
    requests = (speech.StreamingRecognizeRequest(audio_content=content)
                for content in audio_generator)
    responses = speech_client.streaming_recognize(streaming_config, requests)
    return responses


def transcribe_audio_google_file(file_path):
    with open(file_path, 'rb') as audio_file:
        content = audio_file.read()
    audio = speech.RecognitionAudio(content=content)
    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=48000,  # Set to 48000 to match the audio sample rate
        language_code='en-US',
    )
    response = speech_client.recognize(config=config, audio=audio)
    transcription = ''
    for result in response.results:
        transcription += result.alternatives[0].transcript
    return transcription


def transcribe_audio(file_path):
    headers = {"Authorization": f"Bearer {api_key}"}
    files = {
        "file": (os.path.basename(file_path), open(file_path,
                                                   "rb"), "audio/wav"),
        "model": (None, "whisper-1"),
        "response_format": (None, "verbose_json")
    }
    response = requests.post("https://api.openai.com/v1/audio/transcriptions",
                             headers=headers,
                             files=files)
    response.raise_for_status()
    data = response.json()
    transcription = data["text"]
    lang = data["language"].lower()

    # Map the language name to language code
    language_mapping = {
        'english': 'en',
        'dutch': 'nl',
        'spanish': 'es',
        'french': 'fr',
        'german': 'de',
        # Add other languages as necessary
    }
    lang_code = language_mapping.get(lang,
                                     'en')  # Default to 'en' if not found

    return transcription, lang_code


def send_openai_request(transcription, header, lang_code):
    if header.strip().lower() in ['transcript', 'transcription']:
        return transcription

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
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
        "messages": [{
            "role":
            "system",
            "content":
            "You are a helpful assistant that generates content for given sections based on a transcription."
        }, {
            "role": "user",
            "content": prompt
        }],
        "max_tokens":
        2048
    }

    response = requests.post("https://api.openai.com/v1/chat/completions",
                             headers=headers,
                             json=request_body)
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


################################################################
# API Endpoints
################################################################


@app.route('/api/process_audio', methods=['POST'])
def process_audio():
    try:
        app.logger.info("Received a POST request to /api/process_audio")
        app.logger.info(f"Request headers: {request.headers}")
        app.logger.info(f"Request files: {request.files}")
        app.logger.info(f"Request form: {request.form}")

        if 'audio' not in request.files:
            return jsonify({"error": "No audio file provided"}), 400

        file = request.files['audio']
        raw_audio_file_path = os.path.join(UPLOAD_DIR, 'received_audio.webm')
        wav_audio_file_path = os.path.join(UPLOAD_DIR, 'received_audio.wav')
        file.save(raw_audio_file_path)
        app.logger.info(f"Saved raw file as {raw_audio_file_path}")

        convert_to_wav(raw_audio_file_path, wav_audio_file_path)
        app.logger.info(f"Converted file to WAV format: {wav_audio_file_path}")

        transcription, lang_code = transcribe_audio(wav_audio_file_path)
        app.logger.info(
            f"Transcription result: {transcription}, Detected language code: {lang_code}"
        )

        # Get headers from request (these are the action prompts from the frontend)
        headers = request.form.get('headers')
        if headers:
            headers = json.loads(
                headers)  # Convert headers JSON to Python list
        else:
            headers = []

        sections = []
        for header in headers:
            # Use the header as an action prompt to generate content
            relevant_info = send_openai_request(transcription, header,
                                                lang_code)
            sections.append({"header": header, "text": relevant_info})

        os.remove(raw_audio_file_path)
        os.remove(wav_audio_file_path)
        app.logger.info("Temporary files removed")

        # Return sections with headers and corresponding generated content
        return jsonify({
            "sections": sections,
            "language": lang_code  # Return the detected language
        })

    except Exception as e:
        app.logger.error(f"Error processing audio: {str(e)}")
        traceback.print_exc()

        return jsonify({
            "error": "An error occurred during audio processing.",
            "details": str(e),
            "traceback": traceback.format_exc()
        }), 500


################################################################
# Document Processing Logic
################################################################

# Import NavigableString from bs4
from bs4 import BeautifulSoup, NavigableString


@app.route('/api/generate_docx', methods=['POST'])
def generate_docx():
    try:
        data = request.get_json()
        app.logger.info(f"Received data: {data}")
        document_content = data['documentContent']
        language = data['language']

        currentDate = datetime.now().strftime("%d-%m-%Y")

        # Create a new Document
        doc = Document()

        # Set default font
        style = doc.styles['Normal']
        font = style.font
        font.name = 'Arial'
        font.size = Pt(12)

        # Parse the HTML content
        soup = BeautifulSoup(document_content, 'html.parser')

        for element in soup.recursiveChildGenerator():
            if isinstance(element, NavigableString):
                continue  # Skip strings directly under the body
            elif element.name == 'h1':
                doc.add_heading(element.get_text(), level=1)
            elif element.name in ['h3', 'b', 'strong']:
                # Treat bold text and h3 tags as headers
                doc.add_heading(element.get_text(), level=3)
            elif element.name == 'p':
                doc.add_paragraph(element.get_text())
            elif element.name == 'br':
                doc.add_paragraph('')  # Add a new paragraph for <br> tags

        # Save the document to a BytesIO object
        doc_io = io.BytesIO()
        doc.save(doc_io)
        doc_io.seek(0)

        # Log that we are sending the DOCX file
        app.logger.info("Sending DOCX file as response")

        # Send the DOCX file as response
        return send_file(
            doc_io,
            mimetype=
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            as_attachment=True,
            download_name=f'MeetingMemo_{currentDate}.docx')
    except Exception as e:
        app.logger.error(f"Error generating DOCX: {str(e)}")
        traceback.print_exc()
        return jsonify({
            "error": "An error occurred generating the DOCX file.",
            "details": str(e),
            "traceback": traceback.format_exc()
        }), 500


################################################################
# Document Upload and Processing
################################################################


# New functions to handle document upload and processing
def extract_text_from_pdf(file_path):
    try:
        import PyPDF2
        text = ""
        with open(file_path, 'rb') as file:
            reader = PyPDF2.PdfReader(file)
            for page_num in range(len(reader.pages)):
                page = reader.pages[page_num]
                text += page.extract_text()
        return text
    except Exception as e:
        app.logger.error(f"Error extracting text from PDF: {str(e)}")
        raise e


def extract_text_from_docx(file_path):
    try:
        from docx import Document
        doc = Document(file_path)
        full_text = []
        for para in doc.paragraphs:
            full_text.append(para.text)
        return '\n'.join(full_text)
    except Exception as e:
        app.logger.error(f"Error extracting text from DOCX: {str(e)}")
        raise e


def process_text_with_headers(extracted_text):
    try:
        max_chunk_size = 12000  # Adjust as needed
        text_length = len(extracted_text)
        num_chunks = math.ceil(text_length / max_chunk_size)
        chunks = [
            extracted_text[i * max_chunk_size:(i + 1) * max_chunk_size]
            for i in range(num_chunks)
        ]
        processed_chunks = []
        for index, chunk in enumerate(chunks):
            app.logger.info(f"Processing chunk {index+1}/{num_chunks}")
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            }

            prompt = f"""
Please process the following text:

1. Identify all the headers. Headers are lines that are bold or indicate the start of a new section. Headers can also be single words followed by a list.

2. Wrap each header with <b> and </b> HTML tags.

3. Ensure each paragraph is neatly organized and wrapped with <p> tags, ensuring proper spacing between paragraphs.

4. For lists, ensure each item is properly wrapped in <li> tags, and each list is wrapped in either <ul> or <ol>.

5. Ensure consistent and readable spacing between paragraphs and sections. Lists should be properly indented and spaced from other content.

Text:
{chunk}

Output ONLY the modified text with headers wrapped in <b> and </b> tags, body paragraphs wrapped in <p> tags, and list items wrapped in <li> tags within <ul> or <ol>. Do not include any additional explanations or text.
"""

            request_body = {
                "model": "gpt-3.5-turbo",
                "messages": [{
                    "role": "user",
                    "content": prompt
                }],
                "temperature": 0,
                "max_tokens": 2048
            }

            response = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=request_body)
            response.raise_for_status()
            completion = response.json()["choices"][0]["message"]["content"]

            processed_chunks.append(completion.strip())

        processed_text = '\n'.join(processed_chunks)
        return processed_text
    except Exception as e:
        app.logger.error(f"Error processing text with headers: {str(e)}")
        raise e


@app.route('/api/upload_document', methods=['POST'])
def upload_document():
    try:
        app.logger.info("Received a POST request to /api/upload_document")
        if 'document' not in request.files:
            return jsonify({"error": "No document file provided"}), 400

        file = request.files['document']
        filename = file.filename
        file_path = os.path.join(UPLOAD_DIR, filename)
        file.save(file_path)

        # Extract text from the document
        if filename.lower().endswith('.pdf'):
            extracted_text = extract_text_from_pdf(file_path)
        elif filename.lower().endswith('.docx'):
            extracted_text = extract_text_from_docx(file_path)
        else:
            return jsonify({"error": "Unsupported file type"}), 400

        # Remove the uploaded file after processing
        os.remove(file_path)

        # Now, send the extracted text to OpenAI API to extract headers
        processed_text = process_text_with_headers(extracted_text)

        # Return the processed text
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
            "traceback": traceback.format_exc()
        }), 500


################################################################
# Backend Logs Endpoint
################################################################


# Create an endpoint to return backend logs
@app.route('/api/backend_logs', methods=['GET'])
def get_backend_logs():
    return jsonify(log_messages)


################################################################
# Serve React App
################################################################


@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_react_app(path):
    if path != "" and os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    else:
        return send_from_directory(app.static_folder, 'index.html')


################################################################
# Socket.IO Handlers for Live Transcription
################################################################

# Socket.IO handlers for live transcription
clients = {}


def audio_generator(sid):
    app.logger.info(f"Audio generator started for sid: {sid}")
    while clients[sid]['transcribe']:
        if clients[sid]['audio_stream']:
            chunk = clients[sid]['audio_stream'].pop(0)
            yield speech.StreamingRecognizeRequest(audio_content=chunk)
        else:
            time.sleep(0.1)


def recognize(sid, streaming_config):
    app.logger.info(f"Starting recognize function for sid: {sid}")
    audio_gen = audio_generator(sid)
    app.logger.info(f"Audio generator created for sid: {sid}")
    responses = speech_client.streaming_recognize(streaming_config, audio_gen)
    app.logger.info(f"Streaming recognition started for sid: {sid}")
    try:
        for response in responses:
            app.logger.info(f"Received response for sid: {sid}")
            if not response.results:
                continue
            result = response.results[0]  # Get the first result
            transcription = result.alternatives[0].transcript
            is_final = result.is_final
            app.logger.info(
                f"Transcription for sid {sid}: {transcription} (is_final={is_final})"
            )
            socketio.emit('transcription', {
                'text': transcription,
                'is_final': is_final
            },
                          room=sid)
    except Exception as e:
        app.logger.error(f"Error in streaming recognition for sid {sid}: {e}")


@socketio.on('connect')
def handle_connect():
    app.logger.info('Client connected')
    sid = request.sid
    clients[sid] = {
        'transcribe': False,
        'audio_stream': [],
        'sample_rate': 44100  # Default sample rate
    }


@socketio.on('start_transcription')
def handle_start_transcription(data):
    app.logger.info('Transcription started for client')
    sid = request.sid

    sample_rate = data.get('sampleRate', 44100)
    clients[sid]['transcribe'] = True
    language_code = data.get('languageCode', 'en-US')  # Default to 'en-US'
    app.logger.info(
        f"Client {sid} requested transcription with language: {language_code}")

    # Add support for alternative languages
    alternative_languages = data.get('alternativeLanguages',
                                     ['nl-NL', 'fr-FR', 'es-ES'])
    app.logger.info(
        f"Client {sid} will also support alternative languages: {alternative_languages}"
    )

    # Initialize transcription settings for the client
    clients[sid]['transcribe'] = True
    clients[sid]['sample_rate'] = sample_rate

    # Initialize the streaming recognition config
    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=sample_rate,
        language_code=language_code,  # Primary language
        alternative_language_codes=["nl-NL", "fr-FR", "es-ES"
                                    ]  # Add languages for dynamic detection
    )
    streaming_config = speech.StreamingRecognitionConfig(
        config=config, interim_results=True, single_utterance=False)

    # Start the streaming recognition in a separate thread
    threading.Thread(target=recognize, args=(sid, streaming_config)).start()


@socketio.on('audio_chunk')
def handle_audio_chunk(data):
    sid = request.sid
    if sid in clients and clients[sid]['transcribe']:
        audio_chunk = data  # data is bytes-like object
        clients[sid]['audio_stream'].append(audio_chunk)
    else:
        app.logger.warning(
            f"Received audio chunk from unknown or inactive client {sid}")


@socketio.on('stop_transcription')
def handle_stop_transcription():
    sid = request.sid
    if sid in clients:
        clients[sid]['transcribe'] = False
        app.logger.info(f'Transcription stopped for client {sid}')


@socketio.on('disconnect')
def handle_disconnect():
    sid = request.sid
    if sid in clients:
        clients.pop(sid)
    app.logger.info(f'Client disconnected: {sid}')


################################################################
# Run the Flask App
################################################################

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))  # Set Flask to run on port 5001
    print(f"Flask is running on port {port}")
socketio.run(
    app,
    host='0.0.0.0',
    port=port,
    debug=True,  # Enables debugging
    use_reloader=True,  # Enables hot-reloading for development
    allow_unsafe_werkzeug=True  # Suppresses the Werkzeug production warning
)
################################################################
# Imports
################################################################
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

# New: For Database + Google OAuth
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

################################################################
# Flask App Configuration
################################################################

load_dotenv()

app = Flask(__name__, static_folder="build", static_url_path="/")

# Use a secret key for sessions
app.secret_key = os.getenv("SECRET_KEY", "some-random-secret")

CORS(app)

# Socket.IO
socketio = SocketIO(app, cors_allowed_origins="*")

################################################################
# Logging Configuration
################################################################

logging.basicConfig(level=logging.DEBUG)

# Create a global list to store log messages
log_messages = []


# Custom logging handler to append logs to the list
class ListHandler(logging.Handler):

    def emit(self, record):
        log_messages.append(self.format(record))


logger = logging.getLogger()
logger.setLevel(logging.DEBUG)
list_handler = ListHandler()
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
list_handler.setFormatter(formatter)
logger.addHandler(list_handler)

################################################################
# Database Setup (SQLite)
################################################################

app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///users.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)


# A simple User model
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    google_id = db.Column(db.String(255), unique=True)
    email = db.Column(db.String(255), unique=True)
    name = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<User {self.id} {self.email}>"


with app.app_context():
    db.create_all()  # Create tables if they don't exist yet

################################################################
# Google OAuth with Flask-Dance
################################################################

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")

google_bp = make_google_blueprint(client_id=GOOGLE_CLIENT_ID,
                                  client_secret=GOOGLE_CLIENT_SECRET,
                                  scope=["profile", "email"],
                                  redirect_url="/google_login_callback")

# Register blueprint at /api/oauth/google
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

    data = resp.json()  # e.g. { "id":..., "email":..., "name":..., ... }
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
    return redirect("/")  # Go back to React front-end (root)


@app.route("/api/whoami", methods=["GET"])
def whoami():
    """
    Returns whether the user is logged in, plus user info if so.
    """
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


################################################################
# Load Environment Variables
################################################################

api_key = os.getenv("OPENAI_API_KEY")
if not api_key:
    raise Exception(
        "Please set your OpenAI API key in the OPENAI_API_KEY environment variable."
    )

################################################################
# Directories and Credentials Setup
################################################################

UPLOAD_DIR = "./uploads"
if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)

# Retrieve the base64-encoded credentials for Google Cloud Speech
encoded_credentials = os.getenv("GOOGLE_APPLICATION_CREDENTIALS_JSON")
if not encoded_credentials:
    raise Exception(
        "GOOGLE_APPLICATION_CREDENTIALS_JSON is not set in the environment.")

# Decode and parse the JSON credentials
credentials_json = base64.b64decode(encoded_credentials).decode("utf-8")
credentials_dict = json.loads(credentials_json)

# Load the credentials
credentials = service_account.Credentials.from_service_account_info(
    credentials_dict)
speech_client = speech.SpeechClient(credentials=credentials)

################################################################
# Helper Functions
################################################################


def convert_to_wav(input_file_path, output_file_path):
    command = ["ffmpeg", "-y", "-i", input_file_path, output_file_path]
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


def transcribe_audio(file_path):
    """
    Uses OpenAI Whisper endpoint to transcribe the WAV file.
    Returns (transcription, language_code).
    """
    headers = {"Authorization": f"Bearer {api_key}"}
    files = {
        "file": (os.path.basename(file_path), open(file_path,
                                                   "rb"), "audio/wav"),
        "model": (None, "whisper-1"),
        "response_format": (None, "verbose_json"),
    }
    response = requests.post("https://api.openai.com/v1/audio/transcriptions",
                             headers=headers,
                             files=files)
    response.raise_for_status()
    data = response.json()
    transcription = data["text"]
    lang = data["language"].lower()

    # Simple language mapping
    language_mapping = {
        "english": "en",
        "dutch": "nl",
        "spanish": "es",
        "french": "fr",
        "german": "de",
        # Add other languages as necessary
    }
    lang_code = language_mapping.get(lang, "en")  # default to 'en'

    return transcription, lang_code


def send_openai_request(transcription, header, lang_code):
    """
    Uses GPT to generate a section of text based on the transcription
    and a specific header/action prompt.
    """
    if header.strip().lower() in ["transcript", "transcription"]:
        # Return the raw transcription for "transcript" sections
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
                ("You are a helpful assistant that generates content for "
                 "given sections based on a transcription."),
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
def process_audio():
    """
    1) Convert to WAV using ffmpeg
    2) Send to OpenAI Whisper for transcription
    3) For each header, ask GPT for relevant text
    4) Return the sections
    """
    try:
        app.logger.info("Received a POST request to /api/process_audio")
        app.logger.info(f"Request files: {request.files}")
        app.logger.info(f"Request form: {request.form}")

        if "audio" not in request.files:
            return jsonify({"error": "No audio file provided"}), 400

        file = request.files["audio"]
        raw_audio_file_path = os.path.join(UPLOAD_DIR, "received_audio.webm")
        wav_audio_file_path = os.path.join(UPLOAD_DIR, "received_audio.wav")
        file.save(raw_audio_file_path)
        app.logger.info(f"Saved raw file as {raw_audio_file_path}")

        # Convert to WAV
        convert_to_wav(raw_audio_file_path, wav_audio_file_path)
        app.logger.info(f"Converted file to WAV format: {wav_audio_file_path}")

        # Transcribe using OpenAI Whisper
        transcription, lang_code = transcribe_audio(wav_audio_file_path)
        app.logger.info(
            f"Transcription result: {transcription}, Detected language code: {lang_code}"
        )

        # Get headers from request
        headers_param = request.form.get("headers")
        if headers_param:
            headers_list = json.loads(headers_param)
        else:
            headers_list = []

        sections = []
        for header in headers_list:
            relevant_info = send_openai_request(transcription, header,
                                                lang_code)
            sections.append({"header": header, "text": relevant_info})

        # Clean up temporary files
        os.remove(raw_audio_file_path)
        os.remove(wav_audio_file_path)
        app.logger.info("Temporary files removed")

        return jsonify({"sections": sections, "language": lang_code})

    except Exception as e:
        app.logger.error(f"Error processing audio: {str(e)}")
        traceback.print_exc()
        return (
            jsonify({
                "error": "An error occurred during audio processing.",
                "details": str(e),
                "traceback": traceback.format_exc(),
            }),
            500,
        )


@app.route("/api/generate_docx", methods=["POST"])
def generate_docx():
    """
    Expects JSON { "documentContent": "<HTML content>" }
    Generates a DOCX file from the HTML, returns as a download.
    """
    try:
        data = request.get_json()
        app.logger.info(f"Received data: {data}")

        document_content = data["documentContent"]
        currentDate = datetime.now().strftime("%d-%m-%Y")

        # Create a new Document
        doc = Document()

        # Set default font
        style = doc.styles["Normal"]
        font = style.font
        font.name = "Arial"
        font.size = Pt(12)

        # Parse the HTML content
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

        # Save the DOCX to a BytesIO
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
        return (
            jsonify({
                "error": "An error occurred generating the DOCX file.",
                "details": str(e),
                "traceback": traceback.format_exc(),
            }),
            500,
        )


################################################################
# Document Upload and Processing
################################################################


def extract_text_from_pdf(file_path):
    try:
        import PyPDF2
        text = ""
        with open(file_path, "rb") as file:
            reader = PyPDF2.PdfReader(file)
            for page_num in range(len(reader.pages)):
                page = reader.pages[page_num]
                text += page.extract_text()
        return text
    except Exception as e:
        app.logger.error(f"Error extracting text from PDF: {str(e)}")
        raise e


def extract_text_from_docx(file_path):
    try:
        from docx import Document as DocxDocument
        doc = DocxDocument(file_path)
        full_text = []
        for para in doc.paragraphs:
            full_text.append(para.text)
        return "\n".join(full_text)
    except Exception as e:
        app.logger.error(f"Error extracting text from DOCX: {str(e)}")
        raise e


def process_text_with_headers(extracted_text):
    """
    Send extracted text in chunks to GPT to structure it with <b>, <p>, <li>, <ul>, etc.
    """
    try:
        max_chunk_size = 12000
        text_length = len(extracted_text)
        num_chunks = math.ceil(text_length / max_chunk_size)
        chunks = [
            extracted_text[i * max_chunk_size:(i + 1) * max_chunk_size]
            for i in range(num_chunks)
        ]
        processed_chunks = []

        for index, chunk in enumerate(chunks):
            app.logger.info(f"Processing chunk {index+1}/{num_chunks}")

            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }

            # Use gpt-4 or gpt-3.5-turbo if you prefer.
            # (The "gpt-4o" from your code doesn't exist.)
            prompt = f"""
Please process the following text:

1. Identify all the headers. Headers are lines that are bold or indicate the start of a new section. Headers can also be single words followed by a list.

2. Wrap each header with <b> and </b> HTML tags.

3. Ensure each paragraph is neatly organized and wrapped with <p> tags, ensuring proper spacing between paragraphs.

4. For lists, ensure each item is wrapped in <li> tags, with <ul> or <ol>.

5. Ensure consistent and readable spacing between paragraphs and sections. Lists should be properly indented and spaced from other content.

Text:
{chunk}

Output ONLY the modified text with headers wrapped in <b>...</b>, paragraphs in <p>...</p>, and lists in <ul>/<ol> <li>...</li> syntax. No extra explanation.
"""

            request_body = {
                "model": "gpt-3.5-turbo",
                "messages": [{
                    "role": "user",
                    "content": prompt
                }],
                "temperature": 0,
                "max_tokens": 4096,
            }

            response = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=request_body,
            )
            response.raise_for_status()
            completion = response.json()["choices"][0]["message"]["content"]
            processed_chunks.append(completion.strip())

        processed_text = "\n".join(processed_chunks)
        return processed_text

    except Exception as e:
        app.logger.error(f"Error processing text with headers: {str(e)}")
        raise e


@app.route("/api/upload_document", methods=["POST"])
def upload_document():
    """
    Endpoint to upload a PDF or DOCX file. The text is extracted,
    then structured with <b> for headers, <p> for paragraphs, etc.
    """
    try:
        app.logger.info("Received a POST request to /api/upload_document")
        if "document" not in request.files:
            return jsonify({"error": "No document file provided"}), 400

        file = request.files["document"]
        filename = file.filename
        file_path = os.path.join(UPLOAD_DIR, filename)
        file.save(file_path)

        # Extract text
        if filename.lower().endswith(".pdf"):
            extracted_text = extract_text_from_pdf(file_path)
        elif filename.lower().endswith(".docx"):
            extracted_text = extract_text_from_docx(file_path)
        else:
            return jsonify({"error": "Unsupported file type"}), 400

        # Remove the uploaded file after processing
        os.remove(file_path)

        # Send the extracted text to GPT
        processed_text = process_text_with_headers(extracted_text)

        return jsonify({
            "extractedText": extracted_text,
            "processedText": processed_text
        })

    except Exception as e:
        app.logger.error(f"Error processing document: {str(e)}")
        traceback.print_exc()
        return (
            jsonify({
                "error": "An error occurred during document processing.",
                "details": str(e),
                "traceback": traceback.format_exc(),
            }),
            500,
        )


################################################################
# Backend Logs Endpoint
################################################################


@app.route("/api/backend_logs", methods=["GET"])
def get_backend_logs():
    """ Returns the in-memory log messages. """
    return jsonify(log_messages)


################################################################
# Serve React App
################################################################


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_react_app(path):
    if path != "" and os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    else:
        return send_from_directory(app.static_folder, "index.html")


################################################################
# Socket.IO Handlers for Live Transcription
################################################################

clients = {}


def audio_generator(sid):
    app.logger.info(f"Audio generator started for sid: {sid}")
    while clients[sid]["transcribe"]:
        if clients[sid]["audio_stream"]:
            chunk = clients[sid]["audio_stream"].pop(0)
            yield chunk
        else:
            time.sleep(0.1)


def requests_generator(sid, end_time):
    """
    Yields audio chunks for streaming until:
     - the user stops transcription, or
     - the chunk time limit is reached (end_time).
    """
    for chunk in audio_generator(sid):
        if not clients[sid]["transcribe"]:
            break
        if time.time() > end_time:
            # We reached our chunk limit (~4 minutes).
            break
        yield speech.StreamingRecognizeRequest(audio_content=chunk)


def recognize(sid, base_streaming_config):
    """
    Streams in ~4-minute chunks to avoid Google’s ~5-minute limit.
    """
    app.logger.info(f"Starting chunked recognize function for sid: {sid}")

    while True:
        # If user not transcribing, end.
        if not clients[sid]["transcribe"]:
            break

        # Each chunk lasts about 4 minutes.
        chunk_duration = 4 * 60  # 240 seconds
        end_time = time.time() + chunk_duration

        # Start a streaming_recognize call for this chunk
        try:
            responses = speech_client.streaming_recognize(
                base_streaming_config, requests_generator(sid, end_time))
            app.logger.info(
                f"Streaming recognition chunk started for sid: {sid}")

            for response in responses:
                if not response.results:
                    continue
                result = response.results[0]
                transcription = result.alternatives[0].transcript
                is_final = result.is_final
                app.logger.info(
                    f"Transcription for sid {sid}: {transcription} (is_final={is_final})"
                )
                socketio.emit(
                    "transcription",
                    {
                        "text": transcription,
                        "is_final": is_final
                    },
                    room=sid,
                )

        except Exception as e:
            app.logger.error(
                f"Error in streaming recognition chunk for sid {sid}: {e}")
            break

        # If we reached here, the chunk ended (time or stream done).
        # Loop again if still transcribe=True => new chunk.

    app.logger.info(f"Exiting recognize() loop for sid: {sid}")


@socketio.on("connect")
def handle_connect():
    sid = request.sid
    app.logger.info(f"Client connected: {sid}")

    # If this sid does not exist, add it
    if sid not in clients:
        clients[sid] = {
            "transcribe": False,
            "audio_stream": [],
            "sample_rate": 44100,  # default
        }


@socketio.on("start_transcription")
def handle_start_transcription(data):
    sid = request.sid
    app.logger.info(f"Transcription started for client {sid}")

    if sid not in clients:
        clients[sid] = {
            "transcribe": False,
            "audio_stream": [],
            "sample_rate": 44100,
        }

    sample_rate = data.get("sampleRate", 44100)
    language_code = data.get("languageCode", "en-US")
    alternative_languages = data.get("alternativeLanguages",
                                     ["nl-NL", "fr-FR", "es-ES"])

    # Mark transcribe=True
    clients[sid]["transcribe"] = True
    clients[sid]["sample_rate"] = sample_rate

    app.logger.info(
        f"Client {sid} requested transcription with language: {language_code}")
    app.logger.info(f"Client {sid} also supports: {alternative_languages}")

    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=sample_rate,
        language_code=language_code,
        alternative_language_codes=alternative_languages,
    )
    streaming_config = speech.StreamingRecognitionConfig(
        config=config, interim_results=True, single_utterance=False)

    threading.Thread(target=recognize, args=(sid, streaming_config)).start()


@socketio.on("audio_chunk")
def handle_audio_chunk(data):
    sid = request.sid
    if sid not in clients:
        app.logger.info(
            f"Auto-adding sid {sid} because it wasn't found in clients.")
        clients[sid] = {
            "transcribe": False,
            "audio_stream": [],
            "sample_rate": 44100,
        }

    if clients[sid]["transcribe"]:
        clients[sid]["audio_stream"].append(data)
    else:
        app.logger.debug(
            f"Ignoring audio chunk from sid {sid} because transcribe=False")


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
        # Mark transcribe=False, so the chunk loop stops gracefully.
        clients[sid]["transcribe"] = False
        # Optionally remove them if you want:
        # clients.pop(sid, None)


################################################################
# Run the Flask App
################################################################

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    print(f"Flask is running on port {port}")
    socketio.run(
        app,
        host="0.0.0.0",
        port=port,
        debug=True,
        use_reloader=True,
        allow_unsafe_werkzeug=True,
    )
