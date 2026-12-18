import os
import uuid
import sqlite3
import requests
import pymupdf
import numpy as np

from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATABASE = BASE_DIR / "knowledgeai_chats.db"

OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3.2:3b"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

CHUNK_SIZE = 900
CHUNK_OVERLAP = 150
TOP_K = 5

app = FastAPI(title="KnowledgeAI")

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# --------------------------------------------------
# LOAD EMBEDDING MODEL
# --------------------------------------------------

print("Loading semantic search model...")
embedding_model = SentenceTransformer(EMBEDDING_MODEL)
print("Semantic search model loaded.")

# Uploaded documents are held in memory.
document_chunks = []


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():
    connection = get_db()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            sources TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(chat_id) REFERENCES chats(id)
        )
    """)

    connection.commit()
    connection.close()


initialize_database()


def current_time():
    return datetime.now().isoformat(timespec="seconds")


def create_chat_record(title="New Chat"):
    chat_id = str(uuid.uuid4())
    timestamp = current_time()

    connection = get_db()

    connection.execute("""
        INSERT INTO chats (id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?)
    """, (chat_id, title, timestamp, timestamp))

    connection.commit()
    connection.close()

    return chat_id


def save_message(chat_id, role, content, sources=None):
    connection = get_db()

    chat = connection.execute(
        "SELECT id FROM chats WHERE id = ?",
        (chat_id,)
    ).fetchone()

    if not chat:
        connection.close()
        raise HTTPException(status_code=404, detail="Chat not found")

    import json

    connection.execute("""
        INSERT INTO messages
        (chat_id, role, content, sources, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (
        chat_id,
        role,
        content,
        json.dumps(sources or []),
        current_time()
    ))

    connection.execute("""
        UPDATE chats
        SET updated_at = ?
        WHERE id = ?
    """, (current_time(), chat_id))

    connection.commit()
    connection.close()


# --------------------------------------------------
# CHAT MODELS
# --------------------------------------------------

class ChatCreate(BaseModel):
    title: str = "New Chat"


class ChatRename(BaseModel):
    title: str


class AskRequest(BaseModel):
    question: str
    session_id: str


# --------------------------------------------------
# TEXT CHUNKING
# --------------------------------------------------

def split_text(text):
    chunks = []
    start = 0

    while start < len(text):
        end = start + CHUNK_SIZE
        chunk = text[start:end].strip()

        if chunk:
            chunks.append(chunk)

        start += CHUNK_SIZE - CHUNK_OVERLAP

    return chunks


# --------------------------------------------------
# PDF EXTRACTION
# --------------------------------------------------

def extract_pdf(file_bytes, filename):
    chunks = []

    try:
        pdf = pymupdf.open(stream=file_bytes, filetype="pdf")

        for page_number, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()

            if not text:
                continue

            page_chunks = split_text(text)

            for chunk in page_chunks:
                chunks.append({
                    "text": chunk,
                    "filename": filename,
                    "page": page_number,
                    "embedding": None
                })

        pdf.close()

    except Exception as error:
        raise HTTPException(
            status_code=400,
            detail=f"Could not read PDF: {str(error)}"
        )

    return chunks


# --------------------------------------------------
# SEMANTIC EMBEDDINGS
# --------------------------------------------------

def create_embeddings(chunks):
    texts = [chunk["text"] for chunk in chunks]

    if not texts:
        return chunks

    embeddings = embedding_model.encode(
        texts,
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False
    )

    for index, embedding in enumerate(embeddings):
        chunks[index]["embedding"] = embedding

    return chunks


# --------------------------------------------------
# SEMANTIC SEARCH
# --------------------------------------------------

def search_documents(question, top_k=TOP_K):
    if not document_chunks:
        return []

    question_embedding = embedding_model.encode(
        [question],
        convert_to_numpy=True,
        normalize_embeddings=True
    )[0]

    scored_chunks = []

    for chunk in document_chunks:
        embedding = chunk.get("embedding")

        if embedding is None:
            continue

        score = float(np.dot(question_embedding, embedding))

        scored_chunks.append({
            "text": chunk["text"],
            "filename": chunk["filename"],
            "page": chunk["page"],
            "score": score
        })

    scored_chunks.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return scored_chunks[:top_k]


# --------------------------------------------------
# OLLAMA AI RESPONSE
# --------------------------------------------------

