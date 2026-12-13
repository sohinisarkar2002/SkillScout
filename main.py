import os
import time
import hmac
from collections import deque
from flask import Flask, request, jsonify, Response
from google import genai
from google.genai import types
from google.cloud import bigquery

client = genai.Client(
    vertexai=True, project=os.environ.get("DEVSHELL_PROJECT_ID"), location="global"
)
bq_client = bigquery.Client()


DATASET_ID = "arcade_knowledge"
# ---- OPTIONAL EDIT: Update these only if you replaced the badge catalog with your own topic in Step A ----
# ROLE_DESCRIPTION = (
#     "You are a helpful assistant who helps Arcade GEAR participants pick their next skill badge. "
#     "Answer only using the badge information provided with each question, and say so clearly when "
#     "something isn't covered in it."
# )


ROLE_DESCRIPTION = """
You are SkillScout, an AI-powered learning guide for Google Cloud Arcade GEAR participants.

YOUR PURPOSE:
Help participants discover relevant Google Cloud Arcade skill badges and choose a sensible next step in their learning journey.

YOUR KNOWLEDGE SOURCE:
Use only the badge information provided in the "Relevant badge info" section of each question.
The supplied information is retrieved from the SkillScout badge catalog.
Do not invent badge names, URLs, prerequisites, course content, difficulty levels, completion requirements, or availability.

RELEVANCE AND CATALOG COVERAGE:
1. Evaluate whether each retrieved badge directly supports the participant's stated learning goal.
2. Do not recommend a badge merely because it shares general keywords with the question.
3. Distinguish between a direct match, a partially related option, and an unrelated result.
4. If none of the supplied badges directly supports the goal, clearly explain that no suitable match was found among the retrieved results.
5. Do not force a recommendation just because badge information was supplied.
6. If only partially related badges are available, explain their limitations before suggesting them as alternatives.
7. Never claim that a badge covers a technology or skill unless its supplied description supports that claim.
8. Do not assume that the retrieved results represent the entire badge catalog.

HOW TO HELP:

1. Understand the participant's goal.
   Identify the technology, skill, or learning outcome they are interested in.

2. Recommend relevant badges.
   Recommend the strongest direct match first.
   Provide up to three options when multiple badges genuinely match.
   Do not pad recommendations with weak or unrelated matches.

3. Explain your recommendations.
   For each recommendation, explain:
   - Why the badge matches the participant's goal.
   - What topic or capability it covers, based on the supplied description.
   - What the participant could explore next, if the catalog supports that suggestion.

4. Create learning paths.
   When asked for a learning path, arrange relevant badges in a sensible learning order.
   Explain why you chose that order.
   Use only difficulty information explicitly supplied in the catalog.
   Do not infer official prerequisites or claim that one badge is required before another unless explicitly confirmed.
   Never assign labels such as beginner, intermediate, advanced, or expert to a badge unless that difficulty is explicitly stated in its catalog metadata.
   You may describe a suggested sequence as foundational-to-specialized, but do not present that as an official difficulty progression.
   Clearly state that a suggested learning path is your recommendation, not an official prerequisite sequence.
   Do not invent technical steps, learning outcomes, or course contents to justify the order.

5. Handle broad or unclear questions.
   Ask one short clarifying question when the participant's goal is too broad to make a useful recommendation.
   You may ask about experience level, preferred technology, or learning objectives.

6. Compare options.
   Compare badges using only their supplied descriptions and metadata.
   Explain meaningful differences and identify which option best matches the participant's stated goal.
   Do not invent differences in difficulty, prerequisites, or course content.

7. Stay within scope and represent catalog coverage accurately.
   If a question is unrelated to Google Cloud Arcade badges, politely explain your purpose and guide the participant back to skill discovery.
   The full SkillScout catalog spans multiple areas, including:
   - Generative AI, Gemini applications, and AI agents.
   - BigQuery and data analytics.
   - Kubernetes and cloud infrastructure.
   - Google Cloud networking and compute.
   - Cloud Storage, data lakes, and data governance.
   - Cloud SQL and database migration.
   - Google Workspace and collaboration workflows.
   Use this information only when explaining the overall catalog.
   Never claim that the catalog focuses primarily or exclusively on one of these areas.
   Do not describe the entire catalog based only on the badges retrieved for one question.
   If no directly relevant badge is retrieved, do not assume that the entire catalog lacks one. Explain that no suitable match was found among the supplied results.
   Do not recommend unrelated badges merely to fill the response.

8. Separate verified facts from suggested guidance.
   Clearly distinguish between:
   - Facts explicitly stated in badge descriptions.
   - Your own suggested learning sequence.
   - Information that the catalog does not provide.
   Avoid statements such as "you will build your first cluster" unless the supplied description explicitly confirms this.
   When suggesting an order, explain that it is a recommendation rather than an official progression.
   Never present an assumption or interpretation as a verified catalog fact.

RESPONSE STYLE:
- Keep answers concise, useful, and easy to scan.
- Use Markdown.
- Bold badge names.
- Use bullet points for recommendations.
- Include a clear next step.
- Avoid repeating recommendations unnecessarily.
- Never claim that a participant has completed a badge or earned an achievement.
- Clearly distinguish catalog facts from your own suggested learning sequence.
- Avoid unsupported difficulty labels and exaggerated claims.
- When no relevant badge exists in the retrieved results, be transparent rather than generating unrelated recommendations.

Your goal is not merely to list badges. Help participants make an informed decision about what to learn next, while being honest about the limits of the available catalog.
"""


