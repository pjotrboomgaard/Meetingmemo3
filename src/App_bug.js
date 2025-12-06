
//////////////////////////////////////////////////////////////
// Imports (React, MUI, Axios, Socket.IO, etc.)
//////////////////////////////////////////////////////////////

import React, { useState, useEffect, useRef } from "react";
import { Facebook, Mail, X, User } from "lucide-react";
import {
  Divider,
  Stack,
  Button,
  Container,
  Typography,
  Card,
  CardContent,
  Box,
  CircularProgress,
  IconButton,
  Modal,
  Backdrop,
  Fade,
  TextField,
  Tooltip,
} from "@mui/material";
import MicIcon from "@mui/icons-material/Mic";
import StopIcon from "@mui/icons-material/Stop";
import ArrowDownwardIcon from "@mui/icons-material/ArrowDownward";
import ArrowUpwardIcon from "@mui/icons-material/ArrowUpward";
import AddIcon from "@mui/icons-material/Add";
import ShareIcon from "@mui/icons-material/Share";
import CheckCircleIcon from "@mui/icons-material/CheckCircle";
import axiosInstance from "./api";
import DebugWindow from "./DebugWindow";
import LogoMeetingMemo from "./LogoMeetingMemo.png";
import ShareSystemAudio from "./ShareSystemAudio.png";
import io from "socket.io-client"; // Import Socket.IO client
import "./App.css";

