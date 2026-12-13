(function () {
  "use strict";

  var SESSION_KEY = "skillscout_session_id";
  var HISTORY_KEY = "skillscout_history";

  function safeGet(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }
  function safeSet(key, value) {
    try { localStorage.setItem(key, value); } catch (e) { /* storage unavailable */ }
  }
  function safeRemove(key) {
    try { localStorage.removeItem(key); } catch (e) { /* storage unavailable */ }
  }

  var sessionId = safeGet(SESSION_KEY);
  if (!sessionId) {
    sessionId = (window.crypto && window.crypto.randomUUID)
      ? window.crypto.randomUUID()
      : "session-" + Date.now() + "-" + Math.random().toString(36).slice(2);
    safeSet(SESSION_KEY, sessionId);
  }

  var chatbox = document.getElementById("chatbox");
  var input = document.getElementById("userInput");
  var sendBtn = document.getElementById("sendBtn");
  var suggestions = document.getElementById("suggestions");

  var conversationHistory = [];
  try {
    conversationHistory = JSON.parse(safeGet(HISTORY_KEY) || "[]");
    if (!Array.isArray(conversationHistory)) conversationHistory = [];
  } catch (e) {
    conversationHistory = [];
  }

  var WELCOME =
    "Hi! I'm SkillScout, your Google Cloud Arcade GEAR badge discovery assistant.\n\n" +
    "I search the available Arcade skill badge catalog to help you:\n\n" +
    "- Discover badges related to your interests.\n" +
    "- Find relevant learning opportunities across Google Cloud topics.\n" +
    "- Compare badges and plan a suggested learning path.\n\n" +
    "My recommendations are based on the available Arcade badge catalog.\n\n" +
    "What would you like to explore?";

  function renderMarkdown(text) {
    if (window.marked && window.DOMPurify) {
      return window.DOMPurify.sanitize(window.marked.parse(text));
    }
    var div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML.replace(/\n/g, "<br>");
  }

  function isSafeUrl(url) {
    try {
      var u = new URL(url, window.location.href);
      return u.protocol === "https:" || u.protocol === "http:";
    } catch (e) {
      return false;
    }
  }

  function addMessage(text, sender, sources, save) {
    var div = document.createElement("div");
    div.className = "msg " + sender;

    if (sender === "agent") {
      div.innerHTML = renderMarkdown(text);
      div.querySelectorAll("a").forEach(function (a) {
        a.target = "_blank";
        a.rel = "noopener noreferrer";
      });

      if (sources && sources.length) {
        var sourcesDiv = document.createElement("div");
        sourcesDiv.className = "sources";
        var title = document.createElement("span");
        title.className = "sources-title";
        title.textContent = "Related learning resources";
        sourcesDiv.appendChild(title);

        sources.forEach(function (source) {
          if (!source || !isSafeUrl(source.url)) return;
          var link = document.createElement("a");
          link.href = source.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = source.name;
          sourcesDiv.appendChild(link);
        });
        div.appendChild(sourcesDiv);
      }
    } else {
      div.textContent = text;
    }

    chatbox.appendChild(div);
    chatbox.scrollTop = chatbox.scrollHeight;

    if (save !== false) {
      conversationHistory.push({ text: text, sender: sender, sources: sources || [] });
      safeSet(HISTORY_KEY, JSON.stringify(conversationHistory));
    }
    return div;
  }

  function showTyping() {
    var div = document.createElement("div");
    div.className = "typing";
    div.id = "typingIndicator";
    div.setAttribute("aria-hidden", "true");
    div.innerHTML = "<span></span><span></span><span></span>";
    chatbox.appendChild(div);
    chatbox.scrollTop = chatbox.scrollHeight;
  }

  function hideTyping() {
    var el = document.getElementById("typingIndicator");
    if (el) el.remove();
  }

  async function sendMessage() {
    var text = input.value.trim();
    if (!text) return;

    suggestions.style.display = "none";
    addMessage(text, "user");
    input.value = "";
    input.disabled = true;
    sendBtn.disabled = true;
    showTyping();

    try {
      var response = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, session_id: sessionId })
      });
      var data = await response.json();
      hideTyping();
      if (data.error) {
        addMessage(data.error, "agent");
      } else {
        addMessage(data.reply, "agent", data.sources);
      }
    } catch (err) {
      hideTyping();
      addMessage("Something went wrong. Please try again.", "agent");
    } finally {
      input.disabled = false;
      sendBtn.disabled = false;
      input.focus();
    }
  }

  // Restore history or show welcome message
  if (conversationHistory.length > 0) {
    conversationHistory.forEach(function (m) {
      addMessage(m.text, m.sender, m.sources, false);
    });
    if (conversationHistory.some(function (m) { return m.sender === "user"; })) {
      suggestions.style.display = "none";
    }
  } else {
    addMessage(WELCOME, "agent");
  }

  document.querySelectorAll("[data-suggestion]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      input.value = btn.getAttribute("data-suggestion");
      sendMessage();
    });
  });

  sendBtn.addEventListener("click", sendMessage);

  document.getElementById("clearHistoryBtn").addEventListener("click", function () {
    if (!window.confirm("Clear this conversation?")) return;
    safeRemove(HISTORY_KEY);
    safeRemove(SESSION_KEY);
    window.location.reload();
  });

  input.addEventListener("input", function () {
    if (input.value.trim()) suggestions.style.display = "none";
  });

  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter") sendMessage();
  });
})();