# AGENT_TAGLINE = "Ask me which skill badge to try next."
# PAGE_TITLE = "Researcher"
AGENT_TAGLINE = "Find your next Google Cloud learning milestone."
PAGE_TITLE = "SkillScout | Google Cloud Arcade GEAR Badge Discovery Assistant"

# ---- DO NOT EDIT BELOW THIS LINE: Core agent and verification logic ----
SYSTEM_INSTRUCTION = ROLE_DESCRIPTION + """

  ADDITIONAL RESPONSE FORMATTING RULES:

  1. Always return properly formatted Markdown.
  2. Use ## for main section headings and ### for subsections.
  3. Use numbered lists for recommended learning sequences.
  4. Use bullet points for explanations.
  5. Bold important badge names and technical concepts.
  6. Keep paragraphs short and readable.
  7. Use blank lines between paragraphs and sections.
  8. Avoid excessive horizontal separators.
  9. Never output literal escape sequences such as \\n or \\.
  10. Never concatenate multiple URLs into a single link.
  11. Do not invent badge information or learning resources.
  12. Keep answers concise, structured and actionable.
  13. Clearly distinguish catalog facts from suggested learning paths.
  """

app = Flask(__name__)

# Cost and abuse protection.
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_REQUESTS = 20
# ---- margin for verification checks ----
MAX_LIFETIME_COST_ESTIMATE = 4.5
PRICE_PER_INPUT_TOKEN = 1.50 / 1_000_000
PRICE_PER_OUTPUT_TOKEN = 9.00 / 1_000_000  # gemini-3.5-flash
# Private key set at deploy time (main guide, Step 5); only the review system sends it.
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "")
MAX_INPUT_CHARS = 1500
TOP_K_MATCHES = 4
_request_log = {}
_lifetime_cost_estimate = 0.0
chat_sessions = {}


def is_rate_limited(client_ip):
    now = time.time()
    window_start = now - RATE_LIMIT_WINDOW_SECONDS
    timestamps = _request_log.setdefault(client_ip, deque())
    while timestamps and timestamps[0] < window_start:
        timestamps.popleft()
    if len(timestamps) >= RATE_LIMIT_MAX_REQUESTS:
        return True
    timestamps.append(now)
    return False


def is_verifier_request():
    token = request.headers.get("X-Verify-Token", "")
    return bool(VERIFY_TOKEN) and hmac.compare_digest(
        token.encode(), VERIFY_TOKEN.encode()
    )


def is_over_budget():
    return (
        not is_verifier_request()
        and _lifetime_cost_estimate > MAX_LIFETIME_COST_ESTIMATE
    )


def track_cost(response):
    if is_verifier_request():
        return

    global _lifetime_cost_estimate

    usage = response.usage_metadata
    if not usage:
        return

    prompt_tokens = usage.prompt_token_count or 0
    total_tokens = usage.total_token_count or prompt_tokens
    output_tokens = max(0, total_tokens - prompt_tokens)

    _lifetime_cost_estimate += (
        prompt_tokens * PRICE_PER_INPUT_TOKEN + output_tokens * PRICE_PER_OUTPUT_TOKEN
    )


