import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

with open("test_photos/test.jpg", "rb") as f:
    img = f.read()

resp = client.models.generate_content(
    model=os.environ["GEMINI_MODEL"],
    contents=[types.Part.from_bytes(data=img, mime_type="image/jpeg"),
              "Describe this photo in one sentence and rate its aesthetics 1-10."],
)
print("VISION:", resp.text)

emb = client.models.embed_content(model=os.environ["EMBEDDING_MODEL"],
                                  contents="Chateau fine dining")
print("EMBEDDING DIMENSIONS:", len(emb.embeddings[0].values))