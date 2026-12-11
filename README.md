# AlertOps

**AlertOps** is a self-hosted monitoring and alerting platform featuring AI-driven incident diagnostics. It can be deployed with a single command and integrates Prometheus, Loki, Alertmanager, and Grafana into a single, user-friendly interface.

## Overview

AlertOps bridges the gap between raw monitoring data and actionable insights. Instead of manually correlating metrics, logs, and alerts across multiple tools, you get a unified dashboard where you can:

- **Browse Grafana dashboards** and create alert rules directly from any panel
- **Generate alert rules with AI** — the system suggests 3 complete variations (name, description, query, condition, duration) based on the panel's query
- **Receive instant alerts** via Alertmanager webhooks
- **Get AI-powered diagnosis** — automatically fetches relevant logs from Loki and analyzes them with an LLM

## Screenshots

### Dashboard Browser
Browse all Grafana dashboards and panels. Click any panel to create an alert.


![Dashboard Browser](assets/screenshots/dashboards.png)

---

### Alert Creation Wizard
Generate AI-powered alert rules from panel queries. Each variant includes name, description, query, condition, and duration — all auto-filled on selection. Edit and validate before saving.


![Alert Creation Wizard](assets/screenshots/create-alert.png)

---

### Active Alerts
Real-time alert feed with AI diagnosis. New alerts appear instantly; diagnosis updates asynchronously.


![Active Alerts](assets/screenshots/active-alerts.png)

---

### Alert History
Search and filter past alerts. Click any alert to view full details and diagnosis.


![Alert History](assets/screenshots/alert-history.png)

---

### LLM Provider Settings
Manage multiple LLM providers. Supports DeepSeek, OpenAI, and any OpenAI-compatible API.


![LLM Provider Settings](assets/screenshots/providers.png)

---

### Notification Channels
Configure notification channels (Telegram, Webhook, Discord, Email) and assign them to folders. All rules within a folder share the same notification configuration.


![Notification Channels](assets/screenshots/notification-channels.png)

---

### Alert Rules
Manage all alert rules in one place. View rule status, edit queries and conditions, organize rules into folders, assign notification channels to folders, silence rules individually or by folder, and delete rules with automatic cleanup of associated active alerts.


![Alert Rules](assets/screenshots/alert-rules.png)

---

### Authentication & User Management
AlertOps supports JWT-based authentication with two roles. The default admin credentials are configured via environment variables (default: `admin` / `Admin`).

| Role | Permissions |
|------|-------------|
| **user** | Read-only access to all data + edit access to folders assigned by admin |
| **admin** | Full access: manage all rules, channels, providers, folders, silence, AI generation, cleanup, and user management |

**Folder-based access control:**
- Admins can assign specific alert rule folders to users via the Users page
- Users can only create/edit/delete rules within their assigned folders
- Users can view all data (dashboards, alerts, history) but cannot modify anything outside their assigned folders
- Clear history is admin-only

**User permissions:**
- **user role**: read-only everywhere + full edit (create/update/delete rules) only in assigned folders; can silence/unsilence their folders and view folder channels (read-only); cannot rename/delete folders or change folder channels
- **admin role**: full access to everything including user management, folder management, channel assignment, and cleanup

**User management features:**
- Create, edit, delete users (except default admin)
- Change username, role, active status, and folder assignments via a unified edit modal
- Reset passwords
- Search users by name

**Disable auth** — set `AUTH_ENABLED=false` in `.env` to restore open access for local development


![Authentication](assets/screenshots/authentication.png)

---

### Users
Admin-only page to manage users. Create, edit, delete users, change roles, assign folder access, reset passwords, and search by name. All edits are done via a unified modal.


![Users](assets/screenshots/users.png)

---

### AI Diagnosis Feedback Stats
Admin-only dashboard showing aggregated feedback on AI-generated diagnoses. Displays total feedback count, helpfulness rate, and breakdowns by severity level and folder to help identify which diagnoses need improvement.


![Feedback Stats](assets/screenshots/feedback-stats.png)

---

### Rule Health Dashboard
Admin-only page that shows a computed health score (0–100) for every alert rule, ranked worst-first. Helps identify noisy rules, dead rules, and long-running incidents at a glance.