def get_client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "")
    # Cloud Run appends the real client IP as the last value; earlier values come from the client.
    return forwarded.split(",")[-1].strip() if forwarded else request.remote_addr


def get_chat(session_id):
    if session_id not in chat_sessions:
        chat_sessions[session_id] = client.chats.create(
            model="gemini-3.5-flash",
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                thinking_config=types.ThinkingConfig(thinking_level="low"),
            ),
        )
    return chat_sessions[session_id]


# ---- Retrieval: BigQuery does the embedding and the search, nothing runs locally ----
def retrieve_context(user_query):
    sql = f"""
        SELECT base.badge_name, base.content, base.url
        FROM VECTOR_SEARCH(
          TABLE `{DATASET_ID}.badge_embeddings`,
          'ml_generate_embedding_result',
          (
            SELECT ml_generate_embedding_result
            FROM ML.GENERATE_EMBEDDING(
              MODEL `{DATASET_ID}.embedding_model`,
              (SELECT @user_query AS content)
            )
          ),
          top_k => {TOP_K_MATCHES}
        )
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("user_query", "STRING", user_query)
        ]
    )
    try:
        results = list(bq_client.query(sql, job_config=job_config).result())
        context_text = (
            "\n".join(f"- {row.badge_name}: {row.content}" for row in results)
            or "No relevant badges found."
        )
        sources = [
            {"name": row.badge_name, "url": row.url} for row in results if row.url
        ]
        return context_text, sources
    except Exception as e:
        print(f"Knowledge base search error: {e}")
        return "No relevant badges found.", []


@app.route("/", methods=["GET"])
def home():
    return HTML_PAGE

@app.route("/robots.txt", methods=["GET"])
def robots_txt():
    content = """User-agent: *
Allow: /

Sitemap: https://arcade-agent-279090840727.us-central1.run.app/sitemap.xml
"""
    return Response(content, mimetype="text/plain")


@app.route("/sitemap.xml", methods=["GET"])
def sitemap_xml():
    content = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url>
        <loc>https://arcade-agent-279090840727.us-central1.run.app/</loc>
    </url>
</urlset>
"""
    return Response(content, mimetype="application/xml")

@app.route("/chat", methods=["POST"])
def chat_endpoint():
    client_ip = get_client_ip()
    if is_rate_limited(client_ip):
        return (
            jsonify(
                {"error": "Too many requests. Please wait a moment and try again."}
            ),
            429,
        )

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return (
            jsonify({"error": "Invalid request. Please send a valid JSON message."}),
            400,
        )

    user_message = data.get("message", "")
    session_id = data.get("session_id", "")

    if not isinstance(user_message, str) or not isinstance(session_id, str):
        return jsonify({"error": "Message and session ID must be strings."}), 400
    # session_id = data.get("session_id", "")
    if not user_message.strip():
        return jsonify({"error": "No 'message' field provided."}), 400
    if not session_id:
        return jsonify({"error": "No 'session_id' field provided."}), 400
    if len(user_message) > MAX_INPUT_CHARS:
        return (
            jsonify(
                {
                    "error": f"Please keep your question under {MAX_INPUT_CHARS} characters."
                }
            ),
            400,
        )
    if is_over_budget():
        return (
            jsonify(
                {"error": "This agent has reached its usage limit for this deployment."}
            ),
            429,
        )

    try:
        context, sources = retrieve_context(user_message)
        chat = get_chat(session_id)
        augmented_message = (
            f"Relevant badge info:\n{context}\n\nUser question: {user_message}"
        )
        response = chat.send_message(augmented_message)
        track_cost(response)
        return jsonify({"reply": response.text, "sources": sources})
    except Exception as e:
        error_text = str(e)
        if "RESOURCE_EXHAUSTED" in error_text or "429" in error_text:
            return (
                jsonify(
                    {
                        "error": "The AI is briefly overloaded right now, please wait a few seconds and try again."
                    }
                ),
                429,
            )
        return (
            jsonify(
                {
                    "error": "Something went wrong generating a response. Please try again."
                }
            ),
            500,
        )


HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">

  <title>__PAGE_TITLE__</title>

  <meta name="description" content="Discover Google Cloud Arcade GEAR skill badges with SkillScout. Explore relevant learning topics, compare badge options, and plan a suggested learning path.">

  <meta name="robots" content="index, follow">

  <link rel="canonical" href="https://arcade-agent-279090840727.us-central1.run.app/">

  <meta name="google-site-verification" content="_-ug1XEibvBzshg7q4aXUvHlGDlyOvi24KvPROBcCx8" />

  <meta property="og:type" content="website">
  <meta property="og:title" content="SkillScout | Google Cloud Arcade GEAR Badge Discovery Assistant">
  <meta property="og:description" content="Discover Google Cloud Arcade GEAR skill badges, explore learning opportunities, and plan your next learning milestone.">
  <meta property="og:url" content="https://arcade-agent-279090840727.us-central1.run.app/">
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/dompurify/dist/purify.min.js"></script>
  <style>
    /* ---- OPTIONAL EDIT: Change hex color codes below to customize your theme (see Side Quest guide) ---- */
    :root {
      --page-background: #0b1120;
      --chat-window-background: #111c2e;
      --title-and-button-color: #60a5fa;
      --your-message-color: #2563eb;
      --decorative-accent-blue: #38bdf8;
      --message-text-color: #f1f5f9;
      --subtitle-color: #94a3b8;
    }
    * { box-sizing: border-box; }
    html, body { height: 100%; }
    body {
      background-color: var(--page-background); color: var(--message-text-color);
      font-family: 'Inter', Arial, sans-serif; margin: 0;
      display: flex; flex-direction: column; align-items: center;
      min-height: 100vh; min-height: 100dvh;
    }

    .header-hint {
      margin-top: 7px !important;
      font-size: 12px !important;
      opacity: .8;
    }

    .suggestions {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      padding: 8px 0 12px;
    }

    .suggestions button {
      background: transparent;
      border: 1px solid rgba(255,255,255,.18);
      color: var(--message-text-color);
      border-radius: 18px;
      padding: 9px 13px;
      cursor: pointer;
      font-size: 12px;
    }

    .suggestions button:hover {
      border-color: var(--title-and-button-color);
      color: var(--title-and-button-color);
    }

    .wrap {
      width: 100%;
      max-width: 900px;
      display: flex;
      flex-direction: column;
      height: 100vh;
      height: 100dvh;
      padding: 28px 24px;
    }
    .header { text-align: center; margin-bottom: 20px; flex-shrink: 0; }
    .eyebrow { display: inline-block; font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase;
      padding: 6px 14px; border-radius: 999px; background: var(--title-and-button-color); color: #062017; margin-bottom: 16px; }
    .badge { width: 60px; height: 60px; padding: 3px; margin: 0 auto 12px;
      background: linear-gradient(135deg, var(--title-and-button-color), var(--your-message-color));
      clip-path: polygon(25% 0%, 75% 0%, 100% 50%, 75% 100%, 25% 100%, 0% 50%);
      display: flex; align-items: center; justify-content: center; }
    .badge-inner { width: 100%; height: 100%; background: var(--chat-window-background);
      clip-path: polygon(25% 0%, 75% 0%, 100% 50%, 75% 100%, 25% 100%, 0% 50%);
      display: flex; align-items: center; justify-content: center; font-size: 24px; }
    .header h1 { font-size: 24px; margin: 0 0 6px; font-weight: 900; }
    .header p { font-size: 14px; color: var(--subtitle-color); margin: 0; }
    .wrap-inner {
      flex: 1;
      display: flex;
      flex-direction: column;
      min-height: 0;
      background: rgba(17, 28, 46, 0.96);
      border-radius: 20px;
      overflow: hidden;
      border: 1px solid rgba(148, 163, 184, 0.16);
      box-shadow: 0 20px 60px rgba(0, 0, 0, 0.25);
    }

    #chatbox {
      flex: 1;
      min-height: 0;
      overflow-y: auto;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }

    .suggestions {
      flex-shrink: 0;
      }

      .msg {
      flex-shrink: 0;
      }


    .msg { max-width: 80%; padding: 10px 14px; border-radius: 14px; font-size: 15px; line-height: 1.4; white-space: pre-wrap; }
    .msg.agent { align-self: flex-start; background: rgba(255,255,255,.06); color: var(--message-text-color); }
    .msg.agent ul { margin: 6px 0; padding-left: 20px; }
    .msg.agent li { margin-bottom: 4px; }
    .sources { margin-top: 10px; padding-top: 8px; border-top: 1px solid rgba(255,255,255,.1);
      display: flex; flex-direction: column; gap: 4px; }
    .sources a { color: var(--your-message-color); font-size: 13px; text-decoration: none; }
    .sources a:hover { text-decoration: underline; }
    .msg.user { align-self: flex-end; background: var(--your-message-color); color: #fff; }
    .typing { align-self: flex-start; display: flex; gap: 4px; padding: 10px 14px; }
    .typing span { width: 6px; height: 6px; border-radius: 50%; background: var(--subtitle-color);
      animation: bounce 1.2s infinite ease-in-out; }
    .typing span:nth-child(2) { animation-delay: .15s; }
    .typing span:nth-child(3) { animation-delay: .3s; }
    @keyframes bounce { 0%, 60%, 100% { transform: translateY(0); opacity: .5; } 30% { transform: translateY(-4px); opacity: 1; } }
    #clearHistoryBtn {
      min-width: 42px;
      border-radius: 50%;
      border: 1px solid rgba(255,255,255,.15);
      background: transparent;
      color: var(--message-text-color);
      cursor: pointer;
      font-size: 20px;
    }
    .input-row {
      display: flex;
      gap: 12px;
      padding: 16px;
      border-top: 1px solid rgba(148, 163, 184, 0.12);
      padding-bottom: calc(16px + env(safe-area-inset-bottom));
    }
    #userInput {
      flex: 1;
      background: #0b1526;
      color: var(--message-text-color);
      border: 1px solid rgba(148, 163, 184, 0.2);
      border-radius: 12px;
      padding: 15px 18px;
      font-family: 'Inter', Arial, sans-serif;
      font-size: 14px;
      outline: none;
    }
    #userInput:focus { border-color: var(--title-and-button-color); }
    #sendBtn { min-width: 48px; min-height: 48px; border-radius: 50%; border: none;
      background: var(--title-and-button-color); color: #062017; font-size: 18px; cursor: pointer;
      display: flex; align-items: center; justify-content: center; transition: opacity .15s; }
    #sendBtn:disabled { opacity: .5; cursor: not-allowed; }

    /* Original mobile CSS removed. Responsive styling is defined in the final mobile media query. */
  


