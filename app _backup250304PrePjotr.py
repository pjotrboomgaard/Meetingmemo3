emo", methods=["POST"])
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
                socketio.emit(
                    "transcription",
                    {
                        "text": transcript,
                        "is_final": is_final
                    },
                    room=sid,
                )
        except Exception as e:
            app.logger.error(
                f"Error in streaming recognition for sid {sid}: {e}")
            reconnect_attempts += 1
            if reconnect_attempts >= max_reconnect_attempts:
                app.logger.error(
                    f"Max reconnection attempts reached for sid {sid}, stopping recognition"
                )
                break

            # Clear the buffer
            if sid in clients and "audio_stream" in clients[sid]:
                clients[sid]["audio_stream"] = []

            time.sleep(2)
            app.logger.info(
                f"Attempting reconnect (#{reconnect_attempts}) for sid {sid}")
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
    
    # Get the 5 most recent sessions regardless of user
    if user_id:
        # If logged in, show user's sessions
        recent_sessions = Session.query.filter_by(user_id=user_id).order_by(
            Session.created_at.desc()).limit(5).all()
    else:
        # If not logged in, show most recent sessions from any user
        recent_sessions = Session.query.order_by(
            Session.created_at.desc()).limit(5).all()

    result = []
    for s in recent_sessions:
        # Count audio chunks for this session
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
            "sample_rate": 44100,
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
