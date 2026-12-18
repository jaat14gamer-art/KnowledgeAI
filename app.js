
const API = "";

let currentChatId = null;
let chats = [];
let isWaiting = false;

const $ = (selector) => document.querySelector(selector);

async function api(url, options = {}) {
    const response = await fetch(API + url, options);
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
        throw new Error(data.detail || "Something went wrong.");
    }

    return data;
}

// ---------------- CHAT HISTORY SIDEBAR ----------------

function createHistorySidebar() {
    if ($("#knowledge-history")) return;

    const sidebar = $(".sidebar");
    const navItems = sidebar?.querySelector(".nav-label");

    if (!sidebar || !navItems) return;

    const history = document.createElement("div");
    history.id = "knowledge-history";

    history.innerHTML = `
        <div class="history-heading">
            <strong>CHAT HISTORY</strong>
            <button id="new-chat-button">+</button>
        </div>
        <div id="chat-history-list"></div>
    `;

    navItems.after(history);

    const style = document.createElement("style");
    style.textContent = `
        #knowledge-history {
            padding: 18px 16px;
            border-top: 1px solid var(--border);
        }
        .history-heading {
            display:flex;
            justify-content:space-between;
            align-items:center;
            font-size:11px;
            margin-bottom:12px;
            opacity:.7;
        }
        #new-chat-button {
            border:0;
            background:var(--primary);
            color:white;
            border-radius:8px;
            width:28px;
            height:28px;
            font-size:20px;
            cursor:pointer;
        }
        #chat-history-list {
            display:flex;
            flex-direction:column;
            gap:6px;
            max-height:250px;
            overflow-y:auto;
        }
        .history-item {
            display:flex;
            align-items:center;
            gap:5px;
            padding:9px;
            border-radius:9px;
            cursor:pointer;
            font-size:12px;
        }
        .history-item:hover,.history-item.active {
            background:rgba(120,90,220,.12);
        }
        .history-title {
            flex:1;
            overflow:hidden;
            white-space:nowrap;
            text-overflow:ellipsis;
        }
        .history-action {
            border:0;
            background:transparent;
            color:inherit;
            cursor:pointer;
            opacity:.6;
        }
        .history-action:hover { opacity:1; }
        .empty-history {
            font-size:12px;
            opacity:.6;
            padding:8px 0;
        }
        .chat-source {
            font-size:11px;
            margin-top:8px;
            padding:9px;
            border-radius:8px;
            background:rgba(120,90,220,.1);
        }
        .chat-source span { display:block; margin-top:4px; }
    `;
    document.head.appendChild(style);

    $("#new-chat-button").addEventListener("click", createNewChat);
}

// ---------------- CHAT LIST ----------------

async function loadChats() {
    try {
        const data = await api("/chats");
        chats = data.chats || [];
        renderChatHistory();
    } catch (error) {
        console.error("Chat history:", error);
    }
}

function renderChatHistory() {
    const list = $("#chat-history-list");
    if (!list) return;

    list.innerHTML = "";

    if (!chats.length) {
        list.innerHTML = `<div class="empty-history">No conversations yet.</div>`;
        return;
    }

    chats.forEach(chat => {
        const item = document.createElement("div");
        item.className = "history-item";

        if (chat.id === currentChatId) item.classList.add("active");

        const title = document.createElement("span");
        title.className = "history-title";
        title.textContent = chat.title || "New Chat";

        const rename = document.createElement("button");
        rename.className = "history-action";
        rename.textContent = "✎";
        rename.title = "Rename";

        const remove = document.createElement("button");
        remove.className = "history-action";
        remove.textContent = "×";
        remove.title = "Delete";

        title.onclick = () => openChat(chat.id);
        item.onclick = () => openChat(chat.id);

        rename.onclick = (event) => {
            event.stopPropagation();
            renameChat(chat.id, chat.title);
        };

        remove.onclick = (event) => {
            event.stopPropagation();
            deleteChat(chat.id);
        };

        item.append(title, rename, remove);
        list.appendChild(item);
    });
}

// ---------------- CREATE CHAT ----------------

async function createNewChat() {
    try {
        const data = await api("/chats", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: "New Chat" })
        });

        currentChatId = data.id;
        clearMessages();
        await loadChats();

        $("#questionInput")?.focus();
    } catch (error) {
        showToast(error.message);
    }
}

// ---------------- OPEN CHAT ----------------

async function openChat(id) {
    try {
        const data = await api(`/chats/${id}`);
        currentChatId = id;

        clearMessages();

        (data.messages || []).forEach(message => {
            addMessage(
                message.role,
                message.content,
                message.sources || []
            );
        });

        $("#chatMessages").scrollTop =
            $("#chatMessages").scrollHeight;

        renderChatHistory();
    } catch (error) {
        showToast(error.message);
    }
}