**Features:**
- **Health score per rule**: computed from fire frequency (7d), average incident duration, silence status, and rule staleness
- **Aggregated stats**: overview of total rules, rules by severity/folder, silenced count, active alerts count
- **Sortable/filterable table**: all rules with health scores, default sorted worst-first; filter by severity or folder
- **Color-coded badges**: green (80–100 healthy), yellow (50–79 needs attention), red (0–49 critical)
- **Fires-over-time chart**: clicking a row opens a detail view with a timeline of fire events over the last 30 days

**Health score formula:**

```
score = 100

Penalties:
- fire_count_7d > 50:              score -= 30   (too noisy)
- fire_count_7d > 20:              score -= 15
- avg_duration_minutes > 240:      score -= 20   (long incidents)
- avg_duration_minutes > 60:       score -= 10
- silenced:                        score -= 5
- never fired AND created > 30d:   score -= 20   (dead rule)

Final: max(0, score)
```

All metrics are calculated in real-time from the alerts history and active alerts storage — nothing is cached.

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│  Prometheus │────▶│ Alertmanager│────▶│   Backend   │
│   (metrics) │     │  (routing)  │     │  (webhook)  │
└─────────────┘     └─────────────┘     └──────┬──────┘
                                                │
                       ┌────────────────────────┘
                       ▼
              ┌─────────────────┐
              │  Alert File     │◄── Instant save
              │  (JSON storage) │
              └─────────────────┘
                       │
                       ▼ (background task)
              ┌─────────────────┐     ┌─────────────┐
              │   Loki Query    │────▶│    LLM      │
              │  (fetch logs)   │     │ (diagnosis) │
              └─────────────────┘     └─────────────┘
                       │
                       ▼
              ┌─────────────────┐
              │  Updated Alert  │◄── UI polling/SSE
              │  (with diagnosis)│
              └─────────────────┘
```

## Key Features

- **One-command deployment** — `docker compose up -d`
- **No database required** — file-based JSON storage with atomic writes
- **Instant alerts** — webhook response is immediate; diagnosis runs asynchronously
- **AI alert generation** — create rules from Grafana panels with LLM suggestions
- **AI diagnosis** — automatic log correlation and root cause analysis
- **Feedback on AI diagnoses** — 👍/👎 buttons on every diagnosis to collect usefulness data, with aggregated stats page
- **Rule health dashboard** — computed 0–100 health score per rule to surface noisy, dead, and long-running rules
- **Active alert counter** — red badge on the sidebar shows the number of active alerts at a glance
- **Dark theme UI** — modern, minimal design inspired by Grafana/Linear

## Quick Start

### Prerequisites

- Docker Engine 24.0+
- Docker Compose 2.20+

### Installation

```bash
git clone <repository-url>
cd alertops
cp .env.example .env
docker compose up -d
```

### Access the Services

| Service | URL | Default Credentials |
|---------|-----|---------------------|
| AlertOps UI | http://localhost:8080 | admin / Admin |
| Grafana | http://localhost:3000 | admin / admin |
| Prometheus | http://localhost:9090 | none |
| Alertmanager | http://localhost:9093 | none |
| Loki | http://localhost:3100 | none |
| Backend API | http://localhost:8000 | none |

## Configuration

### Environment Variables

Create `.env` from `.env.example`:

```bash
# LLM Provider (for AI diagnosis and alert generation)
LLM_PROVIDER=deepseek
LLM_API_KEY=your-api-key-here
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat

# Grafana API Key (optional, for dashboard listing)
GRAFANA_API_KEY=

# Authentication
AUTH_ENABLED=true
AUTH_ADMIN_USERNAME=admin
AUTH_ADMIN_PASSWORD=Admin
AUTH_JWT_SECRET=change-this-to-a-random-string
AUTH_JWT_EXPIRATION_HOURS=3
```

### LLM Providers

AlertOps supports any OpenAI-compatible API out of the box. Add providers via the UI:

1. Open **Settings → LLM Providers**
2. Click **Add Provider**
3. Fill in: Name, Base URL, API Key, Model
4. Set as default

Supported providers:
- **DeepSeek** (`https://api.deepseek.com/v1`, model: `deepseek-chat`)
- **OpenAI** (`https://api.openai.com/v1`, model: `gpt-4`)
- **Local models** (Ollama, LM Studio, etc.)

