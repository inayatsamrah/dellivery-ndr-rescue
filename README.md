# Dellivery NDR Rescue

An AI-assisted Non-Delivery Report (NDR) rescue system built for the India AI Open Round 2 – Forward Deployment Engineer project.

## Project Overview

Dellivery NDR Rescue is designed to help reduce failed deliveries by identifying customer intent, supporting delivery resolution, and recording outcomes for operations teams.

The system focuses on:

- Understanding customer responses in English, Hindi, Hinglish, and Tamil.
- Identifying delivery-related intents.
- Handling customer opt-outs (STOP) safely.
- Preventing duplicate write operations.
- Supporting TMS integration.
- Evaluating classifier performance against labelled conversations.

## Architecture

The project follows this workflow:

1. NDR data is imported into the local database.
2. Customer conversations are processed by the conversation engine.
3. Customer intent is identified.
4. Safety and suppression rules are applied.
5. Approved actions are prepared for TMS write-back.
6. Evaluation results are exposed through an HTTP API.

## Technology Stack

- Python
- SQLite
- HTTPX
- Python-dotenv
- HTTP-based Evaluation API
- TMS sandbox integration

## Key Components

| Component | Purpose |
|---|---|
| NDR Importer | Imports and validates NDR records |
| Database | Stores NDR cases and conversation data |
| Conversation Engine | Identifies customer intent |
| Orchestrator | Coordinates conversation handling and safety rules |
| Write-back Service | Handles TMS write operations |
| Evaluation API | Exposes health and classifier evaluation endpoints |

## Safety Features

- STOP requests are recorded locally before TMS synchronization.
- Customer phone numbers are hashed for suppression records.
- Suppressed customers cannot continue receiving automated replies.
- Repeated STOP requests do not trigger duplicate TMS writes.
- Customer messages and addresses are excluded from public evaluation responses.
- API credentials are supplied through environment variables.

## Classifier Evaluation

The current local evaluation uses 300 labelled sample conversations.

| Metric | Result |
|---|---:|
| Total conversations | 300 |
| Correct predictions | 255 |
| Incorrect predictions | 45 |
| Accuracy | 85.0% |

These are local evaluation results, not independently verified production results.

## Project Setup

### 1. Clone the repository

```bash
git clone <YOUR_PUBLIC_GITHUB_REPOSITORY_URL>
cd dellivery-ndr-rescue
```

### 2. Create a virtual environment

Windows:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Copy `.env.example` to `.env` and configure the required credentials locally.

Never commit `.env` or real API keys.

### 5. Provide the evaluation dataset

The labelled evaluation dataset is intentionally not included in this public repository.

Place the authorised `sample_conversations.jsonl` file in the project root, or configure `SAMPLE_CONVERSATIONS_FILE` to point to its location.

## Running the Evaluation API

```bash
python -m app.evaluation_api
```

The API listens on port 8000 by default.

### Health endpoint

```text
GET /health
```

### Evaluation endpoint

```text
GET /evaluate
```

The evaluation endpoint returns classifier metrics and mismatch summaries without exposing customer messages or addresses.

## Project Status

This is a development and evaluation project. TMS integration and operational workflows should be validated in the authorised sandbox before any production use.

## Security and Data Handling

- Do not commit `.env` files, API keys, databases, or customer datasets.
- Do not publish client-provided source materials without permission.
- Use synthetic or authorised test data when sharing examples.
- Keep customer-identifiable information out of public logs and responses.