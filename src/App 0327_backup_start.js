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
  Drawer,
  List,
  ListItem,
  ListItemButton,
  ListItemText,
} from "@mui/material";
import MicIcon from "@mui/icons-material/Mic";
import StopIcon from "@mui/icons-material/Stop";
import ArrowDownwardIcon from "@mui/icons-material/ArrowDownward";
import ArrowUpwardIcon from "@mui/icons-material/ArrowUpward";
import AddIcon from "@mui/icons-material/Add";
import ShareIcon from "@mui/icons-material/Share";
import CheckCircleIcon from "@mui/icons-material/CheckCircle";
import MenuIcon from "@mui/icons-material/Menu";

import axiosInstance from "./api";
import DebugWindow from "./DebugWindow";
import LogoMeetingMemo from "./LogoMeetingMemo.png";
import ShareSystemAudio from "./ShareSystemAudio.png";
import ContentCopyIcon from "@mui/icons-material/ContentCopy";
import CodeIcon from "@mui/icons-material/Code";
// import RecordRTC from "recordrtc"; // Only if you want to keep using RecordRTC
import io from "socket.io-client";
import "./App.css";

// -------------- APP START --------------
function App() {
  //////////////////////////////////////////////////////////////
  // Constants
  //////////////////////////////////////////////////////////////
  const MAX_LOGS = 50;
  const isDev = new URLSearchParams(window.location.search).get("dev") === "true";
  const DISABLE_FRONTEND_LOGGING = !isDev;

  //////////////////////////////////////////////////////////////
  // 1) USER LOGIN STATES
  //////////////////////////////////////////////////////////////

  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [userData, setUserData] = useState(null);
  const [showLoginModal, setShowLoginModal] = useState(false);
  const [email, setEmail] = useState("");

  // On mount, check if user is logged in
  useEffect(() => {
    const checkLogin = async () => {
      try {
        const resp = await axiosInstance.get("/api/whoami");
        if (resp.data.isLoggedIn) {
          setIsLoggedIn(true);
          setUserData(resp.data.user);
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
    setUserData({ name: emailInput });
    setShowLoginModal(false);
  }

  //////////////////////////////////////////////////////////////
  // Recording-related States
  //////////////////////////////////////////////////////////////
  const [sessionId, setSessionId] = useState(null);
  const [isRecording, setIsRecording] = useState(false);

  // OPTIONAL: If we used chunk-based
  // const [apiMediaRecorder, setApiMediaRecorder] = useState(null);

  // Our live streaming references
  const [liveMediaRecorder, setLiveMediaRecorder] = useState(null);

  // UI / doc states
  const [audioUrl, setAudioUrl] = useState(null);
  const [documentContent, setDocumentContent] = useState("");
  const [isTranscribingAudio, setIsTranscribingAudio] = useState(false);
  const [isProcessingDocument, setIsProcessingDocument] = useState(false);
  const [extractedText, setExtractedText] = useState("");

  // Logging
  const [jsLogs, setJsLogs] = useState([]);
  const [backendLogs, setBackendLogs] = useState([]);
  const [dataSentToBackend, setDataSentToBackend] = useState(null);
  const [dataReceivedFromBackend, setDataReceivedFromBackend] = useState(null);

  // Others
  const [Headers, setCustomHeaders] = useState([]);
  const [showPermissionModal, setShowPermissionModal] = useState(false);
  const [combinedTextFile, setCombinedTextFile] = useState(null);
  const [recordSystemAudio, setRecordSystemAudio] = useState(false);
  const [displayStream, setDisplayStream] = useState(null);
  const [transcriptionCompleted, setTranscriptionCompleted] = useState(false);

  // For socket-based partial transcripts
  const [finalTranscription, setFinalTranscription] = useState("");
  const [currentTranscription, setCurrentTranscription] = useState("");

  // UI toggles
  const [showLiveTranscriptionBox, setShowLiveTranscriptionBox] = useState(false);
  const [showStopSystemAudioPrompt, setShowStopSystemAudioPrompt] = useState(false);
  const [audioVisualizationStream, setAudioVisualizationStream] = useState(null);
  const [recordingTime, setRecordingTime] = useState("00:00");
  const recordingInterval = useRef(null);
  const [showLogs, setShowLogs] = useState(isDev);
  const [showAudioControls, setShowAudioControls] = useState(isDev);

  useEffect(() => {
    if (isRecording) {
      const startTime = Date.now();
      recordingInterval.current = setInterval(() => {
        const elapsedTime = Date.now() - startTime;
        const minutes = Math.floor(elapsedTime / 60000);
        const seconds = Math.floor((elapsedTime % 60000) / 1000);
        setRecordingTime(
          `${minutes.toString().padStart(2, "0")}:${seconds.toString().padStart(2, "0")}`
        );
      }, 1000);
    } else {
      if (recordingInterval.current) {
        clearInterval(recordingInterval.current);
        setRecordingTime("00:00");
      }
    }
    return () => {
      if (recordingInterval.current) {
        clearInterval(recordingInterval.current);
      }
    };
  }, [isRecording]);

  //////////////////////////////////////////////////////////////
  // References
  //////////////////////////////////////////////////////////////
  const contentEditableRef = useRef(null);
  const socket = useRef(null);
  const wordBufferRef = useRef([]);

  //////////////////////////////////////////////////////////////
  // Developer Panel States
  //////////////////////////////////////////////////////////////
  const [showDevPanel, setShowDevPanel] = useState(isDev);
  const [recentSessions, setRecentSessions] = useState([]);
  const [processingSessionId, setProcessingSessionId] = useState(null);

  //////////////////////////////////////////////////////////////
  // Meeting Memos
  //////////////////////////////////////////////////////////////
  const [meetingMemos, setMeetingMemos] = useState([]);

  //////////////////////////////////////////////////////////////
  // Developer Panel Functions
  //////////////////////////////////////////////////////////////
  const processSessionAudio = async (sessId) => {
    if (!isLoggedIn) return;
    setProcessingSessionId(sessId);
    setIsTranscribingAudio(true);

    try {
      const headers = extractHeaders();
      setCustomHeaders(headers);

      const resp = await axiosInstance.post(`/api/process_session_audio/${sessId}`, {
        headers,
      });

      if (resp.data.sections) {
        const now = new Date();
        const currentDate = now.toLocaleDateString("en-GB");
        const currentTime = now.toLocaleTimeString("en-GB", {
          hour: "2-digit",
          minute: "2-digit",
        });
        const memoTitle = `Meeting Memo (${currentDate} ${currentTime}) - Reprocessed`;
        let finalContent = `<div class="content-wrapper">`;
        finalContent += `<h1>${memoTitle}</h1>`;
        resp.data.sections.forEach((sec) => {
          finalContent += `<b>${sec.header}</b>`;
          finalContent += `<p>${sec.text}</p>`;
        });
        finalContent += `</div>`;
        setDocumentContent(finalContent);
        setTranscriptionCompleted(true);

        // Save if needed
        if (isLoggedIn) {
          try {
            await axiosInstance.post("/api/save_meeting_memo", {
              content: finalContent,
            });
            console.log("Reprocessed meeting memo saved to DB");
            fetchMeetingMemos();
          } catch (err) {
            console.error("Error saving reprocessed meeting memo:", err);
          }
        }
      }
    } catch (err) {
      console.error("Error processing session audio:", err);
    } finally {
      setIsTranscribingAudio(false);
      setProcessingSessionId(null);
    }
  };

  //////////////////////////////////////////////////////////////
  // Setup: Override console.log
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    const originalConsoleLog = console.log;
    console.log = (...args) => {
      if (!DISABLE_FRONTEND_LOGGING) {
        setJsLogs((prev) => [...prev, args.join(" ")]);
      }
      originalConsoleLog(...args);
    };
    return () => {
      console.log = originalConsoleLog;
    };
  }, [DISABLE_FRONTEND_LOGGING]);

  //////////////////////////////////////////////////////////////
  // Setup: Axios interceptors
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    const reqInterceptor = axiosInstance.interceptors.request.use((request) => {
      let dataDesc =
        request.data instanceof FormData
          ? "FormData"
          : JSON.stringify(request.data);
      if (!DISABLE_FRONTEND_LOGGING) {
        setJsLogs((prev) => [
          ...prev,
          `Request sent: ${request.method.toUpperCase()} ${request.url} with data: ${dataDesc}`,
        ]);
      }
      return request;
    });

    const resInterceptor = axiosInstance.interceptors.response.use((response) => {
      let dataDesc = "";
      try {
        dataDesc = JSON.stringify(response.data);
      } catch {
        dataDesc = "Cannot stringify response.data";
      }
      if (!DISABLE_FRONTEND_LOGGING) {
        setJsLogs((prev) => [
          ...prev,
          `Response received: ${response.status} from ${response.config.url} with data: ${dataDesc}`,
        ]);
      }
      return response;
    });

    return () => {
      axiosInstance.interceptors.request.eject(reqInterceptor);
      axiosInstance.interceptors.response.eject(resInterceptor);
    };
  }, [DISABLE_FRONTEND_LOGGING]);

  //////////////////////////////////////////////////////////////
  // Setup: Periodically fetch backend logs
  //////////////////////////////////////////////////////////////
  useEffect(() => {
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

    // Example: Another type of real-time transcription event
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
  // Soundbar Visualization (Optional)
  //////////////////////////////////////////////////////////////
  // ... omitted for brevity ...
  // (You can keep your effect code if needed.)

  //////////////////////////////////////////////////////////////
  // Helper Functions
  //////////////////////////////////////////////////////////////
  const convertFloat32ToInt16 = (float32Array) => {
    const int16Array = new Int16Array(float32Array.length);
    for (let i = 0; i < float32Array.length; i++) {
      int16Array[i] = float32Array[i] * 0x7fff;
    }
    return int16Array;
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
      copyText: "Copy Text",
    },
  };
  const translation = translations["en"];

  //////////////////////////////////////////////////////////////
  // Chunk-based RecordRTC Approach (Commented Out)
  //////////////////////////////////////////////////////////////

  /*
  // async function startRecordingForAPI() {
  //   try {
  //     const resp = await axiosInstance.post("/api/create_session");
  //     const newSessionId = resp.data.session_id;
  //     setSessionId(newSessionId);

  //     const micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
  //     let combinedStream = micStream;
  //     // ... if you want to merge system audio ...
  //     const recorder = new RecordRTC(combinedStream, {
  //       type: "audio",
  //       mimeType: "audio/webm;codecs=opus",
  //       timeSlice: 30000,
  //       ondataavailable: async (blob) => {
  //         if (blob && blob.size > 0) {
  //           const formData = new FormData();
  //           formData.append("chunk", blob, "audio_chunk.webm");
  //           await axiosInstance.post(`/api/upload_audio_chunk/${newSessionId}`, formData);
  //           console.log("Uploaded chunk to session:", newSessionId);
  //         }
  //       },
  //     });
  //     recorder.startRecording();
  //     setApiMediaRecorder(recorder);
  //   } catch (err) {
  //     console.error("Error starting RecordRTC:", err);
  //     alert("Could not start chunk-based recording.");
  //   }
  // }

  // function stopRecordingForAPI() {
  //   if (!apiMediaRecorder) return;
  //   apiMediaRecorder.stopRecording(async () => {
  //     const finalBlob = apiMediaRecorder.getBlob();
  //     if (finalBlob && finalBlob.size > 0) {
  //       const formData = new FormData();
  //       formData.append("chunk", finalBlob, "audio_chunk_final.webm");
  //       await axiosInstance.post(`/api/upload_audio_chunk/${sessionId}`, formData);
  //     }
  //     setApiMediaRecorder(null);
  //   });
  // }
  */

  //////////////////////////////////////////////////////////////
  // New Real-Time PCM Streaming Approach
  //////////////////////////////////////////////////////////////
  async function startRecordingForLiveTranscription() {
    try {
      const micStream = await navigator.mediaDevices.getUserMedia({
        audio: true,
      });
      const audioContext = new (window.AudioContext || window.webkitAudioContext)();
      const sampleRate = audioContext.sampleRate;

      // Load the audio worklet
      await audioContext.audioWorklet.addModule("processor.js");

      // Create a node from the mic
      const inputNode = audioContext.createMediaStreamSource(micStream);

      // Create the AudioWorkletNode
      const recorderNode = new AudioWorkletNode(audioContext, "recorder-processor");

      // On each frame, convert and send to server
      recorderNode.port.onmessage = (e) => {
        const float32Data = e.data;
        const int16Data = convertFloat32ToInt16(float32Data);
        socket.current.emit("audio_chunk", int16Data.buffer);
      };

      // Connect mic -> worklet
      inputNode.connect(recorderNode);

      // Tell server to start
      socket.current.emit("start_transcription", { sampleRate });

      setLiveMediaRecorder({ micStream, audioContext, recorderNode });
    } catch (err) {
      alert(`Error accessing audio devices: ${err.message}`);
    }
  }

  function stopRecordingForLiveTranscription() {
    if (liveMediaRecorder) {
      liveMediaRecorder.recorderNode.disconnect();
      liveMediaRecorder.audioContext.close();
      liveMediaRecorder.micStream.getTracks().forEach((t) => t.stop());
      socket.current.emit("stop_transcription");
      setLiveMediaRecorder(null);
    }
  }

  //////////////////////////////////////////////////////////////
  // Combined Start/Stop for Real-Time Approach
  //////////////////////////////////////////////////////////////
  const startRecording = async () => {
    setIsRecording(true);
    setTranscriptionCompleted(false);
    setFinalTranscription("");
    setCurrentTranscription("");
    setShowLiveTranscriptionBox(true);

    // Just an example to reset document content
    const currentDate = new Date().toLocaleDateString("en-GB");
    let initialContent = `<div class="content-wrapper">`;
    initialContent += `<h1>${translation.recorderTitle} - ${currentDate}</h1>`;
    initialContent += `<b>${translation.keyPoints}</b>`;
    initialContent += `<p>Summarize the key points.</p>`;
    initialContent += `<b>${translation.actionItems}</b>`;
    initialContent += `<p>List the action items.</p>`;
    initialContent += `<b>${translation.summary}</b>`;
    initialContent += `<p>Brief summary.</p>`;
    initialContent += `<b>${translation.transcript}</b>`;
    initialContent += `<p>Full transcript here.</p>`;
    initialContent += `</div>`;
    setDocumentContent(initialContent);

    // If you also want chunk-based, you could uncomment:
    // await startRecordingForAPI();
    // But here we do continuous streaming:
    await startRecordingForLiveTranscription();
  };

  const stopRecording = () => {
    setIsRecording(false);
    setShowLiveTranscriptionBox(false);

    // If we had chunk-based, comment it or remove it:
    // stopRecordingForAPI();

    stopRecordingForLiveTranscription();
    setAudioVisualizationStream(null);
  };

  //////////////////////////////////////////////////////////////
  // Document, Memos, etc.
  //////////////////////////////////////////////////////////////
  const handleDocumentBoxClick = (e) => {
    const placeholder = contentEditableRef.current.querySelector(
      "#placeholder-header"
    );
    if (placeholder) {
      placeholder.remove();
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
        { responseType: "blob" }
      );

      setDataReceivedFromBackend({
        endpoint: "/api/generate_docx",
        data: "Received DOCX file",
      });

      if (!response || !response.data) {
        alert("No document data received. Check backend route.");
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
      alert("Failed to download. Check console or backend logs.");
    }
  };

  const handleCopy = () => {
    const textToCopy = contentEditableRef.current.innerText;
    navigator.clipboard.writeText(textToCopy).catch((err) => {
      console.error("Failed to copy: ", err);
    });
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
          let finalContent = `<div class="content-wrapper">${resp.data.processedText}</div>`;
          setDocumentContent(finalContent);
          setTranscriptionCompleted(true);

          if (isLoggedIn) {
            try {
              await axiosInstance.post("/api/save_meeting_memo", {
                content: finalContent,
              });
              console.log("Meeting memo saved to DB");
              fetchMeetingMemos();
            } catch (err) {
              console.error("Error saving meeting memo:", err);
            }
          }
        }
        setExtractedText(resp.data.extractedText);
      } catch (error) {
        console.error("Error uploading document:", error);
      } finally {
        setIsProcessingDocument(false);
      }
    }
  };

  // On mount, set initial doc structure
  useEffect(() => {
    const currentDate = new Date().toLocaleDateString("en-GB");
    let initialContent = `<div class="content-wrapper">`;
    initialContent += `<h1>${translation.recorderTitle} - ${currentDate}</h1>`;
    initialContent += `<b>${translation.keyPoints}</b>`;
    initialContent += `<p>Summarize the key points of the meeting.</p>`;
    initialContent += `<b>${translation.actionItems}</b>`;
    initialContent += `<p>List the action items assigned during the meeting.</p>`;
    initialContent += `<b>${translation.summary}</b>`;
    initialContent += `<p>Provide a brief summary.</p>`;
    initialContent += `<b>${translation.transcript}</b>`;
    initialContent += `<p>Full transcript here.</p>`;
    initialContent += `</div>`;
    setDocumentContent(initialContent);
    // eslint-disable-next-line
  }, []);

  //////////////////////////////////////////////////////////////
  // Fetch Meeting Memos
  //////////////////////////////////////////////////////////////
  const fetchMeetingMemos = async () => {
    if (!isLoggedIn) return;
    try {
      const resp = await axiosInstance.get("/api/list_meeting_memos");
      setMeetingMemos(resp.data);
    } catch (err) {
      console.error("Error fetching meeting memos:", err);
    }
  };

  //////////////////////////////////////////////////////////////
  // Fetch Recent Sessions
  //////////////////////////////////////////////////////////////
  const fetchRecentSessions = async () => {
    try {
      const resp = await axiosInstance.get("/api/recent_sessions");
      setRecentSessions(resp.data);
    } catch (err) {
      console.error("Error fetching recent sessions:", err);
    }
  };

  useEffect(() => {
    if (isLoggedIn) {
      fetchMeetingMemos();
    } else {
      setMeetingMemos([]);
    }
    fetchRecentSessions();
  }, [isLoggedIn]);

  //////////////////////////////////////////////////////////////
  // Logging / Debug
  //////////////////////////////////////////////////////////////
  const filteredBackendLogs = backendLogs.filter(
    (log) => !log.toLowerCase().includes("google")
  );
  const whisperLogs = filteredBackendLogs.filter((log) => {
    const lower = log.toLowerCase();
    return lower.includes("whisper") || lower.includes("audio");
  });
  const truncatedJsLogs = jsLogs.slice(-MAX_LOGS);
  const truncatedBackendLogs = filteredBackendLogs.slice(-MAX_LOGS);
  const truncatedWhisperLogs = whisperLogs.slice(-MAX_LOGS);

  // If system audio ends externally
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

  //////////////////////////////////////////////////////////////
  // Drawer State
  //////////////////////////////////////////////////////////////
  const [openMemoDrawer, setOpenMemoDrawer] = useState(false);

  //////////////////////////////////////////////////////////////
  // Common Button Style
  //////////////////////////////////////////////////////////////
  const commonButtonStyle = {
    textTransform: "none",
    fontSize: "1rem",
    py: 1.5,
  };

  const handleDevToggle = () => {
    setShowLogs(!showLogs);
    setShowAudioControls(!showAudioControls);
    setShowDevPanel(!showDevPanel);
  };

  //////////////////////////////////////////////////////////////
  // Render
  //////////////////////////////////////////////////////////////
  return (
    <>
      {/* Main container */}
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
            {/* Hamburger menu */}
            <Box
              sx={{
                position: "absolute",
                top: 16,
                left: 16,
              }}
            >
              <IconButton onClick={() => setOpenMemoDrawer(true)}>
                <MenuIcon style={{ color: "#2196F3" }} />
              </IconButton>
            </Box>

            {/* Header with Logo */}
            <Box
              display="flex"
              alignItems="center"
              justifyContent="center"
              mb={3}
              mt={1}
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

            {/* Recording Controls */}
            {!isTranscribingAudio && (
              <Box
                display="flex"
                flexDirection="row"
                alignItems="center"
                justifyContent="center"
                gap={1}
                sx={{ position: "relative", mb: 2 }}
              >
                {/* Start/Stop Recording */}
                <Box sx={{ position: "relative" }}>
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
                </Box>

                {/* System Audio Toggle (if you still want it) */}
                {!recordSystemAudio || !displayStream ? (
                  <Box sx={{ position: "relative" }}>
                    <IconButton
                      color="primary"
                      onClick={async () => {
                        const newValue = !recordSystemAudio;
                        setRecordSystemAudio(newValue);
                        if (newValue) {
                          setShowPermissionModal(true);
                        } else {
                          if (displayStream) {
                            displayStream.getTracks().forEach((t) => t.stop());
                            setDisplayStream(null);
                          }
                        }
                      }}
                    >
                      <AddIcon />
                    </IconButton>
                  </Box>
                ) : (
                  <Box sx={{ position: "relative" }}>
                    <IconButton
                      onClick={() => setShowStopSystemAudioPrompt(true)}
                      sx={{ color: "#2196F3" }}
                    >
                      <CheckCircleIcon />
                    </IconButton>
                  </Box>
                )}
              </Box>
            )}

            {/* If we are transcribing -> show progress */}
            {isTranscribingAudio && (
              <Box sx={{ width: "100%", p: 3, textAlign: "center" }}>
                <Typography variant="h6" color="primary">
                  Transcribing Audio, Generating Meeting Memo
                </Typography>
                <CircularProgress />
              </Box>
            )}

            {/* showLiveTranscriptionBox -> optional UI */}
            {showLiveTranscriptionBox && (
              <div className="transition-container">
                <Box
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    backgroundColor: "#fcfcfc",
                    p: 2,
                    boxShadow: "0px 3px 10px rgba(0, 0, 0, 0.1)",
                    borderRadius: "8px",
                    my: 1,
                    height: "60px",
                    maxWidth: "500px",
                    margin: "10px auto",
                  }}
                >
                  <MicIcon sx={{ fontSize: 32, color: "#64b5f6", mr: 2, ml: 1 }} />
                  <Box
                    sx={{
                      flex: 1,
                      position: "relative",
                      height: "40px",
                      backgroundColor: "#f0f0f0",
                      borderRadius: "10px",
                      overflow: "hidden",
                    }}
                  >
                    <Typography
                      variant="body2"
                      sx={{
                        position: "absolute",
                        right: 12,
                        top: "50%",
                        transform: "translateY(-50%)",
                        color: "#64b5f6",
                        fontWeight: "medium",
                        backgroundColor: "rgba(255, 255, 255, 0.8)",
                        padding: "2px 6px",
                        borderRadius: "4px",
                      }}
                    >
                      {recordingTime}
                    </Typography>
                  </Box>
                </Box>
              </div>
            )}

            {/* Editable Document Box */}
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
                {/* Upload Button */}
                <Box
                  sx={{
                    position: "absolute",
                    top: 10,
                    right: 35,
                    display: "flex",
                    alignItems: "center",
                  }}
                >
                  <IconButton component="label" color="primary" sx={{ mt: 1 }}>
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
                  onClick={transcriptionCompleted ? handleDocumentBoxClick : undefined}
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
                      startIcon={<ContentCopyIcon />}
                      onClick={handleCopy}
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
                      {translation.copyText}
                    </Button>
                  </Box>
                )}
              </Box>
            )}

            {/* Processing Document Indicator */}
            {isProcessingDocument && (
              <Box mt={4} textAlign="center">
                <CircularProgress />
                <Typography variant="h6" sx={{ mt: 2 }}>
                  {translation.uploading}
                </Typography>
              </Box>
            )}

            {/* Permission Modal (for system audio) */}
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
                    style={{ maxWidth: "100%", marginBottom: "20px" }}
                  />
                  <Typography variant="body1" sx={{ mb: 2, lineHeight: 1.6 }}>
                    To transcribe audio from apps like Zoom and Teams:
                  </Typography>
                  <Box sx={{ textAlign: "left", mb: 2 }}>
                    <Typography variant="body2" sx={{ mb: 1 }}>
                      1. Select "entire screen"
                    </Typography>
                    <Typography variant="body2" sx={{ mb: 1 }}>
                      2. Choose your screen
                    </Typography>
                    <Typography variant="body2" sx={{ mb: 1 }}>
                      3. Enable "share system audio"
                    </Typography>
                    <Typography variant="body2">4. Click "Share"</Typography>
                  </Box>
                  <Button
                    variant="contained"
                    color="primary"
                    sx={{ ...commonButtonStyle }}
                    onClick={async () => {
                      try {
                        const ds = await navigator.mediaDevices.getDisplayMedia({
                          audio: true,
                          video: true,
                        });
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
                        alert("Failed to access screen sharing. System audio not recorded.");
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

      {/* Stop System Audio Prompt Modal */}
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

      {/* Developer Panel */}
      {showDevPanel && (
        <Container maxWidth="sm" style={{ marginTop: "20px" }}>
          <Card sx={{ p: 2, bgcolor: "#f0f4f8", boxShadow: "0 3px 15px rgba(0,0,0,0.1)" }}>
            <Typography variant="h6" gutterBottom>
              Developer Panel - Recent Recordings
            </Typography>
            <Button
              variant="outlined"
              size="small"
              onClick={fetchRecentSessions}
              sx={{ mb: 2 }}
            >
              Refresh Sessions
            </Button>
            <Box sx={{ maxHeight: 300, overflowY: "auto" }}>
              {recentSessions.length === 0 ? (
                <Typography variant="body2" sx={{ color: "text.secondary", py: 2 }}>
                  No recent recording sessions found.
                </Typography>
              ) : (
                recentSessions.map((session) => (
                  <Card key={session.id} sx={{ mb: 1, p: 1, bgcolor: "#fff" }}>
                    <Typography variant="body2" sx={{ fontWeight: "bold" }}>
                      Session ID: {session.id}
                    </Typography>
                    <Typography variant="body2">
                      Date: {new Date(session.created_at).toLocaleString()}
                    </Typography>
                    <Typography variant="body2">
                      Duration: {Math.floor(session.duration / 60)}:
                      {(session.duration % 60).toString().padStart(2, "0")}
                    </Typography>
                    <Typography
                      variant="body2"
                      sx={{
                        color: session.chunk_count > 0 ? "green" : "red",
                        fontWeight: "bold",
                      }}
                    >
                      Audio Chunks: {session.chunk_count || 0}
                    </Typography>
                    <Button
                      variant="contained"
                      size="small"
                      sx={{ mt: 1 }}
                      onClick={() => processSessionAudio(session.id)}
                      disabled={isTranscribingAudio || processingSessionId === session.id}
                    >
                      {processingSessionId === session.id ? (
                        <>
                          Processing...{" "}
                          <CircularProgress size={16} sx={{ ml: 1 }} />
                        </>
                      ) : (
                        "Process Audio"
                      )}
                    </Button>
                  </Card>
                ))
              )}
            </Box>
          </Card>
        </Container>
      )}

      {/* Debug Window */}
      {showLogs && (
        <DebugWindow
          jsLogs={truncatedJsLogs}
          backendLogs={truncatedBackendLogs}
          whisperLogs={truncatedWhisperLogs}
          dataSentToBackend={dataSentToBackend}
          dataReceivedFromBackend={dataReceivedFromBackend}
          extractedText={extractedText}
        />
      )}

      {/* Drawer for Meeting Memos */}
      <Drawer anchor="left" open={openMemoDrawer} onClose={() => setOpenMemoDrawer(false)}>
        <Box sx={{ width: 250, p: 2 }}>
          <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", mb: 2 }}>
            <Typography variant="h6">My Meeting Memos</Typography>
            <Tooltip
              title={
                isLoggedIn
                  ? `Logged in as: ${userData?.name || userData?.email}`
                  : "Not logged in"
              }
              arrow
              placement="left"
            >
              <IconButton
                sx={{ color: "#2196F3" }}
                onClick={async () => {
                  if (!isLoggedIn) {
                    setShowLoginModal(true);
                    setOpenMemoDrawer(false);
                  } else {
                    const confirmation = window.confirm("Do you want to log out?");
                    if (confirmation) {
                      try {
                        await axiosInstance.post("/api/logout");
                        setIsLoggedIn(false);
                        setUserData(null);
                        setMeetingMemos([]);
                      } catch (error) {
                        console.error("Logout failed:", error);
                      }
                    }
                  }
                }}
              >
                <User />
              </IconButton>
            </Tooltip>
          </Box>
          {!isLoggedIn && (
            <Typography variant="body2" color="text.secondary">
              Please log in to see your saved memos.
            </Typography>
          )}
          {isLoggedIn && (
            <List>
              {meetingMemos.map((memo) => {
                return (
                  <React.Fragment key={memo.id}>
                    <ListItemButton
                      onClick={() => {
                        setDocumentContent(memo.content);
                        setTranscriptionCompleted(true);
                        setOpenMemoDrawer(false);
                      }}
                    >
                      <ListItemText
                        primary={
                          memo.content.match(/<h1>(.*?)<\/h1>/)?.[1] || "Meeting Memo"
                        }
                      />
                    </ListItemButton>
                    <Divider />
                  </React.Fragment>
                );
              })}
              {meetingMemos.length === 0 && (
                <ListItem>
                  <ListItemText primary="(No saved memos yet)" />
                </ListItem>
              )}
            </List>
          )}
        </Box>
      </Drawer>

      {/* LOGIN MODAL */}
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
            {/* Close button */}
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
                <Typography variant="h5" component="h2" sx={{ fontWeight: 600, mb: 0.5 }}>
                  Log in to continue
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Choose your preferred login method
                </Typography>
              </Box>
            </Box>

            <Stack spacing={2}>
              {/* Google */}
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
                  <Typography variant="body2" color="text.secondary" sx={{ px: 2 }}>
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

      <Button onClick={handleDevToggle} sx={{ mt: 4 }}>
        Toggle Dev Mode
      </Button>

      {/* Optionally show an audio preview if needed */}
      {audioUrl && showAudioControls && (
        <Container maxWidth="sm" style={{ marginTop: 20 }}>
          <Box display="flex" flexDirection="column" alignItems="center">
            <Typography variant="h6">{translation.recordedAudio}</Typography>
            <audio controls src={audioUrl} style={{ width: "100%" }} />
          </Box>
        </Container>
      )}
    </>
  );
}

export default App;