### Alert History Cleanup

AlertOps automatically cleans up old resolved alerts to prevent the `data/alerts/history` directory from growing indefinitely.

**Configuration** (via `.env`):

```env
# How many days to keep resolved alerts (default: 90)
ALERT_HISTORY_RETENTION_DAYS=90

# Action: "delete" or "archive" (default: delete)
# - delete: permanently removes old alert files
# - archive: compresses them into tar.gz archives in data/alerts/archives/
ALERT_HISTORY_CLEANUP_ACTION=delete
```

**Schedule**: Cleanup runs automatically every day at **3:00 AM UTC**.

**API Endpoints**:

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/cleanup/run?dry_run=true` | Run cleanup in dry-run mode (shows what would be deleted/archived) |
| POST | `/api/cleanup/run` | Run cleanup immediately |
| GET | `/api/cleanup/config` | View current cleanup settings |
| GET | `/api/cleanup/logs` | View recent cleanup operation logs |
| GET | `/api/cleanup/archives` | List archived alert history files |

**Important**: Only resolved alerts in `history/` are affected. Active (firing/resolving) alerts are never touched by cleanup.

### Prometheus Configuration

Edit `config/prometheus/prometheus.yml` to add your scrape targets:

```yaml
scrape_configs:
  - job_name: 'my-app'
    static_configs:
      - targets: ['my-app:8080']
```

Rules are auto-generated to `config/prometheus/rules/`.

### Loki Configuration

Edit `config/loki/local-config.yaml` to adjust retention or storage.

### Alertmanager Configuration

Edit `config/alertmanager/alertmanager.yml` to customize routing:

```yaml
route:
  receiver: 'alertops-webhook'
receivers:
  - name: 'alertops-webhook'
    webhook_configs:
      - url: 'http://backend:8000/api/webhooks/alerts'
        send_resolved: true
```

### Grafana Configuration

Datasources and dashboards are provisioned automatically:

- **Datasources**: `config/grafana/provisioning/datasources/datasources.yml`
- **Dashboards**: `config/grafana/provisioning/dashboards/dashboards.yml`
- **Default dashboards**: `config/grafana/dashboards/`

To add your own dashboards, place JSON files in `config/grafana/dashboards/`.

## How It Works

### 1. Dashboard Browsing

The UI fetches dashboards from Grafana via its HTTP API. Each panel shows its query (PromQL or LogQL). Click **Create Alert** to start the wizard.

### 2. Alert Creation Wizard

- **Step 1**: View the extracted query. If multiple queries exist, manual input is required.
- **Step 2**: Click **Generate Variations** to get 3 AI-suggested alert rules. Each variant includes a generated name, description, query, condition, and duration.
- **Step 3**: Select a variation — name, description, query, condition, and duration are auto-filled. Edit any field if needed, or write your own query completely.
- **Step 4**: Save — the rule is written as a YAML file and Prometheus is reloaded.

### 3. Rule Deletion & Alert Cleanup

When an alert rule is deleted, AlertOps automatically moves any **active alerts** associated with that rule to **alert history**. This ensures:

- **No orphaned alerts** — active alerts without a corresponding rule are cleaned up
- **History is preserved** — deleted alerts remain accessible in the History page with `resolution_reason: "rule_deleted"`
- **Active alerts list stays clean** — only alerts with active rules are shown

The deletion pipeline:
1. Rule is removed from storage and its YAML file is deleted from Prometheus/Loki
2. Backend searches for active alerts matching the rule's `alertname`
3. Matching alerts are moved from `alerts/active/` to `alerts/history/` with status `resolved`
4. UI updates automatically on next poll

### 4. Alert Processing Pipeline

When an alert fires:

1. **Alertmanager** sends webhook to backend
2. **Backend immediately saves** the alert to a JSON file (status: `new`)
3. **UI instantly shows** the alert card (via polling)
4. **Background task** fetches logs from Loki and queries the LLM
5. **Diagnosis is appended** to the same file (status: `completed`)
6. **UI updates** the card with the AI diagnosis

This ensures critical alerts are never delayed by LLM latency.

#### Diagnosis Cache

To avoid unnecessary LLM API calls and costs, AlertOps caches diagnosis results:

- **Cache key**: alert fingerprint + hash of fetched logs
- **TTL**: 24 hours
- **Storage**: file-based in `data/diagnosis_cache/`
- **Behavior**: if an identical alert (same fingerprint + same logs) fires again, the cached diagnosis is returned instantly — no LLM call is made
- **UI indicator**: cached diagnoses show a **"cached"** badge next to "AI Diagnosis"

Expired cache entries are automatically cleaned up during the daily alert history cleanup.

### 5. Notification Channels

AlertOps supports sending alerts to external channels:

- **Telegram** — sends formatted messages with alert details and AI diagnosis
- **Webhook** — POSTs JSON payload to any URL
- **Discord** — sends rich embeds with severity-based color coding via webhook URL
- **Email** — sends plain-text or HTML emails via SMTP

**Channel assignment (folder-level only)**:
Notification channels are managed exclusively at the folder level. When an alert fires:

- If the alert's rule belongs to a folder that has channels assigned → those channels are used.
- If the rule has no folder, or its folder has no channels → no notifications are sent.

> **Note:** Channels cannot be assigned to individual rules. All rules within a folder share the same notification configuration.

**Configuration**:
1. Open **Settings → Notification Channels**
2. Add a channel (Telegram bot token + chat ID, or webhook URL)
3. Test the channel with a test alert
4. Assign channels to a folder via the folder's "Channels" button in **Alert Rules**

#### Deep Links to Alert Detail Page

Every notification (Telegram, Discord, Webhook, Email) includes a **"Open in AlertOps"** link that points to the alert's detail page at `/alerts/{id}`. The detail page shows the full alert context: name, severity, status, description, labels, AI Diagnosis, Runbook, and the start/resolution timeline.

- **Auth-aware**: if you're not logged in, the link redirects to the login page and returns you to the alert after signing in.
- **Configurable base URL**: set `UI_PUBLIC_URL` to the public URL of your AlertOps UI (default `http://localhost:8080`). This is the URL that appears in notifications.
- **Webhook payload**: the JSON payload includes an `alert_url` field with the same link.

