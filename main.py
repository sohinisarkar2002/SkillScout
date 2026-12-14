import os
import time
import hashlib
import hmac
from collections import deque
from flask import Flask, request, jsonify, Response, render_template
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
                thinking_config=types.ThinkingConfig(
                    thinking_level=types.ThinkingLevel.LOW
                ),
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


SITE_URL = os.environ.get(
    "SITE_URL", "https://arcade-agent-279090840727.us-central1.run.app"
).rstrip("/")
SITE_DESCRIPTION = (
    "SkillScout is a free AI assistant that helps Google Cloud Arcade GEAR "
    "participants discover skill badges, compare options and plan a learning path."
)
# path -> (template, title, description)
PAGES = {
    "/": ("index.html", PAGE_TITLE, SITE_DESCRIPTION),
    "/about": (
        "about.html",
        "About SkillScout | Google Cloud Arcade Badge Discovery",
        "Learn how SkillScout uses Gemini and BigQuery Vector Search to recommend "
        "Google Cloud Arcade skill badges, and what its limitations are.",
    ),
    "/privacy": (
        "privacy.html",
        "Privacy Policy | SkillScout",
        "How SkillScout handles chat messages, session identifiers and browser "
        "storage when you use the Google Cloud Arcade badge assistant.",
    ),
}


def render_page(path):
    template, title, description = PAGES[path]
    return render_template(
        template, title=title, description=description, site_url=SITE_URL, path=path
    )


@app.route("/", methods=["GET"])
def home():
    return render_page("/")


@app.route("/about", methods=["GET"])
def about():
    return render_page("/about")


@app.route("/privacy", methods=["GET"])
def privacy():
    return render_page("/privacy")


@app.route("/healthz", methods=["GET"])
def healthz():
    return jsonify({"status": "ok"})


@app.route("/favicon.ico", methods=["GET"])
def favicon():
    return app.send_static_file("favicon.svg")


@app.route("/robots.txt", methods=["GET"])
def robots_txt():
    content = f"User-agent: *\nAllow: /\nDisallow: /chat\n\nSitemap: {SITE_URL}/sitemap.xml\n"
    return Response(content, mimetype="text/plain")


@app.route("/sitemap.xml", methods=["GET"])
def sitemap_xml():
    urls = "".join(f"  <url><loc>{SITE_URL}{p}</loc></url>\n" for p in PAGES)
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}</urlset>\n"
    )
    return Response(content, mimetype="application/xml")


@app.errorhandler(404)
def not_found(_error):
    if request.path == "/chat":
        return jsonify({"error": "Not found."}), 404
    return (
        render_template(
            "error.html",
            title="Page not found | SkillScout",
            description="The page you requested could not be found.",
            site_url=SITE_URL,
            path=request.path,
        ),
        404,
    )


STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
_asset_versions = {}


def asset_version(filename):
    """Cache-busting token: a hash of the file's contents, so it changes on every edit."""
    if filename not in _asset_versions:
        try:
            with open(os.path.join(STATIC_DIR, filename), "rb") as f:
                _asset_versions[filename] = hashlib.md5(f.read()).hexdigest()[:10]
        except OSError:
            return "0"
    return _asset_versions[filename]


@app.context_processor
def inject_asset_version():
    return {"asset_version": asset_version}


@app.after_request
def add_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
    )
    if request.path.startswith("/static/"):
        # URLs are versioned with ?v=<mtime>, so long caching is safe.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-cache"
    return response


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



if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