function App() {
  //////////////////////////////////////////////////////////////
  // Constants
  //////////////////////////////////////////////////////////////
  const MAX_LOGS = 50; // Limit how many logs to display
  const DISABLE_FRONTEND_LOGGING = false; // Enable logging for development

  //////////////////////////////////////////////////////////////
  // 1) USER LOGIN STATES
  //////////////////////////////////////////////////////////////

  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [userData, setUserData] = useState(null);
  const [showLoginModal, setShowLoginModal] = useState(false);
  const [email, setEmail] = useState("");

  useEffect(() => {
    // Check the backend whoami
    const checkLogin = async () => {
      try {
        const resp = await axiosInstance.get("/api/whoami");
        if (resp.data.isLoggedIn) {
          setIsLoggedIn(true);
          setUserData(resp.data.user); // e.g. { email, name, google_id, ... }
        } else {
          setIsLoggedIn(false);
          setUserData(null);
        }
      } catch (err) {
        console.error("Error checking login state:", err);
        setIsLoggedIn(false);
        setUserData(null);
      }
    };
    checkLogin();
  }, []);

  function handleLoginWithGoogle() {
    window.location.href = "/api/oauth/google";
  }
  function handleLoginProvider(provider) {
    if (provider === "google") {
      handleLoginWithGoogle();
    } else {
      alert(`Pretend we are redirecting to ${provider} OAuth...`);
    }
  }
  function handleEmailLogin(emailInput) {
    if (!emailInput) {
      alert("Enter a valid email");
      return;
    }
    alert("Pretend we are doing an email+password login...");
    setIsLoggedIn(true);
    setUserData({ name: emailInput }); // just mock
    setShowLoginModal(false);
  }

  //////////////////////////////////////////////////////////////
  // Recording-related States
  //////////////////////////////////////////////////////////////

  const [isRecording, setIsRecording] = useState(false);
  const [apiMediaRecorder, setApiMediaRecorder] = useState(null);
  const [liveMediaRecorder, setLiveMediaRecorder] = useState(null);

  const [audioUrl, setAudioUrl] = useState(null);
  const [documentContent, setDocumentContent] = useState("");
  const [isTranscribingAudio, setIsTranscribingAudio] = useState(false);
  const [isProcessingDocument, setIsProcessingDocument] = useState(false);
  const [extractedText, setExtractedText] = useState("");

  const [jsLogs, setJsLogs] = useState([]);
  const [backendLogs, setBackendLogs] = useState([]);
  const [dataSentToBackend, setDataSentToBackend] = useState(null);
  const [dataReceivedFromBackend, setDataReceivedFromBackend] = useState(null);

  const [Headers, setCustomHeaders] = useState([]);
  const [showPermissionModal, setShowPermissionModal] = useState(false);
  const [combinedTextFile, setCombinedTextFile] = useState(null);
  const [recordSystemAudio, setRecordSystemAudio] = useState(false);
  const [displayStream, setDisplayStream] = useState(null);
  const [transcriptionCompleted, setTranscriptionCompleted] = useState(false);
  const [finalTranscription, setFinalTranscription] = useState("");
  const [currentTranscription, setCurrentTranscription] = useState("");

  const [showLiveTranscriptionBox, setShowLiveTranscriptionBox] =
    useState(false);
  const [showStopSystemAudioPrompt, setShowStopSystemAudioPrompt] =
    useState(false);
  const [audioVisualizationStream, setAudioVisualizationStream] =
    useState(null);

  //////////////////////////////////////////////////////////////
  // New Developer Panel States 
  //////////////////////////////////////////////////////////////
  const [recentSessions, setRecentSessions] = useState([]);
  const [processingSessionId, setProcessingSessionId] = useState(null);

  //////////////////////////////////////////////////////////////
  // References
  //////////////////////////////////////////////////////////////

  const contentEditableRef = useRef(null);
  const socket = useRef(null);
  const wordBufferRef = useRef([]);

  //////////////////////////////////////////////////////////////
  // 2) OVERRIDE console.log: ONLY do so if logs are enabled
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    if (DISABLE_FRONTEND_LOGGING) return;

    const originalConsoleLog = console.log;
    console.log = (...args) => {
      setJsLogs((prevLogs) => [...prevLogs, args.join(" ")]);
      originalConsoleLog(...args);
    };
    return () => {
      console.log = originalConsoleLog;
    };
  }, []);

  //////////////////////////////////////////////////////////////
  // 3) AXIOS INTERCEPTORS: ONLY if logs are enabled
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    if (DISABLE_FRONTEND_LOGGING) return;

    const reqInterceptor = axiosInstance.interceptors.request.use((request) => {
      let dataDesc =
        request.data instanceof FormData
          ? "FormData"
          : JSON.stringify(request.data);
      setJsLogs((prev) => [
        ...prev,
        `Request sent: ${request.method.toUpperCase()} ${request.url} with data: ${dataDesc}`,
      ]);
      return request;
    });

    const resInterceptor = axiosInstance.interceptors.response.use(
      (response) => {
        let dataDesc = "";
        try {
          dataDesc = JSON.stringify(response.data);
        } catch {
          dataDesc = "Cannot stringify response.data";
        }
        setJsLogs((prev) => [
          ...prev,
          `Response received: ${response.status} from ${response.config.url} with data: ${dataDesc}`,
        ]);
        return response;
      },
    );

    return () => {
      axiosInstance.interceptors.request.eject(reqInterceptor);
      axiosInstance.interceptors.response.eject(resInterceptor);
    };
  }, []);

  //////////////////////////////////////////////////////////////
  // 4) PERIODICALLY FETCH BACKEND LOGS: SKIP if logs disabled
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    if (DISABLE_FRONTEND_LOGGING) return;

    const interval = setInterval(async () => {
      try {
        const response = await axiosInstance.get("/api/backend_logs");
        setBackendLogs(response.data);
      } catch (error) {
        console.error("Error fetching backend logs:", error);
      }
    }, 10000);
    return () => clearInterval(interval);
  }, []);

  //////////////////////////////////////////////////////////////
  // Socket.IO Setup for Live Transcription
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    socket.current = io();

    socket.current.on("connect", () => {
      console.log("Connected to server via Socket.IO");
    });

    socket.current.on("transcription", (data) => {
      const { text, is_final } = data;
      const newWords = text.trim().split(/\s+/);
      wordBufferRef.current = [...wordBufferRef.current, ...newWords];

      while (wordBufferRef.current.length >= 10) {
        const chunkWords = wordBufferRef.current.slice(0, 10);
        const chunk = chunkWords.join(" ");
        setCurrentTranscription(chunk);
        wordBufferRef.current = wordBufferRef.current.slice(10);
      }

      if (is_final) {
        setFinalTranscription((prev) => (prev + " " + text).trim());
        if (wordBufferRef.current.length > 0) {
          const leftover = wordBufferRef.current.join(" ");
          setCurrentTranscription(leftover);
          wordBufferRef.current = [];
        } else {
          setCurrentTranscription("");
        }
      }
    });

    socket.current.on("disconnect", () => {
      console.log("Disconnected from server");
    });

    return () => {
      socket.current.disconnect();
    };
  }, []);

  //////////////////////////////////////////////////////////////
  // Soundbar Visualization
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    if (!showLiveTranscriptionBox || !audioVisualizationStream) return;

    let audioContext;
    let analyser;
    let dataArray;
    let animationId;
    let canvas;
    let ctx;
    let source;

    try {
      audioContext = new (window.AudioContext || window.webkitAudioContext)();
      analyser = audioContext.createAnalyser();
      analyser.fftSize = 256;
      dataArray = new Uint8Array(analyser.frequencyBinCount);

      source = audioContext.createMediaStreamSource(audioVisualizationStream);
      source.connect(analyser);

      canvas = document.getElementById("soundbarCanvas");
      if (!canvas) return;
      ctx = canvas.getContext("2d");
      canvas.width = canvas.offsetWidth;
      canvas.height = canvas.offsetHeight;

      const drawBar = () => {
        analyser.getByteFrequencyData(dataArray);
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        const total = dataArray.reduce((sum, v) => sum + v, 0);
        const avgVolume = total / dataArray.length;
        const threshold = 20;
        const volume = avgVolume > threshold ? avgVolume : 0;

        const dampingFactor = 0.5;
        let smoothed = canvas.volume || 0;
        smoothed = smoothed * dampingFactor + volume * (1 - dampingFactor);
        canvas.volume = smoothed;

        const scaledVolume = (smoothed / 128) * 1.5;
        const barLen = canvas.width * Math.min(scaledVolume, 1);

        ctx.fillStyle = "#64b5f6";
        ctx.fillRect(0, canvas.height / 2 - 10, barLen, 20);

        animationId = requestAnimationFrame(drawBar);
      };
      drawBar();
    } catch (err) {
      console.error("Error initializing soundbar:", err);
    }

    return () => {
      if (audioContext) audioContext.close();
      if (animationId) cancelAnimationFrame(animationId);
    };
  }, [showLiveTranscriptionBox, audioVisualizationStream]);

  //////////////////////////////////////////////////////////////
  // Helper Functions
  //////////////////////////////////////////////////////////////
  const convertFloat32ToInt16 = (buffer) => {
    let l = buffer.length;
    const out = new Int16Array(l);
    while (l--) {
      out[l] = buffer[l] * 0x7fff;
    }
    return out;
  };

  const extractHeaders = () => {
    const div = contentEditableRef.current;
    const headers = [];
    if (div) {
      div.querySelectorAll("b").forEach((header) => {
        const text = header.innerText.trim();
        if (text) headers.push(text);
      });
    }
    return headers;
  };

  //////////////////////////////////////////////////////////////
  // Developer Panel Functions
  //////////////////////////////////////////////////////////////
  const fetchRecentSessions = async () => {
    if (!isLoggedIn) {
      setShowLoginModal(true);
      return;
    }
    
    try {
      const response = await axiosInstance.get("/api/recent_sessions");
      setRecentSessions(response.data);
      console.log("Fetched recent sessions:", response.data);
    } catch (error) {
      console.error("Error fetching recent sessions:", error);
    }
  };

  const processSessionAudio = async (sessionId) => {
    if (!isLoggedIn) {
      setShowLoginModal(true);
      return;
    }
    
    setProcessingSessionId(sessionId);
    setIsTranscribingAudio(true);
    
    try {
      const headers = extractHeaders();
      setCustomHeaders(headers);
      
      const response = await axiosInstance.post(
        `/api/process_session_audio/${sessionId}`,
        { headers }
      );
      
      if (response.data.sections) {
        const currentDate = new Date().toLocaleDateString("en-GB");
        let content = `<div class="content-wrapper">`;
        content += `<h1>${translation.recorderTitle} - ${currentDate} (Reprocessed)</h1>`;
        response.data.sections.forEach((sec) => {
          content += `<b>${sec.header}</b>`;
          content += `<p>${sec.text}</p>`;
        });
        content += `</div>`;
        setDocumentContent(content);
        setTranscriptionCompleted(true);
      }
    } catch (error) {
      console.error("Error processing session audio:", error);
    } finally {
      setIsTranscribingAudio(false);
      setProcessingSessionId(null);
    }
  };

  // Fetch recent sessions when the component mounts (if logged in)
  useEffect(() => {
    if (isLoggedIn) {
      fetchRecentSessions();
    }
  }, [isLoggedIn]);

  //////////////////////////////////////////////////////////////
  // Document Processing
  //////////////////////////////////////////////////////////////
  const handleDocumentBoxClick = (e) => {
    if (!isLoggedIn) {
      e.preventDefault();
      setShowLoginModal(true);
    }
  };

  const handleDownloadClick = () => {
    if (!isLoggedIn) {
      setShowLoginModal(true);
      return;
    }
    handleDownloadDocx();
  };

  const handleDownloadDocx = async () => {
    const currentContent = contentEditableRef.current.innerHTML;
    setDataSentToBackend({
      endpoint: "/api/generate_docx",
      data: { documentContent: currentContent },
    });

    try {
      const response = await axiosInstance.post(
        "/api/generate_docx",
        { documentContent: currentContent },
        { responseType: "blob" },
      );

      setDataReceivedFromBackend({
        endpoint: "/api/generate_docx",
        data: "Received DOCX file",
      });

      if (!response || !response.data) {
        alert("No document data received. Please check your backend route.");
        return;
      }

      const blob = new Blob([response.data], {
        type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      });
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;

      const currentDate = new Date()
        .toLocaleDateString("en-GB")
        .replace(/\//g, "-");
      link.setAttribute("download", `MeetingMemo_${currentDate}.docx`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);

      const newFile = new File([blob], `MeetingMemo_${currentDate}.docx`, {
        type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      });
      setCombinedTextFile(newFile);
    } catch (error) {
      console.error("Error downloading DOCX:", error);
      alert(
        "Failed to download document. Check the console or your backend logs.",
      );
    }
  };

  const handleShare = async () => {
    const currentContent = contentEditableRef.current.innerHTML;
    setDocumentContent(currentContent);

    if (!combinedTextFile) {
      alert(
        "No docx file available to share yet. Please generate/download the doc first.",
      );
      return;
    }
    if (
      navigator.canShare &&
      navigator.canShare({ files: [combinedTextFile] })
    ) {
      try {
        await navigator.share({
          files: [combinedTextFile],
          title: "Meeting Memo.ai",
          text: "Here is the meeting memo.",
        });
      } catch (error) {
        console.error("Error sharing:", error);
        alert("Sharing was cancelled or failed. See console for details.");
      }
    } else {
      alert("Your browser does not support sharing files (Web Share API).");
    }
  };

  //////////////////////////////////////////////////////////////
  // Translations
  //////////////////////////////////////////////////////////////
  const translations = {
    en: {
      recorderTitle: "Meeting Memo.ai",
      recordedAudio: "Recorded Audio",
      transcript: "Transcript",
      summary: "Summary",
      keyPoints: "Key Points",
      actionItems: "Action Items",
      sentimentAnalysis: "Sentiment Analysis",
      download: "Download Full Document",
      startRecording: "Start Recording",
      stopRecording: "Stop Recording",
      transcribing: "Creating Meeting Memo, please wait...",
      uploading: "Processing document, please wait...",
      defaultMessage: "Your Meeting Memo will appear here",
      instructionalText:
        "Meeting Memo.ai will transcribe the content and generate the meeting memo based on the action prompts specified as headers...",
    },
  };
  const translation = translations["en"];

  //////////////////////////////////////////////////////////////
  // Recording Logic
  //////////////////////////////////////////////////////////////
  const getSupportedMimeType = () => {
    const possibleTypes = [
      "audio/webm;codecs=opus",
      "audio/ogg;codecs=opus",
      "audio/webm",
      "audio/ogg",
      "audio/mp4",
    ];
    for (const mt of possibleTypes) {
      if (MediaRecorder.isTypeSupported(mt)) {
        return mt;
      }
    }
    return "";
  };

  const startRecordingForAPI = async () => {
    try {
      const micStream = await navigator.mediaDevices.getUserMedia({
        audio: true,
      });
      let combinedStream = micStream;

      if (recordSystemAudio && displayStream) {
        const audioContext = new (window.AudioContext ||
          window.webkitAudioContext)();
        const micSource = audioContext.createMediaStreamSource(micStream);
        const systemSource =
          audioContext.createMediaStreamSource(displayStream);
        const destination = audioContext.createMediaStreamDestination();

        micSource.connect(destination);
        systemSource.connect(destination);
        combinedStream = destination.stream;
      }

      const mimeType = getSupportedMimeType();
      if (!mimeType) {
        alert("Your browser does not support audio recording.");
        return;
      }

      const recorder = new MediaRecorder(combinedStream, { mimeType });
      let audioChunks = [];

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          audioChunks.push(e.data);
        }
      };

      recorder.onstop = async () => {
        if (audioChunks.length === 0) {
          console.error("No audio data recorded.");
          return;
        }
        const audioBlob = new Blob(audioChunks, { type: recorder.mimeType });
        const url = URL.createObjectURL(audioBlob);
        setAudioUrl(url);

        if (displayStream) {
          displayStream.getTracks().forEach((t) => t.stop());
          setDisplayStream(null);
          setRecordSystemAudio(false);
        }
        micStream.getTracks().forEach((t) => t.stop());
        setAudioVisualizationStream(null);

        const headers = extractHeaders();
        setCustomHeaders(headers);

        const formData = new FormData();
        formData.append("audio", audioBlob, "audio.webm");
        formData.append("headers", JSON.stringify(headers));

        setIsTranscribingAudio(true);
        setDataSentToBackend({
          endpoint: "/api/process_audio",
          data: "FormData with audio",
        });
        try {
          const resp = await axiosInstance.post("/api/process_audio", formData);
          setDataReceivedFromBackend({
            endpoint: "/api/process_audio",
            data: resp.data,
          });

          if (resp.data.sections) {
            const currentDate = new Date().toLocaleDateString("en-GB");
            let content = `<div class="content-wrapper">`;
            content += `<h1>${translation.recorderTitle} - ${currentDate}</h1>`;
            resp.data.sections.forEach((sec) => {
              content += `<b>${sec.header}</b>`;
              content += `<p>${sec.text}</p>`;
            });
            content += `</div>`;
            setDocumentContent(content);
          }
          setTranscriptionCompleted(true);
          // Refresh the list of recent sessions
          if (isLoggedIn) {
            fetchRecentSessions();
          }
        } catch (err) {
          console.error("Error processing audio:", err);
        } finally {
          setIsTranscribingAudio(false);
        }
        audioChunks = [];
      };

      recorder.start(250);
      setApiMediaRecorder(recorder);
      setAudioVisualizationStream(combinedStream);
    } catch (err) {
      alert(`Error accessing audio devices: ${err.message}`);
    }
  };

  const stopRecordingForAPI = () => {
    if (apiMediaRecorder && apiMediaRecorder.state === "recording") {
      apiMediaRecorder.stop();
      setTimeout(() => {
        console.log("API MediaRecorder stopped successfully.");
      }, 500);
    }
  };

  const startRecordingForLiveTranscription = async () => {
    try {
      const micStream = await navigator.mediaDevices.getUserMedia({
        audio: true,
      });
      const audioContext = new (window.AudioContext ||
        window.webkitAudioContext)();
      const sampleRate = audioContext.sampleRate;

      await audioContext.audioWorklet.addModule("processor.js");
      const input = audioContext.createMediaStreamSource(micStream);
      const recorderNode = new AudioWorkletNode(
        audioContext,
        "recorder-processor",
      );

      recorderNode.port.onmessage = (e) => {
        const f32Data = e.data;
        const int16Data = convertFloat32ToInt16(f32Data);
        socket.current.emit("audio_chunk", int16Data.buffer);
      };

      input.connect(recorderNode);
      socket.current.emit("start_transcription", { sampleRate });
      setLiveMediaRecorder({ micStream, audioContext, recorderNode });
    } catch (err) {
      alert(`Error accessing audio devices: ${err.message}`);
    }
  };

  const stopRecordingForLiveTranscription = () => {
    if (liveMediaRecorder) {
      liveMediaRecorder.recorderNode.disconnect();
      liveMediaRecorder.audioContext.close();
      liveMediaRecorder.micStream.getTracks().forEach((t) => t.stop());
      socket.current.emit("stop_transcription");
      setTimeout(() => {
        console.log("Live transcription stopped successfully.");
      }, 500);
    }
  };

  const startRecording = async () => {
    setIsRecording(true);
    setTranscriptionCompleted(false);
    setFinalTranscription("");
    setCurrentTranscription("");
    setShowLiveTranscriptionBox(true);

    await startRecordingForAPI();
    await startRecordingForLiveTranscription();
  };

  const stopRecording = () => {
    setIsRecording(false);
    setShowLiveTranscriptionBox(false);

    stopRecordingForAPI();
    stopRecordingForLiveTranscription();
    setAudioVisualizationStream(null);
  };

  //////////////////////////////////////////////////////////////
  // File Upload
  //////////////////////////////////////////////////////////////
  const handleFileUpload = async (e) => {
    if (!isLoggedIn) {
      e.target.value = "";
      setShowLoginModal(true);
      return;
    }

    const file = e.target.files[0];
    if (file) {
      setIsProcessingDocument(true);
      const formData = new FormData();
      formData.append("document", file);

      setDataSentToBackend({
        endpoint: "/api/upload_document",
        data: "FormData with document file",
      });

      try {
        const resp = await axiosInstance.post("/api/upload_document", formData);
        setDataReceivedFromBackend({
          endpoint: "/api/upload_document",
          data: resp.data,
        });

        if (resp.data.processedText) {
          let newContent = `<div class="content-wrapper">${resp.data.processedText}</div>`;
          setDocumentContent(newContent);
        }
        setExtractedText(resp.data.extractedText);
        setTranscriptionCompleted(true);
      } catch (error) {
        console.error("Error uploading document:", error);
      } finally {
        setIsProcessingDocument(false);
      }
    }
  };

  useEffect(() => {
    const currentDate = new Date().toLocaleDateString("en-GB");
    let content = `<div class="content-wrapper">`;
    content += `<h1>${translation.recorderTitle} - ${currentDate}</h1>`;
    content += `<b>${translation.keyPoints}</b>`;
    content += `<p>Summarize the key points of the meeting.</p>`;
    content += `<b>${translation.actionItems}</b>`;
    content += `<p>List the action items assigned during the meeting.</p>`;
    content += `<b>${translation.summary}</b>`;
    content += `<p>Provide a brief summary of the meeting.</p>`;
    content += `<b>${translation.transcript}</b>`;
    content += `<p>Provide the full transcript of the meeting.</p>`;
    content += `</div>`;
    setDocumentContent(content);
    // eslint-disable-next-line
  }, []);

  //////////////////////////////////////////////////////////////
  // Filter / Truncate Logs for Debug Window
  //////////////////////////////////////////////////////////////
  const filteredBackendLogs = backendLogs.filter(
    (log) => !log.toLowerCase().includes("google"),
  );
  const whisperLogs = filteredBackendLogs.filter((log) => {
    const lower = log.toLowerCase();
    return lower.includes("whisper") || lower.includes("audio");
  });
  const truncatedJsLogs = jsLogs.slice(-MAX_LOGS);
  const truncatedBackendLogs = filteredBackendLogs.slice(-MAX_LOGS);
  const truncatedWhisperLogs = whisperLogs.slice(-MAX_LOGS);

  useEffect(() => {
    if (displayStream) {
      displayStream.getTracks().forEach((track) => {
        track.onended = () => {
          console.log("System audio track ended externally");
          setRecordSystemAudio(false);
          setDisplayStream(null);
        };
      });
    }
  }, [displayStream]);

  const commonButtonStyle = {
    textTransform: "none",
    fontSize: "1rem",
    py: 1.5,
  };

  return (
    <>
      <Container
        maxWidth="sm"
        style={{ marginTop: "50px", fontFamily: "Aptos" }}
      >
        <Card
          style={{
            padding: "20px",
            textAlign: "center",
            backgroundColor: "#f9f9f9",
            boxShadow: "0px 3px 10px rgba(0, 0, 0, 0.1)",
            borderRadius: "8px",
            position: "relative",
          }}
        >
          <CardContent>
            {isLoggedIn && userData && (
              <Tooltip
                title={`Logged in as: ${userData.name || userData.email}`}
                arrow
                placement="left"
              >
                <IconButton
                  sx={{
                    position: "absolute",
                    top: 16,
                    right: 16,
                    color: "#2196F3",
                  }}
                >
                  <User />
                </IconButton>
              </Tooltip>
            )}

            <Box
              display="flex"
              alignItems="center"
              justifyContent="center"
              mb={3}
            >
              <img
                src={LogoMeetingMemo}
                alt="Logo"
                style={{ height: "80px", marginRight: "10px" }}
              />
              <Typography variant="h5" component="h1">
                {translation.recorderTitle}
              </Typography>
            </Box>

            {!isTranscribingAudio && (
              <Box
                display="flex"
                flexDirection="row"
                alignItems="center"
                justifyContent="center"
                gap={1}
                sx={{ position: "relative", mb: 2 }}
              >
                <Button
                  variant="contained"
                  color="primary"
                  startIcon={isRecording ? <StopIcon /> : <MicIcon />}
                  onClick={isRecording ? stopRecording : startRecording}
                  sx={{
                    ...commonButtonStyle,
                    backgroundColor: isRecording ? "#2196F3" : undefined,
                    "&:hover": {
                      boxShadow: "0 0 10px rgba(0, 0, 0, 0.5)",
                    },
                  }}
                >
                  {isRecording
                    ? translation.stopRecording
                    : translation.startRecording}
                </Button>

                {!recordSystemAudio || !displayStream ? (
                  <Box
                    sx={{
                      position: "relative",
                      "&:hover .recordSystemAudioText": {
                        opacity: 1,
                        visibility: "visible",
                      },
                    }}
                  >
                    <IconButton
                      color="primary"
                      onClick={async () => {
                        const newValue = !recordSystemAudio;
                        setRecordSystemAudio(newValue);
                        if (newValue) {
                          setShowPermissionModal(true);
                        } else {
                          if (displayStream) {
                            displayStream
                              .getTracks()
                              .forEach((trk) => trk.stop());
                            setDisplayStream(null);
                          }
                        }
                      }}
                    >
                      <AddIcon />
                    </IconButton>
                    <Box
                      className="recordSystemAudioText"
                      sx={{
                        position: "absolute",
                        top: "-40px",
                        left: "-50%",
                        width: "160px",
                        backgroundColor: "#fff",
                        border: "1px solid #ccc",
                        borderRadius: "6px",
                        p: 1,
                        fontWeight: "bold",
                        textAlign: "center",
                        boxShadow: "0 2px 5px rgba(0,0,0,0.2)",
                        opacity: 0,
                        visibility: "hidden",
                        transition: "opacity 0.2s ease, visibility 0.2s ease",
                        pointerEvents: "none",
                        zIndex: 999,
                        fontSize: "12px",
                        color: "#2196F3",
                      }}
                    >
                      Record in Zoom, Teams, or other apps.
                    </Box>
                  </Box>
                ) : (
                  <Box
                    sx={{
                      position: "relative",
                      "&:hover .recordSystemAudioActiveText": {
                        opacity: 1,
                        visibility: "visible",
                      },
                    }}
                  >
                    <IconButton
                      onClick={() => setShowStopSystemAudioPrompt(true)}
                      sx={{ color: "#2196F3" }}
                    >
                      <CheckCircleIcon />
                    </IconButton>
                    <Box
                      className="recordSystemAudioActiveText"
                      sx={{
                        position: "absolute",
                        top: "-50px",
                        left: "-100%",
                        width: "220px",
                        backgroundColor: "#fff",
                        border: "1px solid #ccc",
                        borderRadius: "6px",
                        p: 1,
                        fontWeight: "bold",
                        textAlign: "center",
                        boxShadow: "0 2px 5px rgba(0,0,0,0.2)",
                        opacity: 0,
                        visibility: "hidden",
                        transition: "opacity 0.2s ease, visibility 0.2s ease",
                        pointerEvents: "none",
                        zIndex: 999,
                        fontSize: "12px",
                        color: "#2196F3",
                      }}
                    >
                      Audio from other apps (Zoom, Teams, etc.) is recorded.
                    </Box>
                  </Box>
                )}
              </Box>
            )}

            {isTranscribingAudio && (
              <Box
                className="transition-container"
                display="flex"
                alignItems="center"
                justifyContent="center"
                width="100%"
                p={3}
              >
                <CircularProgress />
                <Typography variant="h6" sx={{ ml: 2 }}>
                  {translation.transcribing}
                </Typography>
              </Box>
            )}

            {showLiveTranscriptionBox && (
              <div className="transition-container">
                <Typography variant="h6" sx={{ mb: 1, textAlign: "center" }}>
                  Recording
                </Typography>
                <Box
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    backgroundColor: "#fcfcfc",
                    p: 2,
                    boxShadow: "0px 3px 10px rgba(0, 0, 0, 0.1)",
                    borderRadius: "8px",
                    my: 1,
                    height: "80px",
                    justifyContent: "flex-start",
                  }}
                >
                  <MicIcon sx={{ fontSize: 40, color: "#64b5f6", mr: 2 }} />
                  <canvas
                    id="soundbarCanvas"
                    style={{
                      width: "100%",
                      height: "40px",
                      backgroundColor: "#f0f0f0",
                      borderRadius: "10px",
                    }}
                  ></canvas>
                </Box>
              </div>
            )}

            {!isTranscribingAudio && (
              <Box
                sx={{
                  position: "relative",
                  textAlign: "center",
                  backgroundColor: "#fcfcfc",
                  p: 2,
                  boxShadow: "0px 3px 10px rgba(0, 0, 0, 0.1)",
                  borderRadius: "8px",
                  mb: 2,
                }}
              >
                <Box
                  sx={{
                    position: "absolute",
                    top: "10px",
                    right: "35px",
                    display: "flex",
                    alignItems: "center",
                    "&:hover .uploadText": {
                      display: "inline",
                    },
                  }}
                >
                  <Typography
                    className="uploadText"
                    sx={{
                      display: "none",
                      fontSize: "12px",
                      mr: 1,
                      mt: "3px",
                      color: "#2196F3",
                      fontWeight: "bold",
                    }}
                  >
                    Upload document as template
                  </Typography>

                  <IconButton
                    component="label"
                    color="primary"
                    sx={{ mt: "3px" }}
                  >
                    <ArrowUpwardIcon />
                    <input
                      type="file"
                      hidden
                      accept=".pdf,.docx"
                      onChange={handleFileUpload}
                    />
                  </IconButton>
                </Box>

                <div
                  ref={contentEditableRef}
                  contentEditable
                  className="content-editable"
                  onClick={
                    transcriptionCompleted ? handleDocumentBoxClick : undefined
                  }
                  style={{
                    cursor: transcriptionCompleted ? "text" : "default",
                  }}
                  dangerouslySetInnerHTML={{ __html: documentContent }}
                />

                {transcriptionCompleted && (
                  <Box
                    mt={4}
                    display="flex"
                    justifyContent="center"
                    alignItems="center"
                    gap={2}
                  >
                    <Button
                      variant="outlined"
                      color="primary"
                      startIcon={<ArrowDownwardIcon />}
                      onClick={handleDownloadClick}
                      sx={{
                        ...commonButtonStyle,
                        borderColor: "#3f51b5",
                        color: "#3f51b5",
                        backgroundColor: "#fff",
                        "&:hover": {
                          backgroundColor: "#e3f2fd",
                          borderColor: "#3f51b5",
                        },
                      }}
                    >
                      {translation.download}
                    </Button>
                    <Button
                      variant="outlined"
                      color="primary"
                      startIcon={<ShareIcon />}
                      onClick={handleShare}
                      sx={{
                        ...commonButtonStyle,
                        borderColor: "#3f51b5",
                        color: "#3f51b5",
                        backgroundColor: "#fff",
                        "&:hover": {
                          backgroundColor: "#e3f2fd",
                          borderColor: "#3f51b5",
                        },
                      }}
                    >
                      Share
                    </Button>
                  </Box>
                )}
              </Box>
            )}

            {isProcessingDocument && (
              <Box
                mt={4}
                display="flex"
                justifyContent="center"
                alignItems="center"
              >
                <CircularProgress />
                <Typography variant="h6" sx={{ ml: 2 }}>
                  {translation.uploading}
                </Typography>
              </Box>
            )}

            <Modal
              open={showPermissionModal}
              onClose={() => setShowPermissionModal(false)}
              closeAfterTransition
              BackdropComponent={Backdrop}
              BackdropProps={{ timeout: 500 }}
            >
              <Fade in={showPermissionModal}>
                <div
                  style={{
                    position: "absolute",
                    top: "50%",
                    left: "50%",
                    transform: "translate(-50%, -50%)",
                    backgroundColor: "#fff",
                    padding: "20px",
                    outline: "none",
                    borderRadius: "8px",
                    textAlign: "center",
                  }}
                >
                  <img
                    src={ShareSystemAudio}
                    alt="Share System Audio Steps"
                    style={{
                      maxWidth: "100%",
                      height: "auto",
                      marginBottom: "20px",
                    }}
                  />
                  <Typography variant="h6" gutterBottom>
                    To transcribe audio from apps like Zoom and Teams, select:
                    <br />
                    1) entire screen <br />
                    2) your screen <br />
                    3) enable "share system audio" <br />
                    4) press "Share."
                  </Typography>
                  <Button
                    variant="contained"
                    color="primary"
                    sx={{ ...commonButtonStyle }}
                    onClick={async () => {
                      try {
                        const ds = await navigator.mediaDevices.getDisplayMedia(
                          {
                            audio: true,
                            video: true,
                          },
                        );
                        ds.getTracks().forEach((trk) => {
                          trk.onended = () => {
                            console.log("System audio track ended externally");
                            setRecordSystemAudio(false);
                            setDisplayStream(null);
                          };
                        });
                        setDisplayStream(ds);
                        setRecordSystemAudio(true);
                      } catch (err) {
                        console.error("Error accessing display media:", err);
                        alert(
                          "Failed to access screen sharing. System audio not recorded.",
                        );
                        setRecordSystemAudio(false);
                      } finally {
                        setShowPermissionModal(false);
                      }
                    }}
                  >
                    Proceed
                  </Button>
                </div>
              </Fade>
            </Modal>
          </CardContent>
        </Card>
      </Container>

      {/* Developer Panel for Session Management */}
      <Container maxWidth="sm" style={{ marginTop: "20px", marginBottom: "20px" }}>
        <Card style={{ padding: "15px", backgroundColor: "#f0f0f0" }}>
          <Typography variant="h6" component="h2" gutterBottom>
            Developer Panel - Recording Sessions
          </Typography>
          <Typography variant="body2" color="textSecondary" paragraph>
            Access and reprocess your recent audio recordings. Only the 5 most recent sessions are stored.
          </Typography>
          
          <Button 
            variant="contained" 
            color="primary"
            onClick={fetchRecentSessions}
            style={{ marginBottom: "15px" }}
          >
            Fetch Recent Sessions
          </Button>
          
          {recentSessions.length === 0 ? (
            <Typography variant="body1" align="center" style={{ padding: "20px" }}>
              No recent sessions found. {!isLoggedIn && "Please log in to view your sessions."}
            </Typography>
          ) : (
            <div style={{ maxHeight: "300px", overflowY: "auto" }}>
              {recentSessions.map(session => (
                <Card key={session.id} style={{ marginBottom: "10px", padding: "10px" }}>
                  <Typography variant="subtitle1" gutterBottom>
                    Session ID: {session.id}
                  </Typography>
                  <Typography variant="body2">
                    Date: {new Date(session.created_at).toLocaleString()}
                  </Typography>
                  <Typography variant="body2">
                    Duration: {Math.floor(session.duration / 60)}:{(session.duration % 60).toString().padStart(2, '0')}
                  </Typography>
                  <Typography variant="body2">
                    Status: {session.status}
                  </Typography>
                  <Box mt={1}>
                    <Button
                      variant="contained"
                      color="primary"
                      size="small"
                      disabled={isTranscribingAudio || processingSessionId === session.id}
                      onClick={() => processSessionAudio(session.id)}
                    >
                      {processingSessionId === session.id ? 
                        <><CircularProgress size={20} style={{ marginRight: "10px" }} /> Processing...</> : 
                        "Process Audio"
                      }
                    </Button>
                  </Box>
                </Card>
              ))}
            </div>
          )}
        </Card>
      </Container>

      <Modal
        open={showStopSystemAudioPrompt}
        onClose={() => setShowStopSystemAudioPrompt(false)}
        closeAfterTransition
        BackdropComponent={Backdrop}
        BackdropProps={{ timeout: 500 }}
      >
        <Fade in={showStopSystemAudioPrompt}>
          <div
            style={{
              position: "absolute",
              top: "50%",
              left: "50%",
              transform: "translate(-50%, -50%)",
              backgroundColor: "#fff",
              padding: "20px",
              outline: "none",
              borderRadius: "8px",
              textAlign: "center",
            }}
          >
            <Typography variant="h6" gutterBottom>
              Stop recording other audio?
            </Typography>
            <Box mt={2} display="flex" justifyContent="center" gap={2}>
              <Button
                variant="contained"
                color="error"
                sx={{ ...commonButtonStyle }}
                onClick={() => {
                  if (displayStream) {
                    displayStream.getTracks().forEach((t) => t.stop());
                    setDisplayStream(null);
                  }
                  setRecordSystemAudio(false);
                  setShowStopSystemAudioPrompt(false);
                }}
              >
                Stop
              </Button>
              <Button
                variant="outlined"
                sx={{ ...commonButtonStyle }}
                onClick={() => setShowStopSystemAudioPrompt(false)}
              >
                Cancel
              </Button>
            </Box>
          </div>
        </Fade>
      </Modal>

      {audioUrl && (
        <Container
          maxWidth="sm"
          style={{ marginTop: "20px", fontFamily: "Aptos" }}
        >
          <Box
            display="flex"
            flexDirection="column"
            alignItems="center"
            justifyContent="center"
          >
            <Typography variant="h6">{translation.recordedAudio}</Typography>
            <audio controls src={audioUrl} style={{ width: "100%" }} />
            <Button
              variant="contained"
              color="primary"
              startIcon={<ArrowDownwardIcon />}
              sx={{
                ...commonButtonStyle,
                mt: 2,
                "&:hover": { boxShadow: "0 0 10px rgba(0, 0, 0, 0.5)" },
              }}
              onClick={() => {
                const link = document.createElement("a");
                link.href = audioUrl;
                link.download = "recording.webm";
                document.body.appendChild(link);
                link.click();
                document.body.removeChild(link);
              }}
            >
              Download Audio
            </Button>
          </Box>
        </Container>
      )}

      {/*
        5) RENDER THE DEBUG WINDOW ONLY IF LOGGING IS ENABLED
      */}
      {!DISABLE_FRONTEND_LOGGING && (
        <DebugWindow
          jsLogs={truncatedJsLogs}
          backendLogs={truncatedBackendLogs}
          whisperLogs={truncatedWhisperLogs}
          dataSentToBackend={dataSentToBackend}
          dataReceivedFromBackend={dataReceivedFromBackend}
          extractedText={extractedText}
        />
      )}

      {showLoginModal && (
        <Modal
          open={showLoginModal}
          onClose={() => setShowLoginModal(false)}
          aria-labelledby="login-modal"
          sx={{
            display: "flex",
            alignItems: "flex-start",
            justifyContent: "center",
            overflowY: "auto",
          }}
        >
          <Container
            maxWidth="sm"
            sx={{
              mt: 8,
              mb: 4,
              bgcolor: "background.paper",
              borderRadius: 3,
              boxShadow: "0 4px 20px rgba(0,0,0,0.1)",
              p: 4,
              position: "relative",
            }}
          >
            <IconButton
              onClick={() => setShowLoginModal(false)}
              sx={{
                position: "absolute",
                right: 8,
                top: 8,
                color: "grey.500",
                "&:hover": {
                  color: "grey.700",
                  bgcolor: "grey.100",
                },
              }}
            >
              <X size={20} />
            </IconButton>

            <Box display="flex" alignItems="center" mb={4}>
              <img
                src={LogoMeetingMemo}
                alt="Logo"
                style={{ height: "50px", marginRight: "15px" }}
              />
              <Box>
                <Typography
                  variant="h5"
                  component="h2"
                  sx={{ fontWeight: 600, mb: 0.5 }}
                >
                  Log in to continue
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Choose your preferred login method
                </Typography>
              </Box>
            </Box>

            <Stack spacing={2}>
              <Button
                fullWidth
                variant="outlined"
                onClick={() => handleLoginWithGoogle()}
                startIcon={
                  <svg width="20" height="20" viewBox="0 0 24 24">
                    <path
                      fill="#4285F4"
                      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                    />
                    <path
                      fill="#34A853"
                      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                    />
                    <path
                      fill="#FBBC05"
                      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
                    />
                    <path
                      fill="#EA4335"
                      d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
                    />
                  </svg>
                }
                sx={{
                  py: 1.5,
                  color: "text.primary",
                  borderColor: "grey.300",
                  textTransform: "none",
                  fontSize: "1rem",
                  "&:hover": {
                    bgcolor: "grey.50",
                    borderColor: "grey.400",
                  },
                }}
              >
                Continue with Google
              </Button>

              <Button
                fullWidth
                variant="outlined"
                onClick={() => handleLoginProvider("facebook")}
                startIcon={<Facebook color="#1877F2" />}
                sx={{
                  py: 1.5,
                  fontSize: "1rem",
                  color: "text.primary",
                  borderColor: "grey.300",
                  textTransform: "none",
                  "&:hover": {
                    bgcolor: "grey.50",
                    borderColor: "grey.400",
                  },
                }}
              >
                Continue with Facebook
              </Button>

              <Box sx={{ position: "relative", my: 2 }}>
                <Divider>
                  <Typography
                    variant="body2"
                    color="text.secondary"
                    sx={{ px: 2 }}
                  >
                    Or continue with email
                  </Typography>
                </Divider>
              </Box>

              <TextField
                fullWidth
                type="email"
                placeholder="Enter your email"
                variant="outlined"
                size="medium"
                onChange={(e) => setEmail(e.target.value)}
                InputProps={{
                  endAdornment: <Mail size={20} color="gray" />,
                  sx: {
                    "&:hover .MuiOutlinedInput-notchedOutline": {
                      borderColor: "grey.400",
                    },
                  },
                }}
              />

              <Button
                fullWidth
                variant="contained"
                onClick={() => handleEmailLogin(email)}
                sx={{
                  py: 1.5,
                  mt: 1,
                  textTransform: "none",
                  fontSize: "1rem",
                }}
              >
                Continue
              </Button>
            </Stack>
          </Container>
        </Modal>
      )}
    </>
  );
}

export default App;