```env
UI_PUBLIC_URL=https://alertops.example.com
```

> **⚠️ Telegram & `localhost`:** Telegram does **not** create clickable links for `localhost` (or `127.0.0.1` in some cases). If `UI_PUBLIC_URL` is set to `http://localhost:8080`, the "Open in AlertOps" text will appear in Telegram messages but **will not be clickable**. To get a working clickable link in Telegram, set `UI_PUBLIC_URL` to a URL that is reachable from the device you read Telegram on — a real domain (e.g. `https://alertops.example.com`) or your machine's LAN IP (e.g. `http://192.168.0.249:8080`). Discord, Webhook, and Email links are unaffected and work with `localhost` as long as you open them on the same machine.

### 6. Status Page (Public Monitoring Dashboard)

AlertOps includes a public, read-only status page that shows the current health of all services without requiring authentication.

**Features**:
- **Per-service status**: Each folder is displayed as "Operational", "Degraded Performance", or "Outage" based on active alert severity
- **Real-time timeline**: Shows incident history with resolution times on a visible timeline
- **MTTR statistics**: Mean Time To Resolution calculated from resolved incidents
- **Custom branding**: Configurable title, logo URL, and footer text
- **Auto-refresh**: Data refreshes every 5 seconds via polling
- **Offline-friendly**: Clean, minimal design with no sidebar or navigation

**Enable the status page**:
Set `STATUS_PAGE_ENABLED=true` in `.env` and restart the backend.

The status page is available at `http://localhost:8080/status` — no login required.

```env
STATUS_PAGE_ENABLED=true
STATUS_PAGE_TITLE=My Company Status
STATUS_PAGE_LOGO_URL=https://example.com/logo.png
STATUS_PAGE_FOOTER_TEXT=Powered by AlertOps
```

### 7. Alert Counter Badge

The sidebar shows a **red badge** next to "Active Alerts" with the current count of all active alerts. The counter:

- Updates automatically every 5 seconds via polling
- Shows **99+** when there are more than 99 active alerts
- Disappears when there are no active alerts