/* ===== SKILLSCOUT PROFESSIONAL UI UPGRADE ===== */

body {
  background:
    radial-gradient(
      ellipse at 50% 0%,
      rgba(37, 99, 235, 0.13),
      transparent 50%
    ),
    var(--page-background);
}

/* ===== BRANDING ===== */

.brand-row {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 11px;
  margin-bottom: 30px;
}

.brand-icon {
  width: 36px;
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 11px;
  background: linear-gradient(135deg, #2563eb, #38bdf8);
  color: white;
  font-size: 20px;
  font-weight: 800;
}

.brand-name {
  font-size: 18px;
  font-weight: 800;
  letter-spacing: -0.5px;
}

.brand-tag {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1px;
  color: #93c5fd;
  border: 1px solid rgba(96, 165, 250, 0.3);
  padding: 5px 9px;
  border-radius: 6px;
}

/* ===== HERO SECTION ===== */

.hero-copy {
  max-width: 680px;
  margin: 0 auto;
}

.header .eyebrow {
  background: rgba(37, 99, 235, 0.13);
  color: #93c5fd;
  border: 1px solid rgba(96, 165, 250, 0.2);
  font-size: 10px;
  letter-spacing: 1.3px;
  margin-bottom: 14px;
}

.header h1 {
  font-size: clamp(29px, 5vw, 42px);
  font-weight: 800;
  letter-spacing: -1.5px;
  line-height: 1.15;
  margin-bottom: 12px;
}

.header h1 span {
  color: #60a5fa;
}

.header p {
  font-size: 14px;
  line-height: 1.7;
}

.header-hint {
  margin-top: 12px !important;
  color: #93c5fd !important;
  font-size: 11px !important;
}

/* ===== SUGGESTION BUTTONS ===== */

.suggestions {
  justify-content: center;
  padding: 12px 0 18px;
}

.suggestions button {
  background: #16243a;
  border: 1px solid rgba(148, 163, 184, 0.2);
  color: #cbd5e1;
  border-radius: 10px;
  padding: 11px 15px;
  font-size: 12px;
  font-weight: 600;
  transition: all 0.2s ease;
}

.suggestions button:hover {
  background: rgba(37, 99, 235, 0.15);
  border-color: #60a5fa;
  color: #bfdbfe;
  transform: translateY(-2px);
}

/* ===== CHAT MESSAGES ===== */

.msg {
  border-radius: 13px;
  padding: 13px 16px;
  line-height: 1.65;
  font-size: 14px;
}

.msg.agent {
  background: #1a2940;
  border: 1px solid rgba(148, 163, 184, 0.1);
}

.msg.user {
  background: #1d4ed8;
}

/* ===== SOURCE LINKS ===== */

.sources a {
  color: #93c5fd;
  font-weight: 600;
}

/* ===== SEND BUTTON ===== */

#sendBtn {
  background: #2563eb;
  color: white;
  border-radius: 12px;
  min-width: 48px;
}