def generate_answer(question, context, conversation_history):
    history_text = ""

    for message in conversation_history[-12:]:
        role = "User" if message["role"] == "user" else "Assistant"

        history_text += (
            f"\n{role}: {message['content']}\n"
        )

    if context:
        context_text = ""

        for index, item in enumerate(context, start=1):
            context_text += (
                f"\n[Source {index}: {item['filename']}, "
                f"Page {item['page']}]\n"
                f"{item['text']}\n"
            )

        system_instruction = """
You are KnowledgeAI, a helpful personal study assistant.

Answer questions using the uploaded document context whenever it is relevant.

Rules:
1. Explain concepts clearly and naturally.
2. Use simple language when appropriate.
3. Do not invent facts from the uploaded documents.
4. If the documents do not contain the answer, say so clearly.
5. Use previous conversation messages to understand follow-up questions.
6. Give examples when they help explain a concept.
7. Mention source pages when using document information.
8. Avoid repeating the entire document unnecessarily.
9. Use headings and bullet points when they improve readability.
"""

    else:
        context_text = "No documents have been uploaded yet."

        system_instruction = """
You are KnowledgeAI, a helpful AI assistant.

Answer clearly and accurately.
Use simple explanations and examples when useful.
Remember the previous messages in the conversation.
If the user asks about an uploaded document but no relevant document
context is available, explain that you cannot verify the answer from it.
"""

    prompt = f"""
{system_instruction}

DOCUMENT CONTEXT:
{context_text}

PREVIOUS CONVERSATION:
{history_text}

CURRENT USER QUESTION:
{question}

Write a helpful answer:
"""

    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.3,
                    "num_ctx": 8192
                }
            },
            timeout=180
        )

        response.raise_for_status()

        data = response.json()
        answer = data.get("response", "").strip()

        if not answer:
            return "I could not generate an answer. Please try again."

        return answer

    except requests.exceptions.ConnectionError:
        raise HTTPException(
            status_code=503,
            detail="Ollama is not running. Start Ollama and try again."
        )

    except requests.exceptions.Timeout:
        raise HTTPException(
            status_code=504,
            detail="The AI took too long to respond. Please try again."
        )

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"AI error: {str(error)}"
        )


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "index.html")


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.get("/health")
def health():
    connection = get_db()

    chat_count = connection.execute(
        "SELECT COUNT(*) FROM chats"
    ).fetchone()[0]

    connection.close()

    return {
        "status": "online",
        "model": OLLAMA_MODEL,
        "embedding_model": EMBEDDING_MODEL,
        "search_type": "semantic",
        "document_count": len(set(
            item["filename"] for item in document_chunks
        )),
        "conversation_memory": "persistent",
        "saved_chats": chat_count
    }


# --------------------------------------------------
# UPLOAD PDF
# --------------------------------------------------

@app.post("/upload")
async def upload_document(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported."
        )

    file_bytes = await file.read()

    if not file_bytes:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty."
        )

    extracted_chunks = extract_pdf(
        file_bytes,
        file.filename
    )

    if not extracted_chunks:
        raise HTTPException(
            status_code=400,
            detail="No readable text was found in this PDF."
        )

    extracted_chunks = create_embeddings(extracted_chunks)

    global document_chunks

    document_chunks = [
        item for item in document_chunks
        if item["filename"] != file.filename
    ]

    document_chunks.extend(extracted_chunks)

    return {
        "message": "PDF uploaded successfully.",
        "filename": file.filename,
        "chunks": len(extracted_chunks)
    }


# --------------------------------------------------
# LIST DOCUMENTS
# --------------------------------------------------

@app.get("/documents")
def get_documents():
    documents = {}

    for chunk in document_chunks:
        filename = chunk["filename"]

        if filename not in documents:
            documents[filename] = {
                "filename": filename,
                "chunks": 0,
                "pages": set()
            }

        documents[filename]["chunks"] += 1
        documents[filename]["pages"].add(chunk["page"])

    result = []

    for document in documents.values():
        result.append({
            "filename": document["filename"],
            "chunks": document["chunks"],
            "pages": len(document["pages"])
        })

    return {"documents": result}


# --------------------------------------------------
# DELETE DOCUMENTS
# --------------------------------------------------

@app.delete("/documents")
def delete_documents():
    global document_chunks

    document_chunks = []

    return {
        "message": "All uploaded documents have been cleared."
    }


# --------------------------------------------------
# CREATE NEW CHAT
# --------------------------------------------------

@app.post("/chats")
def create_chat(request: ChatCreate):
    title = request.title.strip() or "New Chat"
    chat_id = create_chat_record(title)

    return {
        "id": chat_id,
        "title": title,
        "created_at": current_time()
    }


# --------------------------------------------------
# GET ALL CHATS
# --------------------------------------------------

@app.get("/chats")
def get_chats():
    connection = get_db()

    chats = connection.execute("""
        SELECT
            c.id,
            c.title,
            c.created_at,
            c.updated_at,
            (
                SELECT content
                FROM messages
                WHERE chat_id = c.id
                ORDER BY id DESC
                LIMIT 1
            ) AS last_message
        FROM chats c
        ORDER BY c.updated_at DESC
    """).fetchall()

    connection.close()

    return {
        "chats": [dict(chat) for chat in chats]
    }