### 8. File Storage

All data is stored in `./data/`:

```
data/
├── backend/
│   ├── alerts/
│   │   ├── active/      # Currently firing alerts
│   │   └── history/     # Resolved alerts
│   ├── providers/       # LLM provider configs
│   └── rules/           # Alert rule definitions
├── prometheus/          # Prometheus TSDB
├── loki/               # Loki chunks and indexes
├── grafana/            # Grafana database
└── alertmanager/       # Alertmanager state
```

Backup is trivial: `tar -czf backup.tar.gz data/`

## API Reference

The backend exposes a REST API at `http://localhost:8000/api/`. All endpoints return JSON. CORS is enabled. Authentication is required for all endpoints except `/health`, `/api/auth/login`, `/api/auth/status`, and `/api/webhooks/alerts` (for Alertmanager).

### Authentication

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/auth/login` | Authenticate (`{"username": "admin", "password": "Admin"}`) → returns JWT token |
| `GET` | `/api/auth/me` | Get current user info (requires `Authorization: Bearer <token>`) |
| `GET` | `/api/auth/status` | Check if authentication is enabled |

### User Management (admin only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/users` | List all users |
| `POST` | `/api/users` | Create a user (`{"username": "...", "password": "...", "role": "user", "folders": ["CPU"]}`) — role can be `user` or `admin`; folders is optional for user role |
| `PUT` | `/api/users/{id}` | Update username, role, active status, password, or folder access |
| `DELETE` | `/api/users/{id}` | Delete a user |

### Health & Status

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/health` | Backend health check |
| `GET` | `/api/health/services` | Status of Prometheus, Loki, Alertmanager, Grafana |

### Dashboards

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/dashboards` | List all Grafana dashboards |
| `GET` | `/api/dashboards/{uid}/panels` | Panels in a dashboard with queries |

### Alert Rules

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/rules` | List all alert rules (optionally filter by `?folder=<name>`) |
| `POST` | `/api/rules` | Create a new rule (generates YAML + reloads service) |
| `PUT` | `/api/rules/{id}` | Update an existing rule |
| `DELETE` | `/api/rules/{id}` | Delete a rule, its YAML file, and move associated active alerts to history |
| `POST` | `/api/rules/test-query` | Test a PromQL/LogQL query (admin) — instant query against Prometheus/Loki, returns `{result_count, results (max 10 samples), query_type, execution_time_ms}` or `{error, query_type}`; results cached 10s, 30s timeout (`QUERY_TEST_TIMEOUT` env) |
| `GET` | `/api/rules/{id}/runbook` | Get a rule's runbook (Markdown text or URL) |
| `PUT` | `/api/rules/{id}/runbook` | Save/update a rule's runbook (`{"runbook": "markdown or url"}`; empty removes it) |

### Alert Rule Folders

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/rules/folders` | List all folder names (including empty ones) |
| `POST` | `/api/rules/folders` | Create a new folder (`{"name": "My Folder"}`) |
| `POST` | `/api/rules/folders/rename` | Rename a folder (`{"old_name": "X", "new_name": "Y"}`) |
| `DELETE` | `/api/rules/folders/{folder_name}` | Delete a folder (rules become uncategorized) |
| `POST` | `/api/rules/folders/{folder_name}/silence?duration_minutes=60` | Silence all rules in a folder for N minutes. Active alerts are moved to history with `silenced_by` marker |
| `POST` | `/api/rules/folders/{folder_name}/unsilence` | Remove silence from a folder. Rules resume normal operation |
| `GET` | `/api/rules/folders/{folder_name}/channels` | Get the notification channel IDs assigned to a folder |
| `POST` | `/api/rules/folders/{folder_name}/channels` | Set the notification channel IDs for a folder (`{"channels": ["id1", "id2"]}`) |

### Alert Rule Silence (Individual)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/rules/{id}/silence?duration_minutes=60` | Silence a single rule for N minutes. Use `duration_minutes=-1` for indefinite silence |
| `POST` | `/api/rules/{id}/unsilence` | Remove silence from a single rule |

