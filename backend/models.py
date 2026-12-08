from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class Dashboard(BaseModel):
    uid: str
    title: str
    url: str


class Panel(BaseModel):
    id: int
    title: str
    type: str
    datasource: Optional[str] = None
    targets: List[Dict[str, Any]] = Field(default_factory=list)
    query: Optional[str] = None
    query_type: Optional[str] = None
    multiple_queries: bool = False
    embed_url: Optional[str] = None
    dashboard_slug: Optional[str] = None


class AlertVariant(BaseModel):
    name: str
    description: str
    query: str
    condition: str
    duration: str = "5m"


class AlertRule(BaseModel):
    id: str
    name: str
    description: str
    query: str
    query_type: str  # promql or logql
    condition: str
    duration: str
    severity: str = "warning"
    folder: Optional[str] = None  # folder/tag for grouping; null/empty = "Uncategorized"
    labels: Dict[str, str] = Field(default_factory=dict)
    annotations: Dict[str, str] = Field(default_factory=dict)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    panel_uid: Optional[str] = None
    dashboard_uid: Optional[str] = None
    resolve_timeout: int = 5  # minutes to wait before closing after metric recovery
    silenced_until: Optional[str] = None  # ISO timestamp until which the alert is silenced; null = not silenced
    channels: List[str] = Field(default_factory=list)  # list of notification channel IDs
    runbook: Optional[str] = None  # Markdown text or URL, shown on alerts alongside AI diagnosis


class Alert(BaseModel):
    id: str
    alertname: str
    status: str  # firing, resolving, acknowledged, resolved
    severity: str
    summary: Optional[str] = None
    description: Optional[str] = None
    labels: Dict[str, str] = Field(default_factory=dict)
    annotations: Dict[str, str] = Field(default_factory=dict)
    starts_at: str
    ends_at: Optional[str] = None
    generator_url: Optional[str] = None
    fingerprint: str
    diagnosis: Optional[str] = None
    diagnosis_status: str = "pending"  # pending, analyzing, completed, failed
    diagnosis_cached: bool = False  # True if diagnosis came from cache
    read: bool = False
    created_at: str
    updated_at: str
    resolve_timeout: int = 5  # minutes (inherited from rule)
    resolve_at: Optional[str] = None  # when resolving will complete
    folder: Optional[str] = None  # inherited from rule at alert creation time
    runbook: Optional[str] = None  # inherited from rule at alert creation time
    resolution_reason: Optional[str] = None  # why alert was resolved: silenced, rule_deleted, manual_force_resolve, zombie_cleanup
    silenced_by: Optional[str] = None  # "folder:name" or "rule:name" if resolved by silence
    silenced_at: Optional[str] = None  # ISO timestamp when silence was applied


class AlertFeedback(BaseModel):
    id: str = ""
    alert_id: str
    user_id: Optional[str] = None
    helpful: bool  # True = 👍, False = 👎
    timestamp: Optional[str] = None


class NotificationChannel(BaseModel):
    id: Optional[str] = None
    name: str
    channel_type: str  # telegram or webhook
    enabled: bool = True
    config: Dict[str, Any] = Field(default_factory=dict)
    # telegram config: {"bot_token": "...", "chat_id": "..."}
    # webhook config: {"url": "...", "method": "POST", "headers": {}, "timeout_seconds": 30}
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class LLMProvider(BaseModel):
    id: str
    name: str
    provider_type: str = "openai"
    base_url: str
    api_key: str
    model: str
    is_default: bool = False
    created_at: Optional[str] = None


class HealthStatus(BaseModel):
    service: str
    status: str  # healthy, unhealthy
    url: str
    error: Optional[str] = None


class QueryRangeRequest(BaseModel):
    query: str
    query_type: str = "promql"  # promql or logql
    seconds: int = 3600  # time range in seconds
    step: Optional[str] = "30s"


class QueryRangeResponse(BaseModel):
    status: str  # success or error
    error: Optional[str] = None
    series: List[Dict[str, Any]] = Field(default_factory=list)


class TestQueryRequest(BaseModel):
    query: str
    query_type: str = "promql"  # promql or logql


class TestQueryResponse(BaseModel):
    result_count: int
    results: List[Dict[str, Any]] = Field(default_factory=list)
    query_type: str
    execution_time_ms: int


class TestQueryErrorResponse(BaseModel):
    error: str
    query_type: str


class RunbookUpdate(BaseModel):
    runbook: Optional[str] = None  # Markdown text or URL; null/empty = remove


class User(BaseModel):
    id: str
    username: str
    password_hash: str
    role: str  # "admin" or "user"
    active: bool = True
    folders: List[str] = Field(default_factory=list)  # folders the user can edit (for user role)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str


class UserCreate(BaseModel):
    username: str
    password: str
    role: str = "user"  # "admin" or "user"
    folders: List[str] = Field(default_factory=list)  # folders the user can edit


class UserUpdate(BaseModel):
    username: Optional[str] = None
    role: Optional[str] = None
    active: Optional[bool] = None
    password: Optional[str] = None  # for password reset
    folders: Optional[List[str]] = None  # for folder access assignment


class RuleStats(BaseModel):
    total_rules: int
    rules_by_severity: Dict[str, int]
    rules_by_folder: Dict[str, int]
    silenced_rules: int
    active_alerts_count: int


class RuleHealthPoint(BaseModel):
    timestamp: str  # ISO
    status: str  # firing or resolved


class RuleHealthDetail(BaseModel):
    rule_id: str
    rule_name: str
    folder: Optional[str] = None
    severity: str
    last_fired: Optional[str] = None
    fire_count_7d: int
    avg_duration_minutes: float
    current_status: Optional[str] = None  # firing, resolved, or None
    health_score: int
    fire_history: List[RuleHealthPoint] = Field(default_factory=list)


class RuleHealthItem(BaseModel):
    rule_id: str
    rule_name: str
    folder: Optional[str] = None
    severity: str
    last_fired: Optional[str] = None
    fire_count_7d: int
    avg_duration_minutes: float
    current_status: Optional[str] = None
    health_score: int