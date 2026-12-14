# SkillScout 🎯

### AI-Powered Google Cloud Arcade Skill Badge Discovery Assistant

SkillScout is an AI-powered learning assistant built for Google Cloud Arcade GEAR participants. It helps users discover relevant skill badges, explore learning opportunities, compare available options, and identify sensible next steps through natural-language questions.

The application combines **Google Gemini on Vertex AI**, **BigQuery ML**, and **BigQuery Vector Search** in a Retrieval-Augmented Generation (RAG) workflow. Rather than relying only on the language model's general knowledge, SkillScout retrieves relevant records from a curated badge knowledge base and supplies that information to Gemini to generate context-aware recommendations.

**Live application:** [Open SkillScout](https://arcade-agent-279090840727.us-central1.run.app/)
**Source code:** [GitHub Repository](https://github.com/sohinisarkar2002/SkillScout)

---

## Table of Contents

- [Problem and Goal](#problem-and-goal)
- [Key Features](#key-features)
- [How SkillScout Works](#how-skillscout-works)
- [Architecture](#architecture)
- [Technology Stack](#technology-stack)
- [Google Cloud Components](#google-cloud-components)
- [Knowledge Base and Retrieval](#knowledge-base-and-retrieval)
- [Application Interface](#application-interface)
- [Project Structure](#project-structure)
- [Run Locally](#run-locally)
- [Deployment on Google Cloud Run](#deployment-on-google-cloud-run)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [Security and Usage Controls](#security-and-usage-controls)
- [Current Limitations](#current-limitations)
- [Future Enhancements](#future-enhancements)
- [Contributing](#contributing)
- [License](#license)

---

## Problem and Goal

Google Cloud Arcade offers a broad collection of hands-on learning activities and skill badges. Participants may know the technical area they want to explore, such as generative AI, AI agents, data engineering, or BigQuery, but may not know which badge is the best place to start.

SkillScout addresses this discovery problem with a conversational interface. Participants can ask questions in natural language and receive recommendations grounded in the badge information indexed in the application's knowledge base.

The catalog covers multiple areas of the Google Cloud ecosystem, including:

- Generative AI and Gemini applications
- AI agents and Agent Development Kit (ADK)
- BigQuery and data analytics
- Data warehousing and data engineering
- Data lakes and data governance
- Kubernetes and Google Kubernetes Engine (GKE)
- Google Cloud networking and compute
- Cloud Storage and Cloud SQL
- Machine learning APIs
- Cloud-based application development

### Project Goals

- Simplify skill badge discovery through natural-language interaction.
- Retrieve relevant badge information using semantic similarity.
- Generate useful recommendations grounded in catalog information.
- Suggest learning sequences without inventing official prerequisites.
- Provide source links so participants can explore badge resources.
- Demonstrate a practical RAG application using managed Google Cloud services.

---

## Key Features

### 1. Natural-Language Badge Discovery

Users can ask questions such as:

- Which skill badge should I take to learn AI agents?
- Recommend a learning path for BigQuery analytics.
- Which badges cover Generative AI?
- I want to learn Kubernetes and cloud infrastructure. Where should I start?
- What can I explore next if I am interested in data engineering?

### 2. Semantic Retrieval with BigQuery Vector Search

SkillScout uses vector embeddings to identify badge records semantically related to a participant's question. This helps retrieve potentially relevant information even when the wording differs from the badge catalog.

### 3. Retrieval-Augmented Generation (RAG)

The application retrieves relevant badge records before generating an answer. The retrieved information is added to the prompt sent to Gemini, helping ground recommendations in the available knowledge base.

### 4. Context-Aware Learning Recommendations

The agent is instructed to:

- Prioritize direct matches over loosely related badges.
- Avoid forcing recommendations when the catalog does not contain a suitable match.
- Distinguish catalog facts from suggested learning sequences.
- Avoid inventing badge prerequisites, difficulty levels, or course contents.
- Explain when a requested technology is not represented in the available catalog.

### 5. Source References

When retrieved records contain resource URLs, SkillScout displays source links with the response so participants can explore the corresponding learning resources. These links are based on retrieved records and are not necessarily limited to badges explicitly recommended in the generated answer.

### 6. Conversational Interaction

The frontend sends a browser-generated session identifier with each request. The backend uses that identifier to associate requests with a Gemini chat session while the relevant application process retains that session.

### 7. Browser-Side Conversation History

The web interface stores displayed messages and the session identifier in browser `localStorage`. This allows the conversation display to be restored after a page refresh in the same browser.

### 8. Responsive Chat Interface

The SkillScout frontend provides a refreshed, professional dark-themed interface with:

- SkillScout branding and a focused landing section.
- Suggested starter prompts for AI agents, BigQuery, and Generative AI.
- User and assistant message bubbles.
- A message input and send control.
- A typing indicator.
- Source links in assistant responses.
- A clear-conversation control.
- Browser-side conversation restoration using localStorage.
- Responsive layouts for desktop and mobile screens.

### 9. Basic Usage Protection

The backend includes:

- Request rate limiting: up to 20 requests per client IP within a 60-second window.
- Maximum input length validation: 1,500 characters.
- Request validation for message and session identifier fields.
- Estimated Gemini token-usage tracking.
- A configurable estimated lifetime usage threshold of $4.50.
- Verification-token-based exemption from estimated usage tracking for authorized verification requests.

The verification-token exemption does not bypass request rate limiting.

These controls use in-memory application state and are not globally coordinated across Cloud Run instances. The estimated cost threshold is not a hard billing limit and may be exceeded before the application blocks further requests.

10. **Instance-local usage controls:** Rate-limit counters and estimated lifetime cost tracking are stored in process memory. They reset when the process restarts and are not shared across multiple Cloud Run instances.

11. **Session identifier management:** The backend associates chat sessions with browser-generated identifiers, but does not implement persistent session storage, expiration, or authenticated ownership. Session entries can remain in memory for the lifetime of the application process.

12. **Limited catalog coverage:** The knowledge base contains a curated set of indexed badge records. Recommendations are limited by this catalog's coverage and may not represent the entire Google Cloud Arcade learning ecosystem.

13. **Estimated cost tracking:** The $4.50 threshold is based on estimated Gemini token usage. It does not represent actual Google Cloud billing, does not include BigQuery costs, and is not a guaranteed spending cap.

---

## How SkillScout Works

A typical request follows this sequence:

1. **User input:** A participant submits a natural-language question through the web interface.
2. **API request:** JavaScript sends the question and session identifier to the Flask `/chat` endpoint.
3. **Query embedding:** BigQuery ML generates an embedding for the question using the configured embedding model.
4. **Vector retrieval:** BigQuery Vector Search compares the query embedding with stored badge embeddings and retrieves matching records.
5. **Context construction:** The backend formats the retrieved badge names and descriptions into contextual information.
6. **Gemini generation:** The backend sends the retrieved context and original question to Gemini through Vertex AI.
7. **Response delivery:** The API returns the generated answer and available source URLs as JSON.
8. **UI rendering:** The frontend displays the answer and source links and saves the conversation in browser storage.

---

## Architecture

```text
Participant
    |
    v
SkillScout Web UI (HTML / CSS / JavaScript)
    |  Suggested prompts, chat, browser history
    |  POST /chat
    v
Flask Backend (main.py)
    |  Validation, sessions, rate limiting, RAG orchestration
    |
    +--> BigQuery ML: generate query embedding
    |         |
    |         v
    |    BigQuery Vector Search
    |         |
    |         v
    |    Badge Knowledge Base
    |    (names, descriptions, URLs, embeddings)
    |         |
    |         v
    |    Retrieved context and source URLs
    |         |
    +<--------+
    |
    +--> Gemini on Vertex AI: context-grounded generation
    |         |
    +<--------+
    |
    v
JSON response --> SkillScout Web UI

Application hosted on Google Cloud Run
```

### Main Application Components

| Component | Responsibility |
|---|---|
| Web interface | Collects questions and renders answers and sources. |
| Flask backend | Handles requests, validation, session association, retrieval, and generation. |
| BigQuery ML | Generates embeddings for incoming questions. |
| BigQuery Vector Search | Retrieves semantically relevant badge records. |
| Vertex AI / Gemini | Generates natural-language responses using retrieved context. |
| Cloud Run | Hosts the containerized web application. |
| Browser `localStorage` | Stores displayed conversation history and the browser session identifier. |

---

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | HTML5, CSS3, JavaScript |
| Backend | Python, Flask |
| Generative AI | Google Gemini |
| AI platform | Vertex AI |
| Retrieval and data storage | Google BigQuery |
| Embedding generation | BigQuery ML `ML.GENERATE_EMBEDDING` |
| Semantic retrieval | BigQuery `VECTOR_SEARCH` |
| Containerization | Docker |
| Application hosting | Google Cloud Run |
| Source control | Git and GitHub |

---

## Google Cloud Components

SkillScout uses managed Google Cloud services for model inference, semantic retrieval, and application hosting.

### Vertex AI

Gemini is accessed through the Google Gen AI SDK in Vertex AI mode. The backend creates a chat session and sends each augmented user message to the configured Gemini model.

### BigQuery

BigQuery stores the badge knowledge base and the vector embeddings used for semantic retrieval.

The application references the `arcade_knowledge` dataset. The retrieval implementation expects:

- A `badge_embeddings` table containing badge metadata, content, URLs, and embedding vectors.
- An `embedding_model` model used by BigQuery ML to generate query embeddings.

### BigQuery Connection

The vector-search workflow relies on the BigQuery environment and permissions configured for the embedding model. The required connection, model permissions, and service account access must be configured in the Google Cloud project before the application can run successfully.

### Cloud Run

The Flask application is containerized and deployed as a Cloud Run service. Cloud Run provides a managed runtime without requiring a manually managed server.

---

## Knowledge Base and Retrieval

The retrieval workflow is implemented in the `retrieve_context()` function in `main.py`.

At a high level, it:

1. Accepts the user's question.
2. Uses `ML.GENERATE_EMBEDDING` with the configured BigQuery ML embedding model.
3. Passes the generated query vector to `VECTOR_SEARCH`.
4. Retrieves up to four records (`TOP_K_MATCHES = 4`).
5. Builds contextual text from retrieved badge names and descriptions.
6. Returns source names and URLs for display in the frontend.

The retrieval query uses the embedding column:

```text
ml_generate_embedding_result
```

It searches the configured table:

```text
arcade_knowledge.badge_embeddings
```

The retrieved context is added to the Gemini prompt in this form:

```text
Relevant badge info:
[Retrieved badge records]
User question: [Original user question]
```

### Retrieval Scope

The current implementation supplies the top four retrieved records to Gemini. Recommendation quality depends on:

- The coverage and quality of the badge descriptions.
- The relevance of the generated query embedding.
- The semantic similarity results returned by BigQuery Vector Search.
- Whether the relevant badge appears among the retrieved records.

A relevant badge outside the top four results is not available to Gemini for that particular response.

The application does not currently implement a validated relevance threshold that independently rejects every semantically unrelated result.

If no relevant records are returned, the backend supplies a fallback message. If the BigQuery search raises an exception, the application logs the retrieval error and returns fallback context.

---

## Application Interface

The interface is designed to make badge discovery straightforward.

### Included UI Elements

- SkillScout branding and introductory text.
- Suggested prompts for common learning interests.
- User and assistant message bubbles.
- A typing indicator while the backend processes a request.
- Source links attached to assistant responses.
- A clear-conversation button.
- Browser-side history restoration after refresh.

### Conversation Storage Behavior

The browser stores the visible conversation in `localStorage` under the key:

```text
skillscout_history
```

The browser session identifier is stored under:

```text
skillscout_session_id
```

This is browser-side display persistence. It does **not** provide durable server-side conversation storage or guarantee that Gemini's chat context will survive a Cloud Run restart or instance change.

---

## Project Structure

```text
SkillScout/
├── main.py
│   ├── Flask application and routes (/, /about, /privacy, /chat, /robots.txt, /sitemap.xml, /healthz)
│   ├── Gemini client initialization
│   ├── BigQuery client initialization
│   ├── Session handling
│   ├── Rate limiting and usage checks
│   └── BigQuery vector retrieval
├── templates/
│   └── Jinja2 pages: base layout, home, about, privacy, 404
├── static/
│   └── style.css, app.js, favicon.svg
├── requirements.txt
│   └── Python package dependencies
├── Dockerfile
│   └── Container build instructions
├── .gitignore
│   └── Files and credentials excluded from Git
├── LICENSE
│   └── Apache License 2.0
└── README.md
    └── Project documentation
```

---

## Run Locally

### Prerequisites

Before running SkillScout locally, ensure that you have:

- Python 3.10 or later.
- A Google Cloud project.
- The required Google Cloud APIs enabled.
- Access to Vertex AI and the configured Gemini model.
- A BigQuery dataset containing the badge knowledge base.
- The configured BigQuery embedding model and required permissions.
- Google Cloud credentials with the necessary IAM permissions.

### 1. Clone the Repository

```bash
git clone https://github.com/sohinisarkar2002/SkillScout.git
cd SkillScout
```

### 2. Create and Activate a Virtual Environment

Linux or macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Google Cloud Authentication

For local development, authenticate using the Google Cloud CLI:

```bash
gcloud auth application-default login
```

Select the Google Cloud project:

```bash
gcloud config set project YOUR_GCP_PROJECT_ID
```

Set the project environment variable expected by the application.

Linux or macOS:

```bash
export DEVSHELL_PROJECT_ID="YOUR_GCP_PROJECT_ID"
```

Windows PowerShell:

```powershell
$env:DEVSHELL_PROJECT_ID="YOUR_GCP_PROJECT_ID"
```

The local identity must have the required Vertex AI and BigQuery permissions.

### 5. Configure the Verification Token

The application reads `VERIFY_TOKEN` from the environment. Configure it only when required by your deployment or verification workflow.

Linux or macOS:

```bash
export VERIFY_TOKEN="YOUR_PRIVATE_VERIFICATION_TOKEN"
```

Windows PowerShell:

```powershell
$env:VERIFY_TOKEN="YOUR_PRIVATE_VERIFICATION_TOKEN"
```

Do not commit this token or publish it in the repository.

### 6. Start the Application

```bash
python main.py
```

Open the application at:

```text
http://localhost:8080
```

**Note:** The application expects the BigQuery dataset, `badge_embeddings` table, embedding model, and required Google Cloud permissions to exist. Cloning the repository alone does not provision these resources or populate the badge catalog.

---

## Deployment on Google Cloud Run

The application can be deployed from its source directory using the Google Cloud CLI.

### Prerequisites

- Google Cloud CLI installed and authenticated.
- A Google Cloud project with billing configured.
- Cloud Run and required Google Cloud APIs enabled.
- A service account with the required permissions for BigQuery and Vertex AI.
- BigQuery dataset, table, embedding model, and connection configured.

### Deploy

Example deployment command:

```bash
gcloud run deploy arcade-agent \
  --source . \
  --project=YOUR_GCP_PROJECT_ID \
  --region=YOUR_REGION \
  --service-account=YOUR_SERVICE_ACCOUNT \
  --no-invoker-iam-check \
  --max-instances=1 \
  --quiet
```

Replace the project, region, and service account placeholders with your own environment values.

The `--no-invoker-iam-check` option configures the service to allow unauthenticated invocation. Use it only when public access is intended and the application is appropriately protected.

### Retrieve the Service URL

```bash
gcloud run services describe arcade-agent \
  --project=YOUR_GCP_PROJECT_ID \
  --region=YOUR_REGION \
  --format="value(status.url)"
```

---

## Configuration

The application defines several configuration values in `main.py`.

| Setting | Purpose |
|---|---|
| `GOOGLE_CLOUD_PROJECT` | Preferred Google Cloud project ID for Vertex AI client initialization. |
| `GCLOUD_PROJECT` | Alternative Google Cloud project ID environment variable. |
| `DEVSHELL_PROJECT_ID` | Project ID environment variable used for Vertex AI client initialization. |
| `SITE_URL` | Public base URL used for canonical links, `robots.txt` and `sitemap.xml`. Defaults to the Cloud Run URL. |
| `VERIFY_TOKEN` | Private verification token read from the environment. |
| `DATASET_ID` | BigQuery dataset identifier; currently `arcade_knowledge`. |
| `TOP_K_MATCHES` | Number of vector-search matches; currently `4`. |
| `MAX_INPUT_CHARS` | Maximum accepted question length; currently `1500`. |
| `RATE_LIMIT_WINDOW_SECONDS` | Rate-limit time window; currently `60` seconds. |
| `RATE_LIMIT_MAX_REQUESTS` | Maximum requests per client IP in the configured window; currently `20`. |
| `MAX_LIFETIME_COST_ESTIMATE` | Estimated usage budget threshold. |
| `PAGE_TITLE` | Browser page title and main application heading. |
| `AGENT_TAGLINE` | Agent tagline configuration. |
| `ROLE_DESCRIPTION` | High-level role and response instructions for Gemini. |

The Gemini model and Vertex AI location are configured in the client and chat initialization code in `main.py`. Review those settings before adapting the project to another environment.

---

## API Reference

### `GET /`

Serves the SkillScout web application.

**Response:** HTML page.

### `POST /chat`

Accepts a user question, retrieves relevant badge context, and generates a response using Gemini.

**Request body:**

```json
{
  "message": "Which badge should I take to learn AI agents?",
  "session_id": "browser-generated-session-id"
}
```

**Successful response (illustrative):**

```json
{
  "reply": "A response grounded in retrieved badge information.",
  "sources": [
    {
      "name": "Example badge",
      "url": "https://example.com/badge"
    }
  ]
}
```

Source entries depend on the records retrieved from the configured BigQuery knowledge base.

**Possible error responses:**

| HTTP status | Meaning |
|---|---|
| `400` | Missing message/session ID or input exceeds the maximum length. |
| `429` | Rate limit reached, usage budget exceeded, or AI service temporarily overloaded. |
| `500` | Unexpected error during response generation. |

---

## Security and Usage Controls

The application includes basic safeguards:

- **Environment-based secret configuration:** The verification token is read from `VERIFY_TOKEN`, not hardcoded in the source.
- **Request rate limiting:** Limits the number of requests per client IP within a configured time window.
- **Input validation:** Rejects empty messages, missing session identifiers, and overly long questions.
- **Estimated usage tracking:** Tracks estimated model usage against a configured budget threshold.
- **Cloud IAM:** Google Cloud access should be granted to the runtime service account using least-privilege permissions.

### Before Making the Repository Public

- Confirm that `.env` and environment-specific files are excluded.
- Never commit service-account JSON keys, private tokens, API keys, or passwords.
- Review Git history if a secret was ever committed. Removing a secret from the latest file does not remove it from previous commits.
- Rotate any credential that may have been exposed.
- Do not publish private verification tokens or deployment-only configuration.

---

## Current Limitations

The current implementation is intentionally lightweight and has the following limitations:

1. **In-memory Gemini sessions:** Chat sessions are held in a Python dictionary. They are not durable across process restarts and are not shared automatically between Cloud Run instances.
2. **Browser-local history:** Conversation display history is stored in browser `localStorage`; it is not synchronized across devices or browsers.
3. **Knowledge-base dependency:** Recommendation quality depends on the coverage, accuracy, and freshness of the indexed badge records.
4. **Top-four retrieval:** Only four vector-search results are supplied to Gemini. Relevant badges outside these results cannot influence the generated recommendation.
5. **No validated relevance threshold:** The current implementation does not enforce a validated similarity threshold to reliably reject unrelated results.
6. **Source-list behavior:** Source links are based on retrieved records. They may include records that the generated response does not explicitly recommend.
7. **No user authentication layer:** The current interface does not implement individual user accounts or authenticated conversation ownership.
8. **Basic cost estimation:** The application uses configured token-price estimates and in-process tracking. It should not be treated as authoritative billing data.
9. **Single-service architecture:** The frontend and backend are served by the same Flask application.

---

## Future Enhancements

Potential next steps include:

- Persistent conversation storage using Firestore or Cloud SQL.
- Authenticated users and per-user conversation history.
- Improved observability, structured logging, and error monitoring.
- Automated knowledge-base refresh and embedding pipelines.
- Better badge metadata, including prerequisites and difficulty where officially available.
- Retrieval relevance thresholds and improved unsupported-query handling.
- More precise source attribution based on the badges actually recommended.
- Evaluation datasets for retrieval relevance and answer grounding.
- Automated tests for API routes, retrieval behavior, and error handling.
- Improved Markdown rendering in assistant responses.
- CI/CD integration for repeatable deployments.

---

## Contributing

Contributions, suggestions, and bug reports are welcome.

For a proposed change:

1. Fork the repository.
2. Create a feature branch.
3. Make and test your changes.
4. Open a pull request describing the change.

Please do not include credentials, private tokens, or personal environment configuration in commits.

---

## License

This project is licensed under the Apache License 2.0. You may use, modify, and distribute this project in accordance with the terms of the license. See the [LICENSE](LICENSE) file for the complete license text.

---

**Built with Google Cloud · Gemini · BigQuery Vector Search**