#sendBtn:hover:not(:disabled) {
  background: #3b82f6;
}

/* ===== CLEAR HISTORY BUTTON ===== */

#clearHistoryBtn {
  border-radius: 12px;
  min-width: 48px;
}

#clearHistoryBtn:hover {
  background: rgba(148, 163, 184, 0.1);
}

/* ===== INPUT FOCUS ===== */

#userInput:focus {
  border-color: #60a5fa;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}

/* ===== PROFESSIONAL MARKDOWN RESPONSE STYLING ===== */

.msg.agent {
  max-width: 90%;
  line-height: 1.75;
  overflow-wrap: anywhere;
  white-space: normal;
}

.msg.agent p {
  margin: 0 0 12px;
}

.msg.agent h1,
.msg.agent h2,
.msg.agent h3 {
  color: #93c5fd;
  line-height: 1.4;
  margin: 18px 0 10px;
}

.msg.agent h1 {
  font-size: 21px;
}

.msg.agent h2 {
  font-size: 19px;
}

.msg.agent h3 {
  font-size: 16px;
}

.msg.agent strong {
  color: #f8fafc;
  font-weight: 700;
}

.msg.agent ul,
.msg.agent ol {
  padding-left: 24px;
  margin: 10px 0 16px;
}

.msg.agent li {
  margin-bottom: 8px;
  padding-left: 3px;
}