# --------------------------------------------------
# GET CHAT MESSAGES
# --------------------------------------------------

@app.get("/chats/{chat_id}")
def get_chat(chat_id: str):
    import json

    connection = get_db()

    chat = connection.execute(
        "SELECT * FROM chats WHERE id = ?",
        (chat_id,)
    ).fetchone()

    if not chat:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Chat not found."
        )

    messages = connection.execute("""
        SELECT role, content, sources, created_at
        FROM messages
        WHERE chat_id = ?
        ORDER BY id ASC
    """, (chat_id,)).fetchall()

    connection.close()

    result_messages = []

    for message in messages:
        try:
            sources = json.loads(message["sources"] or "[]")
        except Exception:
            sources = []

        result_messages.append({
            "role": message["role"],
            "content": message["content"],
            "sources": sources,
            "created_at": message["created_at"]
        })

    return {
        "chat": dict(chat),
        "messages": result_messages
    }


# --------------------------------------------------
# RENAME CHAT
# --------------------------------------------------

@app.patch("/chats/{chat_id}")
def rename_chat(chat_id: str, request: ChatRename):
    title = request.title.strip()

    if not title:
        raise HTTPException(
            status_code=400,
            detail="Chat title cannot be empty."
        )

    connection = get_db()

    result = connection.execute("""
        UPDATE chats
        SET title = ?, updated_at = ?
        WHERE id = ?
    """, (title, current_time(), chat_id))

    connection.commit()
    connection.close()

    if result.rowcount == 0:
        raise HTTPException(
            status_code=404,
            detail="Chat not found."
        )

    return {
        "message": "Chat renamed successfully.",
        "title": title
    }


# --------------------------------------------------
# DELETE CHAT
# --------------------------------------------------

@app.delete("/chats/{chat_id}")
def delete_chat(chat_id: str):
    connection = get_db()

    chat = connection.execute(
        "SELECT id FROM chats WHERE id = ?",
        (chat_id,)
    ).fetchone()

    if not chat:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Chat not found."
        )

    connection.execute(
        "DELETE FROM messages WHERE chat_id = ?",
        (chat_id,)
    )

    connection.execute(
        "DELETE FROM chats WHERE id = ?",
        (chat_id,)
    )

    connection.commit()
    connection.close()

    return {"message": "Chat deleted successfully."}


# --------------------------------------------------
# ASK KNOWLEDGEAI
# --------------------------------------------------

@app.post("/ask")
def ask_question(request: AskRequest):
    question = request.question.strip()
    chat_id = request.session_id.strip()

    if not question:
        raise HTTPException(
            status_code=400,
            detail="Question cannot be empty."
        )

    connection = get_db()

    chat = connection.execute(
        "SELECT id, title FROM chats WHERE id = ?",
        (chat_id,)
    ).fetchone()

    connection.close()

    if not chat:
        raise HTTPException(
            status_code=404,
            detail="Chat not found. Please create a new chat."
        )

    # Get previous messages before saving the new question.
    connection = get_db()

    previous_messages = connection.execute("""
        SELECT role, content
        FROM messages
        WHERE chat_id = ?
        ORDER BY id DESC
        LIMIT 12
    """, (chat_id,)).fetchall()

    connection.close()

    conversation_history = [
        dict(message)
        for message in reversed(previous_messages)
    ]

    # Save user message.
    save_message(
        chat_id,
        "user",
        question
    )

    # Search uploaded documents.
    relevant_chunks = search_documents(question)

    # Generate AI answer.
    answer = generate_answer(
        question,
        relevant_chunks,
        conversation_history
    )

    # Prepare source citations.
    sources = []

    seen_sources = set()

    for chunk in relevant_chunks:
        source_key = (
            chunk["filename"],
            chunk["page"]
        )

        if source_key not in seen_sources:
            seen_sources.add(source_key)

            sources.append({
                "filename": chunk["filename"],
                "page": chunk["page"],
                "score": round(chunk["score"], 3)
            })

    # Save assistant response.
    save_message(
        chat_id,
        "assistant",
        answer,
        sources
    )

    # Automatically create a title from the first question.
    if chat["title"] == "New Chat":
        new_title = question[:45]

        if len(question) > 45:
            new_title += "..."

        connection = get_db()

        connection.execute("""
            UPDATE chats
            SET title = ?
            WHERE id = ?
        """, (new_title, chat_id))

        connection.commit()
        connection.close()

    return {
        "answer": answer,
        "sources": sources,
        "session_id": chat_id
    }