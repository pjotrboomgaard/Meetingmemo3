import os
import requests
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Get the API key from environment variables
api_key = os.getenv('OPENAI_API_KEY')
if not api_key:
    raise Exception("Please set your OpenAI API key in the OPENAI_API_KEY environment variable.")

# Set the headers for the API request
headers = {
    "Authorization": f"Bearer {api_key}"
}

# Data for the API request, use a supported model like gpt-3.5-turbo
data = {
    "model": "gpt-3.5-turbo",
    "messages": [
        {"role": "user", "content": "Hello, world!"}
    ],
    "max_tokens": 5
}

# Send the request to the OpenAI API
response = requests.post(
    "https://api.openai.com/v1/chat/completions",
    headers=headers,
    json=data
)

# Output the response status and JSON data
print(f"Status code: {response.status_code}")
print(f"Response: {response.json()}")
