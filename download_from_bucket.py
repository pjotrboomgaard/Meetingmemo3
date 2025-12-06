from replit.object_storage import Client

client = Client()

dest_filename = 'test_chunk.webm'
client.download_to_filename("uploaded_audio.webm", dest_filename)