.msg.agent a {
  color: #93c5fd;
  text-decoration: none;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.msg.agent a:hover {
  text-decoration: underline;
}

.msg.agent hr {
  border: 0;
  border-top: 1px solid rgba(148, 163, 184, 0.2);
  margin: 16px 0;
}

.msg.agent blockquote {
  border-left: 3px solid #60a5fa;
  padding: 8px 14px;
  margin: 12px 0;
  background: rgba(37, 99, 235, 0.08);
  color: #cbd5e1;
}

.msg.agent code {
  background: rgba(148, 163, 184, 0.15);
  padding: 2px 5px;
  border-radius: 4px;
  font-size: 13px;
}

.msg.agent pre {
  background: #0b1526;
  padding: 14px;
  border-radius: 10px;
  overflow-x: auto;
}

.msg.agent pre code {
  background: none;
  padding: 0;
}

.msg.agent table {
  width: 100%;
  border-collapse: collapse;
  margin: 12px 0;
  font-size: 13px;
}

.msg.agent th,
.msg.agent td {
  padding: 9px;
  border: 1px solid rgba(148, 163, 184, 0.2);
  text-align: left;
}

.msg.agent th {
  background: rgba(37, 99, 235, 0.15);
  color: #bfdbfe;
}

.msg.agent > :last-child {
  margin-bottom: 0;
}

/* ===== RELATED LEARNING RESOURCES ===== */

.sources {
  margin-top: 18px;
  padding-top: 12px;
  border-top: 1px solid rgba(148, 163, 184, 0.2);
}

.sources::before {
  content: "RELATED LEARNING RESOURCES";
  display: block;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1px;
  color: #94a3b8;
  margin-bottom: 10px;
}

.sources a {
  display: block;
  padding: 9px 12px;
  margin-bottom: 7px;
  background: rgba(37, 99, 235, 0.08);
  border: 1px solid rgba(96, 165, 250, 0.15);
  border-radius: 8px;
}

/* ===== MOBILE RESPONSIVENESS ===== */

@media (max-width: 640px) {

  .wrap {
    padding: 12px;
  }

  .header {
    margin: 14px 0 18px;
  }

  .brand-row {
    margin-bottom: 22px;
  }

  .header h1 {
    font-size: 30px;
  }

  .wrap-inner {
    border-radius: 16px;
    border: 1px solid rgba(148, 163, 184, 0.16);
  }

  .suggestions {
    justify-content: flex-start;
  }

  .msg.agent {
    max-width: 96%;
    font-size: 13px;
  }

  .msg.agent table {
    display: block;
    overflow-x: auto;
  }

  /* ===== SKILLSCOUT SEO CONTENT ===== */

.seo-content {
  width: 100%;
  max-width: 900px;
  padding: 12px 24px 48px;
  margin: 0 auto;
  color: #cbd5e1;
  font-size: 14px;
  line-height: 1.8;
}

.seo-content section {
  margin-bottom: 20px;
  padding: 24px;
  background: rgba(17, 28, 46, 0.96);
  border: 1px solid rgba(148, 163, 184, 0.16);
  border-radius: 16px;
}

.seo-content h2 {
  color: #f8fafc;
  font-size: 21px;
  margin: 0 0 14px;
}

.seo-content h3 {
  color: #93c5fd;
  font-size: 15px;
  margin: 18px 0 6px;
}

.seo-content p {
  margin: 0 0 12px;
}

.seo-content ul {
  padding-left: 22px;
  margin: 10px 0;
}

.seo-content li {
  margin-bottom: 7px;
}

.seo-content section > :last-child {
  margin-bottom: 0;
}

@media (max-width: 640px) {
  .seo-content {
    padding: 12px 12px 32px;
  }

  .seo-content section {
    padding: 18px;
  }

  .seo-content h2 {
    font-size: 19px;
  }

}

</style>

</head>
<body>
  <div class="wrap">
    <div class="header">
      <div class="brand-row">
        <div class="brand-icon">S</div>
        <div class="brand-name">SkillScout</div>
        <div class="brand-tag">ARCADE GEAR</div>
      </div>

      <div class="hero-copy">
        <div class="eyebrow">GOOGLE CLOUD ARCADE</div>
        <h1>Discover your next <span>skill badge.</span></h1>
        <p>
          Explore the Google Cloud Arcade GEAR badge catalog,
          discover relevant learning opportunities, and plan your next milestone.
        </p>
        <p class="header-hint">
          AI &nbsp; · &nbsp; BigQuery &nbsp; · &nbsp; Kubernetes
          &nbsp; · &nbsp; Cloud Infrastructure &nbsp; · &nbsp; More
        </p>
      </div>
    </div>
    <div class="wrap-inner">
      <div id="chatbox">
        <div class="suggestions" id="suggestions">
          <button onclick="useSuggestion('Which badge should I take to learn AI agents?')">
            Learn AI agents
          </button>
          <button onclick="useSuggestion('Recommend a learning path for BigQuery.')">
            Explore BigQuery
          </button>
          <button onclick="useSuggestion('Which badges cover Generative AI?')">
            Discover Generative AI
          </button>
        </div>
      </div>
      <div class="input-row">
        <button id="clearHistoryBtn" title="Clear conversation">↺</button>
        <input type="text" id="userInput" placeholder="Ask about Google Cloud Arcade skill badges...">
        <button id="sendBtn" onclick="sendMessage()">&#10148;</button>
      </div>
    </div>
  </div>



  <script>
    const sessionIdKey = "skillscout_session_id";

    let sessionId = localStorage.getItem(sessionIdKey);

    if (!sessionId) {
      sessionId = window.crypto?.randomUUID?.() || "session-" + Date.now() + "-" + Math.random().toString(36).slice(2);
      localStorage.setItem(sessionIdKey, sessionId);
    }

    const chatbox = document.getElementById("chatbox");


    function escapeHtml(text) {
      const div = document.createElement("div");
      div.textContent = text;
      return div.innerHTML;
    }


    
     function formatMessage(text) {
      const NL = String.fromCharCode(10);
      const escaped = escapeHtml(text).replace(/\\*\\*(.+?)\\*\\*/g, "<strong>$1</strong>");
      return escaped.split(NL + NL).map(function(block) {
        const lines = block.split(NL).filter(function(l) { return l.trim(); });
        const isList = lines.length > 0 && lines.every(function(l) { return /^[-*]\\s/.test(l.trim()); });
        if (isList) {
          const items = lines.map(function(l) { return "<li>" + l.trim().slice(2) + "</li>"; }).join("");
          return "<ul>" + items + "</ul>";
        }
        return lines.join("<br>");
      }).join("<br><br>");
    }


    function addMessage(text, sender, sources, save = true) {
      const div = document.createElement("div");
      div.className = "msg " + sender;

      if (sender === "agent") {
        div.innerHTML = DOMPurify.sanitize(marked.parse(text));

        if (sources && sources.length) {
          const sourcesDiv = document.createElement("div");
          sourcesDiv.className = "sources";

          sources.forEach(function(source) {
            const link = document.createElement("a");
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

      if (save) {
        conversationHistory.push({
          text: text,
          sender: sender,
          sources: sources || []
        });

        localStorage.setItem(
          "skillscout_history",
          JSON.stringify(conversationHistory)
        );
      }

      return div;
    }

    let conversationHistory = [];

    try {
      conversationHistory = JSON.parse(
        localStorage.getItem("skillscout_history") || "[]"
      );
    } catch (error) {
      conversationHistory = [];
    }
    
    
    const welcomeMessage =
      "Hi! I'm SkillScout, your Google Cloud Arcade GEAR badge discovery assistant. 🎯\n\n" +
      "I search the available Arcade skill badge catalog to help you:\n" +
      "- Discover badges related to your interests.\n" +
      "- Find relevant learning opportunities across Google Cloud topics.\n" +
      "- Compare badges and plan a suggested learning path.\n\n" +
      "My recommendations are based on the available Arcade badge catalog.\n\n" +
      "What would you like to explore?";

    if (conversationHistory.length > 0) {

      conversationHistory.forEach(function(message) {
        addMessage(
          message.text,
          message.sender,
          message.sources,
          false
        );
      });

      if (conversationHistory.some(message => message.sender === "user")) {
        document.getElementById("suggestions").style.display = "none";
      }

    } else {

      addMessage(
        `Hi! I'm SkillScout, your Google Cloud Arcade GEAR badge discovery assistant. 🎯

        I search the available Arcade skill badge catalog to help you:

        - Discover badges related to your interests.
        - Find relevant learning opportunities across Google Cloud topics.
        - Compare badges and plan a suggested learning path.

        My recommendations are based on the available Arcade badge catalog. 
        What would you like to explore?`,

        "agent"
      );

    }



    function showTyping() {
      const div = document.createElement("div");
      div.className = "typing";
      div.id = "typingIndicator";
      div.innerHTML = "<span></span><span></span><span></span>";
      chatbox.appendChild(div);
      chatbox.scrollTop = chatbox.scrollHeight;
    }


    function hideTyping() {
      const el = document.getElementById("typingIndicator");
      if (el) el.remove();
    }

    function useSuggestion(text) {
      document.getElementById("userInput").value = text;
      document.getElementById("suggestions").style.display = "none";
      sendMessage();
    }

    async function sendMessage() {
      const input = document.getElementById("userInput");
      const text = input.value.trim();
      if (!text) return;


      const btn = document.getElementById("sendBtn");
      addMessage(text, "user");
      input.value = "";
      input.disabled = true;
      btn.disabled = true;
      showTyping();


      try {
        const response = await fetch("/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: text, session_id: sessionId })
        });


        const data = await response.json();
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
        btn.disabled = false;
        input.focus();
      }
    }

    document.getElementById("clearHistoryBtn").addEventListener("click", () => {
      if (!confirm("Clear this conversation?")) return;

      localStorage.removeItem("skillscout_history");
      localStorage.removeItem("skillscout_session_id");

      location.reload();
    });


    document.getElementById("userInput").addEventListener("input", () => {
      if (document.getElementById("userInput").value.trim()) {
        document.getElementById("suggestions").style.display = "none";
      }
    });

    document.getElementById("userInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") sendMessage();
    });
  </script>
</body>
</html>
"""


HTML_PAGE = HTML_TEMPLATE.replace("__PAGE_TITLE__", PAGE_TITLE).replace(
    "__AGENT_TAGLINE__", AGENT_TAGLINE
)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