### Rule Health Dashboard (admin only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/rules/stats` | Aggregated statistics across all rules: `{total_rules, rules_by_severity, rules_by_folder, silenced_rules, active_alerts_count}` |
| `GET` | `/api/rules/health/list` | All rules with their health scores, sorted worst-first. Returns `{rule_id, rule_name, folder, severity, last_fired, fire_count_7d, avg_duration_minutes, current_status, health_score}` per rule |
| `GET` | `/api/rules/{id}/health` | Health score and details for a specific rule, including `fire_history` (fire events over the last 30 days for the fires-over-time chart) |

### AI Alert Generation

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/ai/generate-alerts` | Generate 3 alert rule variations via LLM |
| `POST` | `/api/validate-query` | Dry-run a PromQL/LogQL query |

### Webhook

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/webhooks/alerts` | Receive alerts from Alertmanager |
| `GET` | `/api/webhooks/queue` | Debug: list pending resolved alerts in persistent queue |

### Active Alerts

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/alerts` | List all active alerts |
| `GET` | `/api/alerts/unread-count` | Count of active alerts (for the badge) |
| `POST` | `/api/alerts/mark-all-read` | Mark all alerts as read |
| `GET` | `/api/alerts/{id}` | Get a single alert (searches active, then history) |
| `POST` | `/api/alerts/{id}/read` | Mark one alert as read |
| `POST` | `/api/alerts/{id}/force-resolve` | Force move alert to history immediately (use when Alertmanager resolved webhook was lost) |

### Alert History

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/alerts/history?q=&start=&end=` | Resolved alerts with search and date filter |
| `DELETE` | `/api/alerts/history` | Clear all history (active alerts preserved) |

### AI Diagnosis Feedback

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/alerts/{alert_id}/feedback` | Submit feedback for an alert's AI diagnosis (`{"helpful": true/false}`) — requires JWT auth, deduplicates by alert+user+helpful combo |
| `GET` | `/api/alerts/feedback/stats` | Get aggregated feedback statistics (`{total, helpful_count, not_helpful_count, helpful_rate, by_severity, by_folder}`) — admin only |

### Notification Channels

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/notification-channels` | List all notification channels |
| `POST` | `/api/notification-channels` | Create a new channel (Telegram, Webhook, Discord, or Email) |
| `PUT` | `/api/notification-channels/{id}` | Update a channel |
| `DELETE` | `/api/notification-channels/{id}` | Delete a channel (also removes it from all folders) |
| `POST` | `/api/notification-channels/{id}/test` | Send a test notification |

### LLM Providers

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/providers` | List all providers |
| `POST` | `/api/providers` | Add a new provider |
| `PUT` | `/api/providers/{id}` | Update a provider |
| `DELETE` | `/api/providers/{id}` | Delete a provider |
| `POST` | `/api/providers/{id}/default` | Set as default provider |
| `POST` | `/api/providers/{id}/test` | Test provider connectivity |

### Cleanup

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/cleanup/run?dry_run=true` | Run cleanup in dry-run mode |
| `POST` | `/api/cleanup/run` | Run cleanup immediately |
| `GET` | `/api/cleanup/config` | View current cleanup settings |
| `GET` | `/api/cleanup/logs` | View recent cleanup logs |
| `GET` | `/api/cleanup/archives` | List archived alert history files |

### Query & Proxy

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/grafana-proxy/solo/{uid}/{slug}` | Proxy for embedded Grafana panels |
| `POST` | `/api/query-range` | Execute range query (Prometheus/Loki) for charts |
| `POST` | `/api/rules/test-query` | Test a PromQL/LogQL query (admin) — returns result count + up to 10 samples, cached 10s |

## Troubleshooting

### Services not starting

```bash
docker compose logs <service-name>
```

Check health status:
```bash
docker compose ps
```

### No logs in Loki

Ensure promtail can access Docker socket:
```bash
docker compose logs promtail
```

Verify labels:
```bash
curl http://localhost:3100/loki/api/v1/label/container/values
```

### LLM diagnosis not working

Check provider configuration in the UI. Without an API key, the system falls back to demo mode with generic advice.

### Grafana dashboards not showing

Verify Grafana API is reachable:
```bash
curl http://localhost:3000/api/health
```

## Development

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

### Running Tests

```bash
cd backend
pytest tests/
```

## License

MIT
