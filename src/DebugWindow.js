// DebugWindow.js

import React, { useState } from "react";
import { Card, Typography, Button } from "@mui/material";
import ContentCopyIcon from "@mui/icons-material/ContentCopy";

/**
 * Split an array into chunks of a specified size.
 * @param {Array} arr - The array to chunk.
 * @param {number} size - The maximum size of each chunk.
 * @returns {Array[]} An array of chunked arrays.
 */
function chunkArray(arr, size) {
  const chunks = [];
  for (let i = 0; i < arr.length; i += size) {
    chunks.push(arr.slice(i, i + size));
  }
  return chunks;
}

function PagedLogViewer({ title, logs, chunkSize = 50 }) {
  // Create array of pages, each page is an array of log lines
  const pages = chunkArray(logs, chunkSize);

  // We store the current page index in state
  const [currentPage, setCurrentPage] = useState(0);

  // Copy logs to clipboard
  const handleCopyLogs = async () => {
    const allLogs = logs.join("\n");
    try {
      await navigator.clipboard.writeText(allLogs);
      alert(`${title} copied to clipboard!`);
    } catch (err) {
      console.error("Error copying logs:", err);
      alert("Failed to copy logs. See console for details.");
    }
  };

  if (pages.length === 0) {
    return (
      <div style={{ marginBottom: "20px" }}>
        <h3>{title}</h3>
        {/* Copy button even if empty, optional: can be hidden if you prefer */}
        <Button
          variant="outlined"
          size="small"
          startIcon={<ContentCopyIcon />}
          onClick={handleCopyLogs}
          style={{ marginBottom: "5px" }}
        >
          Copy Logs
        </Button>
        <pre style={{ backgroundColor: "#fff", padding: "10px" }}>
          No logs available
        </pre>
      </div>
    );
  }

  // Grab the logs for the current page
  const currentLogs = pages[currentPage];

  return (
    <div style={{ marginBottom: "20px" }}>
      <h3>{title}</h3>
      {/* Copy button */}
      <Button
        variant="outlined"
        size="small"
        startIcon={<ContentCopyIcon />}
        onClick={handleCopyLogs}
        style={{ marginBottom: "5px" }}
      >
        Copy Logs
      </Button>

      <div
        style={{
          maxHeight: "200px",
          overflowY: "auto",
          backgroundColor: "#fff",
          padding: "10px",
          borderRadius: "5px",
        }}
      >
        <pre>{currentLogs.join("\n")}</pre>
      </div>

      {/* Pagination Controls */}
      <div style={{ marginTop: "10px" }}>
        <Button
          variant="outlined"
          size="small"
          disabled={currentPage === 0}
          onClick={() => setCurrentPage((prev) => prev - 1)}
        >
          Prev
        </Button>
        {pages.map((_, index) => (
          <Button
            key={index}
            variant={index === currentPage ? "contained" : "outlined"}
            size="small"
            onClick={() => setCurrentPage(index)}
            style={{ margin: "0 5px" }}
          >
            {index + 1}
          </Button>
        ))}
        <Button
          variant="outlined"
          size="small"
          disabled={currentPage === pages.length - 1}
          onClick={() => setCurrentPage((prev) => prev + 1)}
        >
          Next
        </Button>
      </div>
    </div>
  );
}

function DebugWindow({
  jsLogs,
  backendLogs,
  whisperLogs,
  dataSentToBackend,
  dataReceivedFromBackend,
  extractedText,
}) {
  return (
    <div
      style={{
        backgroundColor: "#f0f0f0",
        padding: "10px",
        marginTop: "20px",
        fontFamily: "monospace",
      }}
    >
      <Card
        style={{
          marginTop: "20px",
          padding: "15px",
          backgroundColor: "#f5f5f5",
        }}
      >
        <Typography variant="h6" component="h3">
          Debug Information
        </Typography>

        <Typography variant="subtitle1">
          <strong>Data Sent to Backend:</strong>
        </Typography>
        <pre
          style={{
            fontSize: "12px",
            whiteSpace: "pre-wrap",
            wordWrap: "break-word",
            maxHeight: "100px",
            overflowY: "auto",
          }}
        >
          {dataSentToBackend
            ? JSON.stringify(dataSentToBackend, null, 2)
            : "No data sent yet."}
        </pre>

        <Typography variant="subtitle1">
          <strong>Data Received from Backend:</strong>
        </Typography>
        <pre
          style={{
            fontSize: "12px",
            whiteSpace: "pre-wrap",
            wordWrap: "break-word",
            maxHeight: "100px",
            overflowY: "auto",
          }}
        >
          {dataReceivedFromBackend
            ? JSON.stringify(dataReceivedFromBackend, null, 2)
            : "No data received yet."}
        </pre>
      </Card>

      {/* Now render our PagedLogViewer for each category of logs */}
      <h2>Debug Window</h2>
      <PagedLogViewer title="JavaScript Logs" logs={jsLogs} chunkSize={50} />
      <PagedLogViewer
        title="Backend Logs (Filtered)"
        logs={backendLogs}
        chunkSize={50}
      />
      <PagedLogViewer
        title="Audio/Whisper Logs"
        logs={whisperLogs}
        chunkSize={50}
      />
    </div>
  );
}

export default DebugWindow;
