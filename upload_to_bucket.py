from replit.object_storage import Client

client = Client()

# Define the file path
file_path = "uploads/temp_audio_20250301012551.webm"
upload_name = "uploaded_audio.webm"  # Name in the object storage

# Read the WebM file as bytes
with open(file_path, "rb") as f:
  file_bytes = f.read()

# Upload the file to Replit Object Storage
client.upload_from_bytes(upload_name, file_bytes)


print(f"File {file_path} uploaded successfully as {upload_name}")