// ---------------- RENAME CHAT ----------------

async function renameChat(id, oldTitle) {
    const title = prompt("Enter conversation name:", oldTitle);

    if (title === null || !title.trim()) return;

    try {
        await api(`/chats/${id}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: title.trim() })
        });

        await loadChats();
        showToast("Conversation renamed.");
    } catch (error) {
        showToast(error.message);
    }
}

// ---------------- DELETE CHAT ----------------

async function deleteChat(id) {
    if (!confirm("Delete this conversation permanently?")) return;

    try {
        await api(`/chats/${id}`, { method: "DELETE" });

        if (currentChatId === id) {
            currentChatId = null;
            clearMessages();
        }

        await loadChats();

        if (chats.length) {
            await openChat(chats[0].id);
        } else {
            await createNewChat();
        }

        showToast("Conversation deleted.");
    } catch (error) {
        showToast(error.message);
    }
}

// ---------------- CHAT DISPLAY ----------------

function clearMessages() {
    const area = $("#chatMessages");
    if (area) area.innerHTML = "";
}

function addMessage(role, content, sources = []) {
    const area = $("#chatMessages");
    if (!area) return;

    const wrapper = document.createElement("div");
    wrapper.className = role === "user"
        ? "message user-message"
        : "message assistant-message";

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.textContent = content;

    wrapper.appendChild(bubble);

    if (role === "assistant" && sources.length) {
        const box = document.createElement("div");
        box.className = "chat-source";

        const heading = document.createElement("strong");
        heading.textContent = "Sources";
        box.appendChild(heading);

        sources.forEach(source => {
            const line = document.createElement("span");
            line.textContent =
                `${source.filename} — Page ${source.page}`;
            box.appendChild(line);
        });

        wrapper.appendChild(box);
    }

    area.appendChild(wrapper);
    area.scrollTop = area.scrollHeight;
}

function showTyping() {
    removeTyping();

    const typing = document.createElement("div");
    typing.id = "knowledge-typing";
    typing.textContent = "KnowledgeAI is thinking...";
    typing.style.padding = "12px";

    $("#chatMessages")?.appendChild(typing);
}

function removeTyping() {
    $("#knowledge-typing")?.remove();
}

// ---------------- SEND QUESTION ----------------

async function sendQuestion(question) {
    if (!question || isWaiting) return;

    if (!currentChatId) await createNewChat();
    if (!currentChatId) return;

    isWaiting = true;

    addMessage("user", question);
    showTyping();

    $("#questionInput").disabled = true;
    $("#sendButton").disabled = true;

    try {
        const data = await api("/ask", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                question,
                session_id: currentChatId
            })
        });

        removeTyping();
        addMessage("assistant", data.answer, data.sources || []);

        await loadChats();
    } catch (error) {
        removeTyping();
        addMessage("assistant", "Error: " + error.message);
    } finally {
        isWaiting = false;
        $("#questionInput").disabled = false;
        $("#sendButton").disabled = false;
        $("#questionInput").focus();
    }
}

// ---------------- CHAT INPUT ----------------

$("#sendButton").addEventListener("click", () => {
    const input = $("#questionInput");
    const question = input.value.trim();

    if (question) {
        input.value = "";
        sendQuestion(question);
    }
});

$("#questionInput").addEventListener("keydown", event => {
    if (event.key === "Enter") {
        event.preventDefault();
        $("#sendButton").click();
    }
});

// ---------------- PDF UPLOAD ----------------

async function uploadPDF(file) {
    if (!file) return;

    if (!file.name.toLowerCase().endsWith(".pdf")) {
        showToast("Please select a PDF file.");
        return;
    }

    if (file.size > 20 * 1024 * 1024) {
        showToast("PDF must be smaller than 20 MB.");
        return;
    }

    const message = $("#uploadMessage");
    message.textContent = "Uploading and processing PDF...";

    const formData = new FormData();
    formData.append("file", file);

    try {
        const data = await api("/upload", {
            method: "POST",
            body: formData
        });

        message.textContent =
            `${data.filename || file.name} uploaded successfully!`;

        showToast("PDF uploaded successfully!");

        await loadDocuments();

    } catch (error) {
        message.textContent = "Upload failed: " + error.message;
        showToast(error.message);
    }
}

$("#browseButton").addEventListener("click", () => {
    $("#pdfInput").click();
});

$("#uploadShortcut").addEventListener("click", () => {
    document.querySelector('[data-section="documents"]').click();
    $("#pdfInput").click();
});

$("#pdfInput").addEventListener("change", async event => {
    const file = event.target.files[0];

    if (file) await uploadPDF(file);

    event.target.value = "";
});

// ---------------- DRAG AND DROP ----------------

const dropZone = $("#dropZone");

dropZone.addEventListener("dragover", event => {
    event.preventDefault();
    dropZone.classList.add("dragging");
});

dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("dragging");
});

dropZone.addEventListener("drop", async event => {
    event.preventDefault();
    dropZone.classList.remove("dragging");

    const file = event.dataTransfer.files[0];

    if (file) await uploadPDF(file);
});

// ---------------- LOAD DOCUMENTS ----------------

async function loadDocuments() {
    try {
        const data = await api("/documents");
        const documents = data.documents || [];

        const list = $("#documentList");
        list.innerHTML = "";

        let totalChunks = 0;

        if (!documents.length) {
            list.innerHTML = `
                <div class="empty-documents">
                    Your library is empty.<br>
                    Upload a PDF to get started.
                </div>
            `;
        }

        documents.forEach(doc => {
            totalChunks += doc.chunks || 0;

            const item = document.createElement("div");
            item.className = "document-item";

            const name = document.createElement("strong");
            name.textContent = "▤ " + doc.filename;

            const details = document.createElement("small");
            details.textContent =
                `${doc.pages} pages · ${doc.chunks} chunks`;

            item.append(name, details);
            list.appendChild(item);
        });

        $("#documentCount").textContent = documents.length;
        $("#documentLabel").textContent =
            `${documents.length} files`;

        $("#chunkCount").textContent = totalChunks;

    } catch (error) {
        console.error("Document loading failed:", error);
        $("#uploadMessage").textContent =
            "Could not load documents: " + error.message;
    }
}

// ---------------- CLEAR DOCUMENTS ----------------

$("#clearDocuments").addEventListener("click", async () => {
    if (!confirm("Clear all uploaded documents?")) return;

    try {
        await api("/documents", { method: "DELETE" });
        await loadDocuments();
        showToast("All documents cleared.");
    } catch (error) {
        showToast(error.message);
    }
});

// ---------------- CLEAR CHAT ----------------

$("#clearChat").addEventListener("click", createNewChat);

// ---------------- SUGGESTIONS ----------------

document.querySelectorAll(".suggestion").forEach(button => {
    button.addEventListener("click", () => {
        sendQuestion(button.dataset.question);
    });
});

// ---------------- NAVIGATION ----------------

document.querySelectorAll(".nav-item").forEach(item => {
    item.addEventListener("click", () => {
        document.querySelectorAll(".nav-item").forEach(nav => {
            nav.classList.remove("active");
        });

        item.classList.add("active");

        const section = item.dataset.section;

        $("#currentPage").textContent =
            section === "dashboard" ? "Dashboard" :
            section === "documents" ? "My Documents" :
            "AI Assistant";

        if (section === "documents") {
            $("#documentsSection").scrollIntoView({
                behavior: "smooth",
                block: "start"
            });
        } else if (section === "assistant") {
            $("#assistantSection").scrollIntoView({
                behavior: "smooth",
                block: "start"
            });
        } else {
            $("#dashboardSection").scrollIntoView({
                behavior: "smooth",
                block: "start"
            });
        }
    });
});

// ---------------- THEME TOGGLE ----------------

const themeToggle = $("#themeToggle");

if (localStorage.getItem("knowledgeai-theme") === "dark") {
    document.body.classList.add("dark-theme");
    themeToggle.textContent = "☀";
}

themeToggle.addEventListener("click", () => {
    document.body.classList.toggle("dark-theme");

    const dark = document.body.classList.contains("dark-theme");

    localStorage.setItem(
        "knowledgeai-theme",
        dark ? "dark" : "light"
    );

    themeToggle.textContent = dark ? "☀" : "☾";
});

// ---------------- TOAST ----------------

function showToast(message) {
    const toast = $("#toast");

    toast.textContent = message;
    toast.classList.add("show");

    clearTimeout(toast.timer);

    toast.timer = setTimeout(() => {
        toast.classList.remove("show");
    }, 3000);
}

// ---------------- AI STATUS ----------------

async function checkHealth() {
    try {
        const data = await api("/health");

        $("#aiStatus").innerHTML = `
            <span class="status-dot"></span>
            ${data.status === "online" ? "AI Online" : "AI Offline"}
        `;
    } catch {
        $("#aiStatus").textContent = "AI Offline";
    }
}

// ---------------- START APPLICATION ----------------

async function initializeKnowledgeAI() {
    createHistorySidebar();

    await checkHealth();
    await loadDocuments();
    await loadChats();

    if (chats.length) {
        await openChat(chats[0].id);
    } else {
        await createNewChat();
    }

    console.log("KnowledgeAI ready.");
}

document.addEventListener(
    "DOMContentLoaded",
    initializeKnowledgeAI
);
