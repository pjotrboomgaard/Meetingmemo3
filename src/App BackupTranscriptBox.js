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
import ContentCopyIcon from "@mui/icons-material/ContentCopy";
import CodeIcon from "@mui/icons-material/Code";
import io from "socket.io-client";
import axiosInstance from "./api";
import DebugWindow from "./DebugWindow";

import LogoMeetingMemo from "./LogoMeetingMemo.png";
import ShareSystemAudio from "./ShareSystemAudio.png";
import "./App.css";

function App() {
  //////////////////////////////////////////////////////////////
  // Constants
  //////////////////////////////////////////////////////////////
  const MAX_LOGS = 50;
  const isDev =
    new URLSearchParams(window.location.search).get("dev") === "true";
  const DISABLE_FRONTEND_LOGGING = !isDev;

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

  /////////////////////////////////////////////////////////////////////////
  // Meeting count and upgrade modal states
  /////////////////////////////////////////////////////////////////////////
  const [meetingCount, setMeetingCount] = useState(0);
  const [showUpgradeModal, setShowUpgradeModal] = useState(false);

  // Whenever isLoggedIn changes, fetch the meetingCount.
  useEffect(() => {
    if (isLoggedIn) {
      const fetchMeetingCount = async () => {
        try {
          const resp = await axiosInstance.get("/api/meeting_count");
          setMeetingCount(resp.data.count);
        } catch (err) {
          console.error("Error fetching meeting count:", err);
        }
      };
      fetchMeetingCount();
    } else {
      // Not logged in => reset to 0
      setMeetingCount(0);
    }
  }, [isLoggedIn]);

  // If user is at 5 or more, show the "Upgrade to continue" modal
  useEffect(() => {
    if (meetingCount >= 5) {
      setShowUpgradeModal(true);
    } else {
      setShowUpgradeModal(false);
    }
  }, [meetingCount]);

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

  // UI toggles
  const [showLiveTranscriptionBox, setShowLiveTranscriptionBox] =
    useState(false);
  const [showStopSystemAudioPrompt, setShowStopSystemAudioPrompt] =
    useState(false);
  const [audioVisualizationStream, setAudioVisualizationStream] =
    useState(null);
  const [recordingTime, setRecordingTime] = useState("00:00");
  const recordingInterval = useRef(null);
  const [showLogs, setShowLogs] = useState(isDev);
  const [showAudioControls, setShowAudioControls] = useState(isDev);

  //////////////////////////////////////////////////////////////
  // 2) PRESERVE DOCUMENT CONTENT ACROSS PAGE RELOAD
  //    + CUSTOM FORMATTING FOR HEADERS
  //////////////////////////////////////////////////////////////

  // A small helper: generate today's date in dd/mm/yyyy
  const getDateString = () => {
    const d = new Date();
    const day = String(d.getDate()).padStart(2, "0");
    const month = String(d.getMonth() + 1).padStart(2, "0");
    const year = d.getFullYear();
    return `${day}/${month}/${year}`;
  };

  // CHANGED (A): Instead of storing typed changes in `documentContent` on each keystroke,
  // we track them in this ref. Then we only setDocumentContent(...) after button clicks.
  const contentEditableRef = useRef(null);
  const uncommittedDocRef = useRef("");
  const selectionRangeRef = useRef(null);

  // On mount, we set the default or load from localStorage
  useEffect(() => {
    // (In your previous code, you had a defaultContent. We'll keep that logic.)
    const today = getDateString();
    const defaultContent = `
<div class="content-wrapper">
  <b>Meeting Memo.ai - ${today}</b>
  <b>Key Points</b>
  <i>Summarize the key points of the meeting.</i>
  <b>Action Items</b>
  <i>List the action items assigned during the meeting.</i>
  <b>Summary</b>
  <i>Provide a brief summary of the meeting.</i>
  <b>Add your header here</b>

</div>`.trim();

    // If you want to load from localStorage, you can do so here:
    // const saved = localStorage.getItem("documentContent");
    // const initial = saved || defaultContent;
    // For now, let's just use defaultContent:
    setDocumentContent(defaultContent);
  }, []);

  // CHANGED (B): After documentContent changes, we re-apply it to the contentEditable
  // (meaning we only do dangerouslySetInnerHTML when doc changes from a button, etc.)
  useEffect(() => {
    if (contentEditableRef.current) {
      contentEditableRef.current.innerHTML = documentContent;
      // Attempt to restore the selection to the last known place
      if (selectionRangeRef.current) {
        restoreSelection(selectionRangeRef.current);
      }
    }
  }, [documentContent]);

  // "Help descriptions" (italics) that float over each header
  // We'll hide them after user types. We'll track a "hasUserTyped" state
  const [hasUserTyped, setHasUserTyped] = useState(false);
  const [showDescriptions, setShowDescriptions] = useState(true);

  // When user first types, fade out descriptions
  function handleUserTyping() {
    if (!hasUserTyped) {
      setHasUserTyped(true);
      setTimeout(() => setShowDescriptions(false), 500); // Faster fade
    }
  }

  // When the contentEditable div is clicked, position cursor at the header position
  const handleContentClick = (e) => {
    if (!contentEditableRef.current) return;

    // Check if we've clicked near "Add your header here"
    const html = contentEditableRef.current.innerHTML;
    if (html.includes("Add your header here")) {
      const headerIndex = html.indexOf("Add your header here");
      if (headerIndex > -1) {
        // Create a range at the header position
        const range = document.createRange();
        const textNodes = Array.from(
          contentEditableRef.current.querySelectorAll("b"),
        ).filter((node) => node.textContent.includes("Add your header here"));

        if (textNodes.length > 0) {
          range.selectNodeContents(textNodes[0]);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
          handleUserTyping(); // Fade out the placeholder
        }
      }
    }
  };

  // CHANGED (C): We have an onInput that does NOT call setDocumentContent.
  // Instead, it just updates uncommittedDocRef with the new HTML and saves the selection.
  function handleContentInput() {
    handleUserTyping();
    if (!contentEditableRef.current) return;
    uncommittedDocRef.current = contentEditableRef.current.innerHTML;
    selectionRangeRef.current = saveSelection();
  }

  // We only save to localStorage on unmount or page unload
  useEffect(() => {
    const saveContent = () => {
      if (documentContent) {
        localStorage.setItem("documentContent", documentContent);
      }
    };
    window.addEventListener("beforeunload", saveContent);
    return () => {
      window.removeEventListener("beforeunload", saveContent);
      saveContent();
    };
  }, [documentContent]);

  // A couple helper functions to track selection range:
  function saveSelection() {
    const sel = document.getSelection();
    return sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
  }
  function restoreSelection(range) {
    const sel = document.getSelection();
    if (!range || !sel) return;
    sel.removeAllRanges();
    sel.addRange(range);
  }

  //////////////////////////////////////////////////////////////
  // Timer for Recording
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    if (isRecording) {
      const startTime = Date.now();
      recordingInterval.current = setInterval(() => {
        const elapsedTime = Date.now() - startTime;
        const minutes = Math.floor(elapsedTime / 60000);
        const seconds = Math.floor((elapsedTime % 60000) / 1000);
        setRecordingTime(
          `${minutes.toString().padStart(2, "0")}:${seconds
            .toString()
            .padStart(2, "0")}`,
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
  // Example function that "commits" user-typed doc into state
  //////////////////////////////////////////////////////////////
  function commitDocToState() {
    // Grab the final typed HTML from uncommittedDocRef
    const finalDocHtml = uncommittedDocRef.current;
    if (finalDocHtml) {
      // This triggers the "useEffect" that sets .innerHTML again
      setDocumentContent(finalDocHtml);
    }
  }

  //////////////////////////////////////////////////////////////
  // References & Socket
  //////////////////////////////////////////////////////////////
  const socket = useRef(null);
  const wordBufferRef = useRef([]);

  //////////////////////////////////////////////////////////////
  // Developer Panel States
  //////////////////////////////////////////////////////////////
  const [showDevPanel, setShowDevPanel] = useState(isDev);
  const [recentSessions, setRecentSessions] = useState([]);
  const [processingSessionId, setProcessingSessionId] = useState(null);

  //////////////////////////////////////////////////////////////
  // Meeting Memos from DB
  //////////////////////////////////////////////////////////////
  const [meetingMemos, setMeetingMemos] = useState([]);
  const [selectedMemoId, setSelectedMemoId] = useState(null);

  //////////////////////////////////////////////////////////////
  // Developer Panel
  //////////////////////////////////////////////////////////////
  const processSessionAudio = async (sessionId) => {
    if (!isLoggedIn) return;
    setProcessingSessionId(sessionId);
    setIsTranscribingAudio(true);

    try {
      const headers = extractHeaders(); // from contentEditableRef
      setCustomHeaders(headers);

      const resp = await axiosInstance.post(
        `/api/process_session_audio/${sessionId}`,
        {
          headers: headers,
        },
      );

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
          finalContent += `<b>${sec.header}</b><p>${sec.text}</p>`;
        });
        finalContent += `</div>`;

        // We do a commit to state so we re-render
        uncommittedDocRef.current = finalContent;
        commitDocToState();
        setTranscriptionCompleted(true);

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
  // Override console.log to capture JS logs
  //////////////////////////////////////////////////////////////
  useEffect(() => {
    const originalConsoleLog = console.log;
    console.log = (...args) => {
      if (!DISABLE_FRONTEND_LOGGING) {
        setJsLogs((prevLogs) => [...prevLogs, args.join(" ")]);
      }
      originalConsoleLog(...args);
    };
    return () => {
      console.log = originalConsoleLog;
    };
  }, [DISABLE_FRONTEND_LOGGING]);

  //////////////////////////////////////////////////////////////
  // Axios interceptors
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
          `Request sent: ${request.method.toUpperCase()} ${
            request.url
          } with data: ${dataDesc}`,
        ]);
      }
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
        if (!DISABLE_FRONTEND_LOGGING) {
          setJsLogs((prev) => [
            ...prev,
            `Response received: ${response.status} from ${
              response.config.url
            } with data: ${dataDesc}`,
          ]);
        }
        return response;
      },
    );

    return () => {
      axiosInstance.interceptors.request.eject(reqInterceptor);
      axiosInstance.interceptors.response.eject(resInterceptor);
    };
  }, [DISABLE_FRONTEND_LOGGING]);

  //////////////////////////////////////////////////////////////
  // Periodically fetch backend logs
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
  // Socket.IO for Live Transcription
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
  // Helper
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
  // Document Box + Descriptions Overlay
  //////////////////////////////////////////////////////////////
  const handleDocumentBoxClick = () => {
    /* no-op or handle your login checks if you like */
  };
  const handleDocumentBoxFocus = () => {
    /* user focusing the box */
  };

  // CHANGED (D): On Download, commit user-typed doc to state first, then do your docx logic
  async function handleDownloadClick() {
    if (!isLoggedIn) {
      setShowLoginModal(true);
      return;
    }
    // 1) Actually commit the typed doc to state so we have an up-to-date version
    commitDocToState();
    // 2) Then do your docx logic with `documentContent` in a slight timeout
    setTimeout(() => handleDownloadDocx(), 50);
  }

  const handleDownloadDocx = async () => {
    const currentContent = documentContent; // after commit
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

  // CHANGED (E): On “Copy,” we also commit first. Then do the actual copying.
  function handleCopy() {
    commitDocToState();
    setTimeout(() => {
      const textToCopy = documentContent.replace(/<[^>]+>/g, "");
      navigator.clipboard.writeText(textToCopy).catch((err) => {
        console.error("Failed to copy: ", err);
      });
    }, 50);
  }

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
  const translation = translations.en;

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
        formData.append("is_test", "true");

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
            const now = new Date();
            const currentDate = now.toLocaleDateString("en-GB");
            const currentTime = now.toLocaleTimeString("en-GB", {
              hour: "2-digit",
              minute: "2-digit",
            });
            const memoTitle = `Meeting Memo (${currentDate} ${currentTime})`;
            let finalContent = `<div class="content-wrapper">`;
            finalContent += `<h1>${memoTitle}</h1>`;
            resp.data.sections.forEach((sec) => {
              finalContent += `<b>${sec.header}</b><p>${sec.text}</p>`;
            });
            finalContent += `</div>`;

            // commit to state so doc is updated
            uncommittedDocRef.current = finalContent;
            commitDocToState();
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
          let finalContent = `<div class="content-wrapper">${resp.data.processedText}</div>`;
          uncommittedDocRef.current = finalContent;
          commitDocToState();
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

  //////////////////////////////////////////////////////////////
  // Fetch Memos & Sessions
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
  // Filter / Truncate Logs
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
  // Drawer for Meeting Memos
  //////////////////////////////////////////////////////////////
  const [openMemoDrawer, setOpenMemoDrawer] = useState(false);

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
  // 2) PRESERVE DOCUMENT CONTENT ACROSS PAGE RELOAD
  //////////////////////////////////////////////////////////////
  // On first mount, try to load from localStorage. If none, use the default template.
  useEffect(() => {
    const savedContent = localStorage.getItem("documentContent");
    if (savedContent) {
      setDocumentContent(savedContent);
    } else {
      // If no localStorage content, set default once.
      const currentDate = new Date().toLocaleDateString("en-GB");
      let initialContent = `<div class="content-wrapper">`;
      initialContent += `<h1>Meeting Memo (${currentDate})</h1>`;
      initialContent += `<b>Key Points</b>`;
      initialContent += `<i>Summarize the key points of the meeting.</i>`;
      initialContent += `<b>Action Items</b>`;
      initialContent += `<i>List the action items assigned during the meeting.</i>>`;
      initialContent += `<b>Summary</b>`;
      initialContent += `<i>Provide a brief summary of the meeting.</i>`;
      initialContent += `<b id="placeholder-header">Add your header here</b>`;
      initialContent += `<b>Transcript</b>`;
      initialContent += `<p>Provide the full transcript of the meeting.</p>`;
      initialContent += `</div>`;

      setDocumentContent(initialContent);
    }
  }, []);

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
            <Box sx={{ position: "absolute", top: 16, left: 16 }}>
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
                {/* Start / Stop Recording */}
                <Box
                  sx={{
                    position: "relative",
                  }}
                >
                  <Button
                    variant="contained"
                    color="primary"
                    startIcon={isRecording ? <StopIcon /> : <MicIcon />}
                    onClick={(e) => {
                      if (isRecording) {
                        stopRecording();
                        // Optionally commit doc changes on stop
                        commitDocToState();
                      } else if (meetingCount >= 5 && isLoggedIn) {
                        // If meeting limit reached and logged in, show upgrade modal
                        setShowUpgradeModal(true);
                      } else if (!isLoggedIn) {
                        // If not logged in, proceed with recording (will prompt login later)
                        startRecording();
                      } else {
                        // Normal case: logged in and under limit
                        startRecording();
                      }
                    }}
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

                {/* System Audio Toggle */}
                {!recordSystemAudio || !displayStream ? (
                  <Box
                    sx={{
                      position: "relative",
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
                  </Box>
                ) : (
                  <Box
                    sx={{
                      position: "relative",
                    }}
                  >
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

            {/* Transcribing Indicator */}
            {isTranscribingAudio && (
              <Box
                className="transition-container"
                sx={{
                  width: "100%",
                  p: 3,
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  gap: 2,
                }}
              >
                <Typography variant="h6" color="primary">
                  Transcribing Audio, Generating Meeting Memo
                </Typography>
                <Box
                  sx={{ display: "flex", alignItems: "center", width: "100%" }}
                >
                  <Box sx={{ display: "flex", alignItems: "center", mr: 2 }}>
                    <Box sx={{ width: 80, height: 80, position: "relative" }}>
                      <svg viewBox="0 0 100 100" width="100%" height="100%">
                        <rect
                          x="20"
                          y="20"
                          width="60"
                          height="60"
                          fill="white"
                          stroke="#2196F3"
                        />
                        {[...Array(6)].map((_, i) => (
                          <path
                            key={i}
                            d={`M25 ${30 + i * 8} h50`}
                            stroke="#2196F3"
                            strokeWidth="2"
                            strokeDasharray="50"
                            strokeDashoffset="50"
                            style={{
                              animation: `writeLine 3s infinite`,
                              animationDelay: `${i * 0.2}s`,
                            }}
                          />
                        ))}
                        <style>
                          {`
                            @keyframes writeLine {
                              0% { stroke-dashoffset: 50; }
                              40% { stroke-dashoffset: 0; }
                              90% { stroke-dashoffset: 0; }
                              100% { stroke-dashoffset: 50; }
                            }
                          `}
                        </style>
                      </svg>
                    </Box>
                  </Box>
                  <Box
                    sx={{
                      flex: 1,
                      height: 10,
                      bgcolor: "#e0e0e0",
                      borderRadius: 5,
                      overflow: "hidden",
                    }}
                  >
                    <Box
                      sx={{
                        width: "40%",
                        height: "100%",
                        bgcolor: "#64b5f6",
                        animation: "loading 2s infinite",
                        "@keyframes loading": {
                          "0%": { transform: "translateX(-100%)" },
                          "100%": { transform: "translateX(250%)" },
                        },
                      }}
                    />
                  </Box>
                </Box>
              </Box>
            )}

            {/* Volume Bar if Recording */}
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
                  <MicIcon
                    sx={{ fontSize: 32, color: "#64b5f6", mr: 2, ml: 1 }}
                  />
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
                    <canvas
                      id="soundbarCanvas"
                      style={{ width: "100%", height: "100%" }}
                    />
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
                      backgroundColor: "#fff",
                      padding: "4px 8px",
                      borderRadius: "4px",
                      boxShadow: "0 2px 5px rgba(0,0,0,0.1)",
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

                {/* The contentEditable area (NO dangerouslySetInnerHTML on each render) */}
                <div
                  ref={contentEditableRef}
                  contentEditable
                  suppressContentEditableWarning
                  className="content-editable"
                  onClick={(e) => {
                    handleDocumentBoxClick(e);
                    handleContentClick(e);
                  }}
                  onFocus={handleDocumentBoxFocus}
                  onInput={handleContentInput}
                  style={{
                    cursor: transcriptionCompleted ? "text" : "default",
                    minHeight: "230px",
                    textAlign: "left",
                    marginBottom: "20px",
                    paddingTop: "35px", // Align with upload button tooltip
                    lineHeight: "1.8", // More space between lines
                    transition: "opacity 0.5s ease", // For smooth fading
                  }}
                />

                {/* Transcript box with header */}
                <div
                  style={{
                    position: "relative",
                    backgroundColor: "white",
                    padding: "15px",
                    borderRadius: "6px",
                    boxShadow: "0 2px 4px rgba(0,0,0,0.1)",
                    marginTop: "10px",
                  }}
                >
                  <div style={{ marginBottom: "8px" }}>
                    <b>Transcript</b>
                  </div>
                  <div
                    style={{
                      maxHeight: "150px",
                      overflowY: "auto",
                      paddingTop: "5px",
                    }}
                  >
                    {transcriptionCompleted ? (
                      <div style={{ color: "#555" }}>
                        {finalTranscription ||
                          "Transcript will appear here after recording."}
                      </div>
                    ) : (
                      <div style={{ color: "#888", fontStyle: "italic" }}>
                        Transcript will appear here after recording.
                      </div>
                    )}
                  </div>
                </div>

                {/* Removing tooltips as they're now integrated directly under headers */}

                {/* Download / Copy buttons, only after transcription */}
                {transcriptionCompleted && (
                  <Box mt={4} display="flex" justifyContent="center" gap={2}>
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

            {/* Permission Modal (System Audio) */}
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
        <Container
          maxWidth="sm"
          style={{ marginTop: "20px", fontFamily: "Aptos" }}
        >
          <Card
            sx={{
              p: 2,
              bgcolor: "#f0f4f8",
              boxShadow: "0px 3px 15px rgba(0,0,0,0.1)",
            }}
          >
            <Typography variant="h6" gutterBottom>
              Developer Panel - Recent Recordings
            </Typography>
            <Stack direction="row" spacing={2} sx={{ mb: 2 }}>
              <Button
                variant="outlined"
                size="small"
                onClick={fetchRecentSessions}
              >
                Refresh Sessions
              </Button>
              {/* CLEAR LOCAL DOC BUTTON */}
              <Button
                variant="outlined"
                size="small"
                color="error"
                onClick={() => {
                  localStorage.removeItem("documentContent");
                  setDocumentContent("");
                  setTranscriptionCompleted(false);
                  alert("Local document storage cleared!");
                }}
              >
                Clear Local Doc
              </Button>
            </Stack>
            <Box sx={{ maxHeight: "300px", overflowY: "auto" }}>
              {recentSessions.length === 0 ? (
                <Typography
                  variant="body2"
                  sx={{ color: "text.secondary", py: 2 }}
                >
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
                      disabled={
                        isTranscribingAudio ||
                        processingSessionId === session.id
                      }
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
      <Drawer
        anchor="left"
        open={openMemoDrawer}
        onClose={() => setOpenMemoDrawer(false)}
      >
        <Box sx={{ width: 250, p: 2 }}>
          <Box
            sx={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              mb: 2,
            }}
          >
            <Typography variant="h6">My Meeting Memos</Typography>

            {/* Show meetingCount and user info */}
            <Box sx={{ display: "flex", alignItems: "center" }}>
              {isLoggedIn && (
                <Typography variant="body2" sx={{ mr: 1, color: "#2196F3" }}>
                  {meetingCount}/5
                </Typography>
              )}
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
                      const confirmation = window.confirm(
                        "Do you want to log out?",
                      );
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
          </Box>

          {!isLoggedIn && (
            <Typography variant="body2" color="text.secondary">
              Please log in to see your saved memos.
            </Typography>
          )}
          {isLoggedIn && (
            <List>
              {meetingMemos.map((memo) => (
                <React.Fragment key={memo.id}>
                  <ListItemButton
                    onClick={() => {
                      setSelectedMemoId(memo.id);
                      uncommittedDocRef.current = memo.content;
                      commitDocToState();
                      setTranscriptionCompleted(true);
                      setOpenMemoDrawer(false);
                    }}
                    selected={memo.id === selectedMemoId}
                    sx={{
                      "&.Mui-selected": {
                        backgroundColor: "#e3f2fd",
                        color: "#2196F3",
                        "&:hover": {
                          backgroundColor: "#bbdefb",
                        },
                      },
                    }}
                  >
                    <ListItemText
                      primary={
                        memo.content.match(/<h1>(.*?)<\/h1>/)?.[1] ||
                        "Meeting Memo"
                      }
                    />
                  </ListItemButton>
                  <Divider />
                </React.Fragment>
              ))}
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

      {/* Upgrade Modal */}
      <Modal
        open={showUpgradeModal}
        onClose={() => {
          /* intentionally not closing automatically */
        }}
        closeAfterTransition
        BackdropComponent={Backdrop}
        BackdropProps={{ timeout: 500 }}
      >
        <Fade in={showUpgradeModal}>
          <div
            style={{
              position: "absolute",
              top: "50%",
              left: "50%",
              transform: "translate(-50%, -50%)",
              backgroundColor: "#fff",
              padding: "40px",
              outline: "none",
              borderRadius: "8px",
              textAlign: "center",
              maxWidth: "400px",
            }}
          >
            <Typography variant="h5" gutterBottom>
              Upgrade to continue
            </Typography>
            <Typography variant="body1" sx={{ mb: 2 }}>
              You have reached your free 5 meetings limit.
            </Typography>
            {/* Possibly an "Upgrade" button/link here */}
          </div>
        </Fade>
      </Modal>

      <Button onClick={handleDevToggle} sx={{ mt: 4 }}>
        Toggle Dev Mode
      </Button>

      {showDevPanel && (
        <Container
          maxWidth="sm"
          style={{ marginTop: "20px", fontFamily: "Aptos" }}
        >
          <Card
            sx={{
              p: 2,
              bgcolor: "#f0f4f8",
              boxShadow: "0px 3px 15px rgba(0,0,0,0.1)",
            }}
          >
            <Typography variant="h6" gutterBottom>
              Developer Panel - Recent Recordings
            </Typography>
            <Stack direction="row" spacing={2} sx={{ mb: 2 }}>
              <Button
                variant="outlined"
                size="small"
                onClick={fetchRecentSessions}
              >
                Refresh Sessions
              </Button>
              {/* CLEAR LOCAL DOC BUTTON */}
              <Button
                variant="outlined"
                size="small"
                color="error"
                onClick={() => {
                  localStorage.removeItem("documentContent");
                  setDocumentContent("");
                  setTranscriptionCompleted(false);
                  alert("Local document storage cleared!");
                }}
              >
                Clear Local Doc
              </Button>
            </Stack>
            <Box sx={{ maxHeight: "300px", overflowY: "auto" }}>
              {recentSessions.length === 0 ? (
                <Typography
                  variant="body2"
                  sx={{ color: "text.secondary", py: 2 }}
                >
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
                      disabled={
                        isTranscribingAudio ||
                        processingSessionId === session.id
                      }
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

      {audioUrl && showAudioControls && (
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
    </>
  );
}

export default App;
