def download_chunk_locally(session_id, chunk_seq):
  """
  Downloads the specified chunk from bucket
  to a local file (e.g., 'downloads/session_33_chunk_0.webm').
  """
  client = Client()  # from replit.object_storage import Client

  bucket_key = f"chunks/session_{session_id}_chunks/chunk_{chunk_seq}.webm"
  download_dir = "downloads"
  os.makedirs(download_dir, exist_ok=True)

  local_filename = f"session_{session_id}_chunk_{chunk_seq}.webm"
  local_path = os.path.join(download_dir, local_filename)

  try:
      client.download_to_filename(bucket_key, local_path)
      print(f"Downloaded {bucket_key} to {local_path} successfully.")
      return local_path
  except Exception as e:
      print(f"Error downloading chunk from bucket: {str(e)}")
      return None