import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Union

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from config import settings
from models import (
    Alert,
    AlertRule,
    AlertVariant,
    Dashboard,
    HealthStatus,
    LLMProvider,
    LoginRequest,
    NotificationChannel,
    Panel,
    QueryRangeRequest,
    QueryRangeResponse,
    TestQueryRequest,
    TestQueryResponse,
    TestQueryErrorResponse,
    RunbookUpdate,
    RuleHealthDetail,
    RuleHealthItem,
    RuleStats,
    TokenResponse,
    User,
    UserCreate,
    UserUpdate,
)
from storage import storage
from notifiers import BaseNotifier, TelegramNotifier, WebhookNotifier, DiscordNotifier, EmailNotifier
from grafana_client import grafana
from rule_generator import rule_generator
from query_validator import query_validator
import folders as folder_manager
from alert_ai_generator import alert_ai_generator
from diagnosis import diagnosis_service
from cleanup import cleanup_service
from webhook_queue import webhook_queue
import auth as auth_module

def utc_now_iso() -> str:
    """Return current UTC time in ISO 8601 format with 'Z' suffix."""
    return datetime.utcnow().isoformat() + "Z"


DATA_DIR = os.environ.get("DATA_DIR", "./data")


async def _process_delayed_resolve(alert_id: str, resolve_at: str):
    """Background task: move alert to history after resolve_timeout expires."""
    try:
        # Parse resolve_at (offset-aware with 'Z')
        resolve_dt = datetime.fromisoformat(resolve_at.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        
        # Calculate sleep duration
        sleep_seconds = (resolve_dt - now).total_seconds()
        if sleep_seconds > 0:
            await asyncio.sleep(sleep_seconds)
        
        # Check if alert is still resolving
        alert = storage.get("alerts/active", alert_id)
        if alert and alert.get("status") == "resolving":
            now = utc_now_iso()
            alert["status"] = "resolved"
            alert["ends_at"] = now
            alert["updated_at"] = now
            storage.save("alerts/history", alert_id, alert)
            storage.delete("alerts/active", alert_id)
            # Remove from persistent queue if present
            webhook_queue.dequeue(alert_id)
            # Send resolved notification
            asyncio.create_task(_send_notifications(alert_id, alert))
            print(f"Alert {alert_id} auto-resolved after timeout")
    except Exception as e:
        print(f"Error in delayed resolve for {alert_id}: {e}")


async def _process_webhook_queue():
    """Process pending resolved alerts from persistent queue on startup."""
    pending = webhook_queue.list_pending()
    if not pending:
        return
    
    print(f"Processing {len(pending)} pending resolved alerts from queue")
    for item in pending:
        alert_id = item.get("alert_id")
        resolve_at = item.get("resolve_at")
        
        if not alert_id or not resolve_at:
            webhook_queue.dequeue(alert_id)
            continue
        
        # Check if alert still exists and is in resolving state
        alert = storage.get("alerts/active", alert_id)
        if not alert:
            # Alert already gone, remove from queue
            webhook_queue.dequeue(alert_id)
            continue
        
        if alert.get("status") == "resolving":
            # Check if timeout already expired
            try:
                resolve_dt = datetime.fromisoformat(resolve_at.replace("Z", "+00:00"))
                if datetime.now(timezone.utc) >= resolve_dt:
                    # Expired, resolve immediately
                    alert["status"] = "resolved"
                    alert["ends_at"] = utc_now_iso()
                    alert["updated_at"] = utc_now_iso()
                    storage.save("alerts/history", alert_id, alert)
                    storage.delete("alerts/active", alert_id)
                    webhook_queue.dequeue(alert_id)
                    # Send resolved notification
                    asyncio.create_task(_send_notifications(alert_id, alert))
                    print(f"Alert {alert_id} resolved from queue (expired timeout)")
                else:
                    # Re-schedule background task
                    asyncio.create_task(_process_delayed_resolve(alert_id, resolve_at))
                    print(f"Re-scheduled delayed resolve from queue for {alert_id}")
            except Exception as e:
                print(f"Error processing queued alert {alert_id}: {e}")
                webhook_queue.increment_attempts(alert_id)
        elif alert.get("status") == "firing":
            # Alert was reset to firing, need to re-resolve
            alert["status"] = "resolving"
            alert["resolve_at"] = resolve_at
            alert["updated_at"] = utc_now_iso()
            storage.save("alerts/active", alert_id, alert)
            asyncio.create_task(_process_delayed_resolve(alert_id, resolve_at))
            print(f"Re-queued resolve for {alert_id} (was firing)")
        else:
            # Already resolved or moved, clean up queue
            webhook_queue.dequeue(alert_id)


async def _cleanup_resolving_alerts():
    """On startup: check all resolving alerts and process expired ones."""
    active_alerts = storage.list("alerts/active")
    now = datetime.now(timezone.utc)
    
    for alert in active_alerts:
        if alert.get("status") == "resolving":
            resolve_at = alert.get("resolve_at")
            if resolve_at:
                try:
                    alert_id = alert["id"]
                    # Ensure resolve_dt is offset-aware
                    if resolve_at.endswith("Z"):
                        resolve_dt = datetime.fromisoformat(resolve_at.replace("Z", "+00:00"))
                    elif "+" not in resolve_at and "-" not in resolve_at[10:]:
                        # No timezone info, assume UTC
                        resolve_dt = datetime.fromisoformat(resolve_at).replace(tzinfo=timezone.utc)
                    else:
                        resolve_dt = datetime.fromisoformat(resolve_at)
                    
                    # Ensure now is offset-aware
                    if now.tzinfo is None:
                        now = now.replace(tzinfo=timezone.utc)
                    
                    if now >= resolve_dt:
                        # Already expired, resolve immediately
                        alert["status"] = "resolved"
                        alert["ends_at"] = utc_now_iso()
                        alert["updated_at"] = utc_now_iso()
                        storage.save("alerts/history", alert_id, alert)
                        storage.delete("alerts/active", alert_id)
                        # Send resolved notification
                        asyncio.create_task(_send_notifications(alert_id, alert))
                        print(f"Alert {alert_id} resolved on startup (expired timeout)")
                    else:
                        # Re-schedule background task
                        asyncio.create_task(_process_delayed_resolve(alert_id, resolve_at))
                        print(f"Re-scheduled delayed resolve for {alert_id}")
                except Exception as e:
                    print(f"Error processing resolving alert {alert['id']}: {e}")


async def _send_notifications(alert_id: str, alert_data: Dict[str, Any]):
    """Background task: send notifications to channels configured for this alert's rule.
    
    If the alert's rule has specific channels configured, only those channels are used.
    If no channels are configured for the rule, ALL enabled channels are used (backward compatibility).
    Errors are logged but do not affect alert processing.
    """
    try:
        # Get ALL enabled notification channels
        all_channels = storage.list("notification_channels")
        all_enabled = [ch for ch in all_channels if ch.get("enabled", True)]
        
        if not all_enabled:
            print(f"No enabled notification channels found for alert {alert_id}")
            return
        
        # Find the rule for this alert to get configured channels and folder
        alertname = alert_data.get("alertname", "")
        rules = storage.list("rules")
        matching_rule = None
        for rule in rules:
            if rule.get("name") == alertname:
                matching_rule = rule
                break
        
        # Determine which channels to use.
        # Channels are managed exclusively at the folder level:
        #   - If the rule belongs to a folder that has channels assigned,
        #     those channels are used.
        #   - Rules without a folder (or with a folder that has no channels)
        #     do NOT send notifications.
        folder_name = matching_rule.get("folder") if matching_rule else None
        
        if folder_name:
            folder_channel_ids = folder_manager.get_folder_channels(folder_name)
            if len(folder_channel_ids) > 0:
                folder_id_set = set(folder_channel_ids)
                channels = [ch for ch in all_enabled if ch.get("id") in folder_id_set]
                if not channels:
                    print(f"Folder '{folder_name}' has channels configured but none are enabled, skipping notification")
                    return
                print(f"Using {len(channels)} channel(s) from folder '{folder_name}' for rule '{alertname}'")
            else:
                # Folder exists but has no channels assigned — no notifications
                print(f"Rule '{alertname}' is in folder '{folder_name}' which has no channels, skipping notification")
                return
        else:
            # No folder at all — no notifications
            print(f"Rule '{alertname}' has no folder, skipping notification")
            return
        
        # Build alert payload
        alert_payload = {
            "alertname": alert_data.get("alertname"),
            "status": alert_data.get("status", "firing"),
            "severity": alert_data.get("severity", "warning"),
            "description": alert_data.get("description"),
            "summary": alert_data.get("summary"),
            "labels": alert_data.get("labels", {}),
            "annotations": alert_data.get("annotations", {}),
            "starts_at": alert_data.get("starts_at"),
            "ends_at": alert_data.get("ends_at"),
            "diagnosis": alert_data.get("diagnosis"),
            "runbook": alert_data.get("runbook"),
            "generator_url": alert_data.get("generator_url"),
            "fingerprint": alert_data.get("fingerprint"),
            "alert_url": f"{settings.ui_public_url.rstrip('/')}/alerts/{alert_id}",
        }
        
        # Send to each channel
        for ch in channels:
            ch_type = ch.get("channel_type")
            config = ch.get("config", {})
            notifier: Optional[BaseNotifier] = None
            
            if ch_type == "telegram":
                notifier = TelegramNotifier(config)
            elif ch_type == "webhook":
                notifier = WebhookNotifier(config)
            elif ch_type == "discord":
                notifier = DiscordNotifier(config)
            elif ch_type == "email":
                notifier = EmailNotifier(config)
            
            if notifier:
                try:
                    success = await notifier.send(alert_payload)
                    if success:
                        print(f"Notification sent via {ch_type} channel '{ch.get('name')}' for alert {alert_id}")
                    else:
                        print(f"Notification failed via {ch_type} channel '{ch.get('name')}' for alert {alert_id}")
                except Exception as e:
                    print(f"Error sending notification via {ch_type} channel '{ch.get('name')}': {e}")
    except Exception as e:
        print(f"Error in _send_notifications for alert {alert_id}: {e}")


async def _diagnose_and_notify(alert_id: str):
    """Run AI diagnosis first, then send notification with diagnosis result.
    
    This ensures the notification contains the AI diagnosis instead of
    sending two separate messages (alert first, diagnosis later).
    """
    try:
        # Run diagnosis first
        await diagnosis_service.run_diagnosis(alert_id)
        
        # Get updated alert with diagnosis
        alert = storage.get("alerts/active", alert_id)
        if not alert:
            alert = storage.get("alerts/history", alert_id)
        
        if alert:
            # Send notification with diagnosis included
            await _send_notifications(alert_id, alert)
            print(f"Notification sent with diagnosis for alert {alert_id}")
        else:
            print(f"Alert {alert_id} not found after diagnosis, skipping notification")
    except Exception as e:
        print(f"Error in diagnose_and_notify for {alert_id}: {e}")
        # Fallback: send notification without diagnosis
        try:
            alert = storage.get("alerts/active", alert_id)
            if alert:
                await _send_notifications(alert_id, alert)
                print(f"Fallback notification sent (no diagnosis) for alert {alert_id}")
        except Exception as fallback_e:
            print(f"Fallback notification also failed for {alert_id}: {fallback_e}")


def _run_diagnose_and_notify_sync(alert_id: str):
    """Synchronous wrapper for _diagnose_and_notify to use with BackgroundTasks."""
    asyncio.create_task(_diagnose_and_notify(alert_id))


async def _check_rule_exists_in_prometheus(alertname: str) -> bool:
    """Check if a rule with given alertname exists in Prometheus."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{settings.prometheus_url}/api/v1/rules",
                timeout=5.0,
            )
            if response.status_code != 200:
                return False
            
            data = response.json()
            for group in data.get("data", {}).get("groups", []):
                for rule in group.get("rules", []):
                    if rule.get("name") == alertname:
                        return True
            return False
    except Exception as e:
        print(f"Error checking rule in Prometheus: {e}")
        return False


async def _sync_with_alertmanager():
    """Periodic sync: check Alertmanager for active alerts and clean up zombies.
    
    Logic:
    - firing + AM knows about it → keep as-is
    - firing + AM doesn't know → zombie cleanup
    """
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{settings.alertmanager_url}/api/v2/alerts?active=true"
            )
            if response.status_code != 200:
                return
            
            am_alerts = response.json()
            # Build map of (fingerprint, alertname) -> alert data from Alertmanager
            am_map = {}
            am_names = set()  # Set of alertnames that AM knows about
            for am_alert in am_alerts:
                fp = am_alert.get("fingerprint", "")
                name = am_alert.get("labels", {}).get("alertname", "")
                if name:
                    am_names.add(name)
                if fp and name:
                    status_obj = am_alert.get("status", {})
                    if isinstance(status_obj, dict):
                        state = status_obj.get("state", "active")
                    else:
                        state = "active"
                    am_map[(fp, name)] = {
                        "state": state,
                        "ends_at": am_alert.get("endsAt"),
                    }
            
            # Check our active alerts
            active_alerts = storage.list("alerts/active")
            cleaned = 0
            reset_to_firing = 0
            
            for alert in active_alerts:
                fp = alert.get("fingerprint", "")
                name = alert.get("alertname", "")
                alert_id = alert["id"]
                status = alert.get("status")
                am_data = am_map.get((fp, name))
                
                if status == "firing":
                    if not am_data:
                        # AM doesn't know this exact fingerprint
                        # Check if AM knows the alertname at all
                        if name in am_names:
                            # AM knows the alertname but with different fingerprint
                            # → rule was recreated, update fingerprint
                            new_fp = None
                            for (am_fp, am_name), am_info in am_map.items():
                                if am_name == name and am_info["state"] == "active":
                                    new_fp = am_fp
                                    break
                            
                            if new_fp:
                                alert["fingerprint"] = new_fp
                                alert["updated_at"] = utc_now_iso()
                                storage.save("alerts/active", alert_id, alert)
                                print(f"Updated fingerprint for firing alert {alert_id} ({name})")
                            # If no active alert found with this name, keep as-is
                            # (might be resolved but not yet processed)
                        else:
                            # AM doesn't know this alertname at all
                            # Check if rule still exists in Prometheus
                            rule_exists = await _check_rule_exists_in_prometheus(name)
                            if rule_exists:
                                # Rule exists but AM doesn't know about it → alert is resolved
                                # Start delayed resolve (same as resolved webhook)
                                resolve_timeout = alert.get("resolve_timeout", 5)
                                resolve_at = (datetime.now(timezone.utc) + __import__('datetime').timedelta(minutes=resolve_timeout)).isoformat().replace("+00:00", "Z")
                                alert["status"] = "resolving"
                                alert["resolve_at"] = resolve_at
                                alert["updated_at"] = utc_now_iso()
                                storage.save("alerts/active", alert_id, alert)
                                webhook_queue.enqueue(alert_id, resolve_at)
                                asyncio.create_task(_process_delayed_resolve(alert_id, resolve_at))
                                print(f"Alert {alert_id} ({name}) started resolving (not in Alertmanager, rule exists)")
                            else:
                                # Rule deleted → zombie cleanup
                                alert["status"] = "resolved"
                                alert["ends_at"] = utc_now_iso()
                                alert["updated_at"] = utc_now_iso()
                                alert["resolution_reason"] = "zombie_cleanup"
                                storage.save("alerts/history", alert_id, alert)
                                storage.delete("alerts/active", alert_id)
                                webhook_queue.dequeue(alert_id)
                                cleaned += 1
                                print(f"Cleaned up zombie alert {alert_id} ({name}) (rule deleted)")
                    # If AM knows about it, do nothing (keep firing)
                
            if cleaned > 0 or reset_to_firing > 0:
                print(f"Alertmanager sync: cleaned up {cleaned} zombies, reset {reset_to_firing} to firing")
    except Exception as e:
        print(f"Alertmanager sync error: {e}")


async def _alertmanager_sync_loop():
    """Background loop: sync with Alertmanager every 60 seconds."""
    while True:
        await asyncio.sleep(60)
        await _sync_with_alertmanager()


async def _auto_unsilence_loop():
    """Background loop: periodically check and auto-clear expired silences."""
    while True:
        await asyncio.sleep(300)  # Check every 5 minutes
        try:
            now = datetime.now(timezone.utc)
            cleared_rules = 0
            cleared_folders = 0
            unsilenced_names = []
            
            # Check rules
            rules = storage.list("rules")
            for rule in rules:
                silenced_until = rule.get("silenced_until")
                if silenced_until:
                    try:
                        dt = datetime.fromisoformat(silenced_until.replace("Z", "+00:00"))
                        if now >= dt:
                            rule["silenced_until"] = None
                            rule["updated_at"] = utc_now_iso()
                            storage.save("rules", rule["id"], rule)
                            cleared_rules += 1
                            unsilenced_names.append(rule.get("name"))
                    except (ValueError, TypeError):
                        pass
            
            # Check folders
            folders = folder_manager.list_folders()
            for folder in folders:
                silenced_until = folder.get("silenced_until")
                if silenced_until:
                    try:
                        dt = datetime.fromisoformat(silenced_until.replace("Z", "+00:00"))
                        if now >= dt:
                            folder_manager.set_folder_silenced(folder["name"], None)
                            cleared_folders += 1
                            # Also collect alertnames from rules in this folder
                            for rule in rules:
                                if rule.get("folder") == folder["name"]:
                                    unsilenced_names.append(rule.get("name"))
                    except (ValueError, TypeError):
                        pass
            
            # Sync active alerts for auto-unsilenced rules
            for alertname in unsilenced_names:
                await _sync_active_alerts_from_alertmanager(alertname_filter=alertname)
            
            if cleared_rules > 0 or cleared_folders > 0:
                print(f"Auto-unsilence: cleared {cleared_rules} rules, {cleared_folders} folders, synced {len(unsilenced_names)} alertnames")
        except Exception as e:
            print(f"Auto-unsilence loop error: {e}")


async def _is_rule_silenced(rule_name: str) -> bool:
    """Check if a rule or its folder is currently silenced.
    
    Priority: rule-level silence overrides folder-level.
    - If rule has silenced_until set (not None, not missing) → check if expired
    - If rule has silenced_until = null (explicitly unsilenced) → NOT silenced, ignore folder
    - If rule has no silenced_until key → inherit from folder
    """
    rules = storage.list("rules")
    for rule in rules:
        if rule.get("name") == rule_name:
            # Check if rule has explicit silence setting
            if "silenced_until" in rule:
                silenced_until = rule["silenced_until"]
                if silenced_until is None:
                    # null could mean "never set" or "explicitly unsilenced"
                    # Only ignore folder if user explicitly unsilenced
                    if rule.get("user_unsilenced") is True:
                        return False
                    # Otherwise (never silenced), fall through to folder check
                else:
                    # Has explicit silence timestamp — check if expired
                    try:
                        dt = datetime.fromisoformat(silenced_until.replace("Z", "+00:00"))
                        if datetime.now(timezone.utc) < dt:
                            return True
                        # Expired — fall through to folder check
                    except (ValueError, TypeError):
                        pass
            
            # No explicit rule-level silence (or expired) — check folder
            folder_name = rule.get("folder")
            if folder_name:
                return folder_manager.is_folder_silenced(folder_name)
            
            return False
    
    return False


async def _sync_active_alerts_from_alertmanager(alertname_filter: Optional[str] = None):
    """On startup or after unsilence: fetch active alerts from Alertmanager and create missing ones.
    
    Args:
        alertname_filter: If provided, only sync alerts with this alertname (for unsilence of specific rule)
    """
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{settings.alertmanager_url}/api/v2/alerts?active=true"
            )
            if response.status_code != 200:
                print(f"Failed to fetch alerts from Alertmanager: {response.status_code}")
                return
            
            am_alerts = response.json()
            created = 0
            
            for am_alert in am_alerts:
                # Alertmanager v2 API: status is an object with "state" field
                status_obj = am_alert.get("status", {})
                if isinstance(status_obj, dict):
                    if status_obj.get("state") != "active":
                        continue
                elif status_obj != "firing":
                    continue
                
                fingerprint = am_alert.get("fingerprint", "")
                alertname = am_alert.get("labels", {}).get("alertname", "Unknown")
                
                if not fingerprint:
                    continue
                
                # Filter by alertname if specified
                if alertname_filter and alertname != alertname_filter:
                    continue
                
                # Skip silenced rules
                if await _is_rule_silenced(alertname):
                    continue
                
                # Check if we already have this alert
                active_alerts = storage.list("alerts/active")
                existing = None
                for a in active_alerts:
                    if a.get("fingerprint") == fingerprint and a.get("alertname") == alertname:
                        existing = a
                        break
                
                if existing:
                    continue  # Already have this alert
                
                # Create new alert from Alertmanager data
                now = utc_now_iso()
                alert_id = str(uuid.uuid4())
                
                # Try to find matching rule for resolve_timeout and folder
                resolve_timeout = 5
                folder = None
                rules = storage.list("rules")
                for rule in rules:
                    if rule.get("name") == alertname:
                        resolve_timeout = rule.get("resolve_timeout", 5)
                        folder = rule.get("folder")
                        break
                
                alert = {
                    "id": alert_id,
                    "alertname": alertname,
                    "status": "firing",
                    "severity": am_alert.get("labels", {}).get("severity", "warning"),
                    "summary": am_alert.get("annotations", {}).get("summary", ""),
                    "description": am_alert.get("annotations", {}).get("description", ""),
                    "labels": am_alert.get("labels", {}),
                    "annotations": am_alert.get("annotations", {}),
                    "starts_at": am_alert.get("startsAt", now),
                    "ends_at": None,
                    "generator_url": am_alert.get("generatorURL", ""),
                    "fingerprint": fingerprint,
                    "diagnosis": None,
                    "diagnosis_status": "pending",
                    "read": False,
                    "created_at": now,
                    "updated_at": now,
                    "resolve_timeout": resolve_timeout,
                    "resolve_at": None,
                    "folder": folder,
                }
                storage.save("alerts/active", alert_id, alert)
                # Run diagnosis first, then send notification with diagnosis
                asyncio.create_task(_diagnose_and_notify(alert_id))
                created += 1
                print(f"Created alert from Alertmanager sync: {alertname} ({fingerprint})")
            
            if created > 0:
                print(f"Alertmanager sync: created {created} missing active alerts")
            elif alertname_filter:
                print(f"Alertmanager sync: no active alerts found for {alertname_filter}")
    except Exception as e:
        print(f"Error syncing active alerts from Alertmanager: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    os.makedirs(os.path.join(DATA_DIR, "alerts/active"), exist_ok=True)
    os.makedirs(os.path.join(DATA_DIR, "alerts/history"), exist_ok=True)
    
    # Create default Demo provider if no providers exist
    providers = storage.list("providers")
    if not providers:
        demo_provider = {
            "id": "demo-default",
            "name": "Demo (Built-in)",
            "provider_type": "demo",
            "base_url": "",
            "api_key": "",
            "model": "demo",
            "is_default": True,
            "created_at": datetime.now().isoformat(),
        }
        storage.save("providers", "demo-default", demo_provider)
        print("Created default Demo provider")
    
    # Cleanup resolving alerts from previous run
    await _cleanup_resolving_alerts()
    
    # Process pending resolved alerts from persistent queue
    await _process_webhook_queue()
    
    # Start scheduled cleanup job for alert history
    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        cleanup_service.run_cleanup,
        CronTrigger(hour=3, minute=0),  # Daily at 3:00 AM
        id="alert_history_cleanup",
        name="Alert History Cleanup",
        replace_existing=True,
    )
    scheduler.start()
    print(f"Started alert history cleanup scheduler (retention: {settings.alert_history_retention_days} days, action: {settings.alert_history_cleanup_action})")
    
    # Sync active alerts from Alertmanager on startup
    await _sync_active_alerts_from_alertmanager()
    
    # Start background sync loop with Alertmanager
    asyncio.create_task(_alertmanager_sync_loop())
    print("Started Alertmanager sync loop (every 60s)")
    
    # Start auto-unsilence background loop
    asyncio.create_task(_auto_unsilence_loop())
    print("Started auto-unsilence loop (every 5min)")
    
    yield
    
    # Shutdown
    scheduler.shutdown()


app = FastAPI(title="AlertOps API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_router = APIRouter(prefix="/api")


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


# Authentication endpoints
@api_router.post("/auth/login")
async def login(data: LoginRequest):
    """Authenticate a user and return a JWT token."""
    if not settings.auth_enabled:
        return TokenResponse(
            access_token="disabled",
            token_type="bearer",
            role="admin",
        )
    
    if data.username == settings.auth_admin_username:
        if data.password == settings.auth_admin_password:
            token = auth_module.create_access_token(data.username, "admin")
            return TokenResponse(access_token=token, role="admin")
        else:
            raise HTTPException(status_code=401, detail="Invalid username or password")
    
    user = auth_module.find_user_by_username(data.username)
    if user and user.get("active", True):
        if auth_module.verify_password(data.password, user["password_hash"]):
            token = auth_module.create_access_token(user["username"], user["role"])
            return TokenResponse(access_token=token, role=user["role"])
        else:
            raise HTTPException(status_code=401, detail="Invalid username or password")
    
    raise HTTPException(status_code=401, detail="Invalid username or password")


@api_router.get("/auth/me")
async def get_current_user_info(request: Request):
    """Get the current authenticated user's info including folders."""
    user = auth_module.get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    # Get folders from storage for non-admin users
    folders = []
    if user["role"] == "user":
        stored_user = auth_module.find_user_by_username(user["username"])
        if stored_user:
            folders = stored_user.get("folders", [])
    
    return {
        "username": user["username"],
        "role": user["role"],
        "folders": folders,
    }


@api_router.get("/auth/status")
async def get_auth_status():
    """Check if authentication is enabled."""
    return {"enabled": settings.auth_enabled}


# User management endpoints (admin only)
@api_router.get("/users")
async def list_users(request: Request):
    """List all users (admin only)."""
    auth_module.require_admin(request)
    users = auth_module.list_users()
    result = []
    for u in users:
        result.append({
            "id": u["id"],
            "username": u["username"],
            "role": u["role"],
            "active": u.get("active", True),
            "folders": u.get("folders", []),
            "created_at": u.get("created_at"),
            "updated_at": u.get("updated_at"),
        })
    has_default_admin = any(u["username"] == settings.auth_admin_username for u in result)
    if not has_default_admin:
        result.append({
            "id": "default-admin",
            "username": settings.auth_admin_username,
            "role": "admin",
            "active": True,
            "folders": [],
            "created_at": None,
            "updated_at": None,
            "is_default": True,
        })
    return result


@api_router.post("/users")
async def create_user_endpoint(data: UserCreate, request: Request):
    """Create a new user (admin only). Creates folders if they don't exist."""
    auth_module.require_admin(request)
    if data.role not in ("admin", "user"):
        raise HTTPException(status_code=400, detail="Invalid role. Must be 'admin' or 'user'")
    existing = auth_module.find_user_by_username(data.username)
    if existing:
        raise HTTPException(status_code=400, detail="Username already exists")
    if data.username == settings.auth_admin_username:
        raise HTTPException(status_code=400, detail="Cannot create user with reserved username")
    
    # Create any folders that don't exist yet
    for folder_name in data.folders:
        folder_name = folder_name.strip()
        if folder_name:
            try:
                folder_manager.create_folder(folder_name)
            except ValueError:
                pass  # Folder already exists
    
    user = auth_module.create_user(data.username, data.password, data.role, data.folders)
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "active": user["active"],
        "folders": user.get("folders", []),
    }


@api_router.put("/users/{user_id}")
async def update_user_endpoint(user_id: str, data: UserUpdate, request: Request):
    """Update a user's username, role, active status, password, or folder access (admin only). Creates folders if they don't exist."""
    admin = auth_module.require_admin(request)
    if user_id == "default-admin":
        raise HTTPException(status_code=400, detail="Cannot modify the default admin user")
    updates = {}
    if data.username is not None and data.username.strip():
        # Check if username already exists for another user
        existing = auth_module.find_user_by_username(data.username.strip())
        if existing and existing["id"] != user_id:
            raise HTTPException(status_code=400, detail="Username already exists")
        updates["username"] = data.username.strip()
    if data.role is not None:
        if data.role not in ("admin", "user"):
            raise HTTPException(status_code=400, detail="Invalid role. Must be 'admin' or 'user'")
        updates["role"] = data.role
    if data.active is not None:
        updates["active"] = data.active
    if data.password:
        updates["password"] = data.password
    if data.folders is not None:
        # Create any folders that don't exist yet
        for folder_name in data.folders:
            folder_name = folder_name.strip()
            if folder_name:
                try:
                    folder_manager.create_folder(folder_name)
                except ValueError:
                    pass  # Folder already exists
        updates["folders"] = data.folders
    user = auth_module.update_user(user_id, updates)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "active": user["active"],
        "folders": user.get("folders", []),
    }


@api_router.delete("/users/{user_id}")
async def delete_user_endpoint(user_id: str, request: Request):
    """Delete a user (admin only)."""
    admin = auth_module.require_admin(request)
    if user_id == "default-admin":
        raise HTTPException(status_code=400, detail="Cannot delete the default admin user")
    deleted = auth_module.delete_user(user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="User not found")
    return {"status": "deleted"}


@api_router.get("/health/services", response_model=List[HealthStatus])
async def services_health():
    services = []
    
    # Check Prometheus
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{settings.prometheus_url}/-/healthy",
                timeout=5.0,
            )
            services.append(
                HealthStatus(
                    service="prometheus",
                    status="healthy" if response.status_code == 200 else "unhealthy",
                    url=settings.prometheus_url,
                )
            )
    except Exception as e:
        services.append(
            HealthStatus(
                service="prometheus",
                status="unhealthy",
                url=settings.prometheus_url,
                error=str(e),
            )
        )
    
    # Check Loki
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{settings.loki_url}/ready",
                timeout=5.0,
            )
            services.append(
                HealthStatus(
                    service="loki",
                    status="healthy" if response.status_code == 200 else "unhealthy",
                    url=settings.loki_url,
                )
            )
    except Exception as e:
        services.append(
            HealthStatus(
                service="loki",
                status="unhealthy",
                url=settings.loki_url,
                error=str(e),
            )
        )
    
    # Check Alertmanager
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{settings.alertmanager_url}/-/healthy",
                timeout=5.0,
            )
            services.append(
                HealthStatus(
                    service="alertmanager",
                    status="healthy" if response.status_code == 200 else "unhealthy",
                    url=settings.alertmanager_url,
                )
            )
    except Exception as e:
        services.append(
            HealthStatus(
                service="alertmanager",
                status="unhealthy",
                url=settings.alertmanager_url,
                error=str(e),
            )
        )
    
    # Check Grafana
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{settings.grafana_url}/api/health",
                timeout=5.0,
            )
            services.append(
                HealthStatus(
                    service="grafana",
                    status="healthy" if response.status_code == 200 else "unhealthy",
                    url=settings.grafana_url,
                )
            )
    except Exception as e:
        services.append(
            HealthStatus(
                service="grafana",
                status="unhealthy",
                url=settings.grafana_url,
                error=str(e),
            )
        )
    
    return services


# Dashboards
@api_router.get("/dashboards", response_model=List[Dashboard])
async def list_dashboards(request: Request = None):
    auth_module.require_auth(request)
    return await grafana.get_dashboards()


@api_router.get("/dashboards/{uid}/panels", response_model=List[Panel])
async def get_panels(uid: str, request: Request = None):
    auth_module.require_auth(request)
    return await grafana.get_panels(uid)


# Alert Rules
@api_router.get("/rules", response_model=List[AlertRule])
async def list_rules(folder: Optional[str] = None, request: Request = None):
    auth_module.require_auth(request)
    rules = storage.list("rules")
    if folder is not None:
        if folder == "":
            rules = [r for r in rules if not r.get("folder")]
        else:
            rules = [r for r in rules if r.get("folder") == folder]
    return rules


@api_router.get("/rules/folders")
async def list_folders(request: Request = None):
    """Return all folder names, including empty ones."""
    auth_module.require_auth(request)
    return folder_manager.list_folders()


@api_router.post("/rules/folders")
async def create_folder(data: Dict[str, str], request: Request = None):
    """Create a new folder."""
    name = data.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    try:
        folder_manager.create_folder(name)
        return {"status": "created", "name": name}
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@api_router.post("/rules/folders/rename")
async def rename_folder(data: Dict[str, str], request: Request = None):
    """Rename a folder across all alert rules and the folder list."""
    old_name = data.get("old_name", "").strip()
    new_name = data.get("new_name", "").strip()
    if not old_name:
        raise HTTPException(status_code=400, detail="old_name is required")
    if old_name == new_name:
        return {"status": "no_change", "updated": 0}
    
    try:
        folder_manager.rename_folder(old_name, new_name)
        return {"status": "renamed", "from": old_name, "to": new_name}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@api_router.delete("/rules/folders/{folder_name}")
async def delete_folder(folder_name: str, request: Request = None):
    """Delete a folder. Rules in this folder become uncategorized."""
    try:
        folder_manager.delete_folder(folder_name)
        return {"status": "deleted", "name": folder_name}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@api_router.post("/rules/folders/{folder_name}/silence")
async def silence_folder(folder_name: str, duration_minutes: int = 60, request: Request = None):
    auth_module.require_admin(request)
    """Silence all alerts in a folder. Duration in minutes, or -1 for indefinite."""
    
    if duration_minutes == -1:
        # Indefinite silence
        silenced_until = None
    else:
        silenced_until = (datetime.now(timezone.utc) + __import__('datetime').timedelta(minutes=duration_minutes)).isoformat().replace("+00:00", "Z")
    
    folder = folder_manager.set_folder_silenced(folder_name, silenced_until)
    
    # Silence ALL rules in this folder (folder silence overrides individual unsilence)
    rules = storage.list("rules")
    silenced_rules = 0
    silenced_alertnames = []
    for rule in rules:
        if rule.get("folder") == folder_name:
            rule["silenced_until"] = silenced_until
            rule["updated_at"] = utc_now_iso()
            # Remove user_unsilenced flag since folder is now silencing it
            if "user_unsilenced" in rule:
                del rule["user_unsilenced"]
            storage.save("rules", rule["id"], rule)
            silenced_rules += 1
            silenced_alertnames.append(rule.get("name"))
    
    # Move active alerts for silenced rules to history
    moved_count = 0
    active_alerts = storage.list("alerts/active")
    for alert in active_alerts:
        if alert.get("alertname") in silenced_alertnames:
            now = utc_now_iso()
            alert["status"] = "resolved"
            alert["ends_at"] = now
            alert["updated_at"] = now
            alert["resolution_reason"] = "silenced"
            alert["silenced_by"] = f"folder:{folder_name}"
            alert["silenced_at"] = now
            storage.save("alerts/history", alert["id"], alert)
            storage.delete("alerts/active", alert["id"])
            webhook_queue.dequeue(alert["id"])
            moved_count += 1
    
    return {
        "status": "silenced",
        "folder": folder_name,
        "silenced_until": silenced_until,
        "rules_affected": silenced_rules,
        "alerts_moved_to_history": moved_count,
    }


@api_router.post("/rules/folders/{folder_name}/unsilence")
async def unsilence_folder(folder_name: str, request: Request = None):
    auth_module.require_admin(request)
    """Unsilence a folder and all alerts within it."""
    folder = folder_manager.set_folder_silenced(folder_name, None)
    
    # Also unsilence all rules in this folder
    rules = storage.list("rules")
    unsilenced_rules = 0
    unsilenced_names = []
    for rule in rules:
        if rule.get("folder") == folder_name:
            rule["silenced_until"] = None
            rule["updated_at"] = utc_now_iso()
            storage.save("rules", rule["id"], rule)
            unsilenced_rules += 1
            unsilenced_names.append(rule.get("name"))
    
    # Sync active alerts from Alertmanager for unsilenced rules
    for alertname in unsilenced_names:
        await _sync_active_alerts_from_alertmanager(alertname_filter=alertname)
    
    return {
        "status": "unsilenced",
        "folder": folder_name,
        "rules_affected": unsilenced_rules,
    }


@api_router.get("/rules/folders/{folder_name}/channels")
async def get_folder_channels(folder_name: str, request: Request = None):
    """Return the notification channel IDs assigned to a folder."""
    auth_module.require_auth(request)
    channels = folder_manager.get_folder_channels(folder_name)
    return {"folder": folder_name, "channels": channels}


@api_router.post("/rules/folders/{folder_name}/channels")
async def set_folder_channels(folder_name: str, data: Dict[str, Any], request: Request = None):
    auth_module.require_admin(request)
    """Set the notification channel IDs for a folder.

    Body: {"channels": ["channel-id-1", "channel-id-2"]}
    An empty list clears the folder's channel assignment.
    """
    if not isinstance(data, dict) or "channels" not in data:
        raise HTTPException(status_code=400, detail="'channels' list is required")
    
    channel_ids = data["channels"]
    if not isinstance(channel_ids, list):
        raise HTTPException(status_code=400, detail="'channels' must be a list of channel IDs")
    
    try:
        folder = folder_manager.set_folder_channels(folder_name, channel_ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    return {
        "status": "updated",
        "folder": folder_name,
        "channels": folder.get("channels", []),
    }


@api_router.post("/rules/{rule_id}/silence")
async def silence_rule(rule_id: str, duration_minutes: int = 60, request: Request = None):
    auth_module.require_admin(request)
    """Silence a single alert rule. Duration in minutes, or -1 for indefinite."""
    rule = storage.get("rules", rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    if duration_minutes == -1:
        silenced_until = None
    else:
        silenced_until = (datetime.now(timezone.utc) + __import__('datetime').timedelta(minutes=duration_minutes)).isoformat().replace("+00:00", "Z")
    
    rule_name = rule.get("name")
    rule["silenced_until"] = silenced_until
    rule["updated_at"] = utc_now_iso()
    storage.save("rules", rule_id, rule)
    
    # Move active alerts for this rule to history
    moved_count = 0
    active_alerts = storage.list("alerts/active")
    for alert in active_alerts:
        if alert.get("alertname") == rule_name:
            now = utc_now_iso()
            alert["status"] = "resolved"
            alert["ends_at"] = now
            alert["updated_at"] = now
            alert["resolution_reason"] = "silenced"
            alert["silenced_by"] = f"rule:{rule_name}"
            alert["silenced_at"] = now
            storage.save("alerts/history", alert["id"], alert)
            storage.delete("alerts/active", alert["id"])
            webhook_queue.dequeue(alert["id"])
            moved_count += 1
    
    return {
        "status": "silenced",
        "rule_id": rule_id,
        "rule_name": rule_name,
        "silenced_until": silenced_until,
        "alerts_moved_to_history": moved_count,
    }


@api_router.post("/rules/{rule_id}/unsilence")
async def unsilence_rule(rule_id: str, request: Request = None):
    auth_module.require_admin(request)
    """Unsilence a single alert rule."""
    rule = storage.get("rules", rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    rule_name = rule.get("name")
    rule["silenced_until"] = None
    rule["user_unsilenced"] = True  # Mark as explicitly unsilenced by user
    rule["updated_at"] = utc_now_iso()
    storage.save("rules", rule_id, rule)
    
    # Sync active alerts from Alertmanager for this rule
    await _sync_active_alerts_from_alertmanager(alertname_filter=rule_name)
    
    return {
        "status": "unsilenced",
        "rule_id": rule_id,
        "rule_name": rule_name,
    }


@api_router.post("/rules", response_model=AlertRule)
async def create_rule(rule: AlertRule, request: Request = None):
    auth_module.require_folder_access(request, rule.folder)
    now = utc_now_iso()
    rule.created_at = now
    rule.updated_at = now
    storage.save("rules", rule.id, rule.dict())
    
    # Ensure folder is tracked in folders list
    if rule.folder:
        try:
            folder_manager.create_folder(rule.folder)
        except ValueError:
            # Folder already exists, ignore
            pass
    
    # Generate and write rule file
    if rule.query_type == "logql":
        rule_data = rule_generator.generate_loki_rule(
            name=rule.name,
            query=rule.query,
            condition=rule.condition,
            duration=rule.duration,
            severity=rule.severity,
            labels=rule.labels,
            annotations=rule.annotations,
        )
        rule_generator.write_rule_file(rule.id, rule_data, "logql")
        await rule_generator.reload_loki()
    else:
        rule_data = rule_generator.generate_prometheus_rule(
            name=rule.name,
            query=rule.query,
            condition=rule.condition,
            duration=rule.duration,
            severity=rule.severity,
            labels=rule.labels,
            annotations=rule.annotations,
        )
        rule_generator.write_rule_file(rule.id, rule_data, "promql")
        await rule_generator.reload_prometheus()
    
    return rule


@api_router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, request: Request = None):
    # Check folder access based on the rule's folder
    rule_data = storage.get("rules", rule_id)
    if rule_data:
        auth_module.require_folder_access(request, rule_data.get("folder"))
    else:
        auth_module.require_folder_access(request)
    # Get rule to know which type it is for proper file deletion and reload
    rule = storage.get("rules", rule_id)
    
    # Delete from storage first
    storage.delete("rules", rule_id)
    
    # Delete rule file and reload service
    if rule:
        query_type = rule.get("query_type", "promql")
        rule_generator.delete_rule_file(rule_id, query_type)
        
        if query_type == "logql":
            await rule_generator.reload_loki()
        else:
            await rule_generator.reload_prometheus()
        
        # Move active alerts with the same name to history
        rule_name = rule.get("name")
        if rule_name:
            active_alerts = storage.list("alerts/active")
            moved_count = 0
            for alert in active_alerts:
                if alert.get("alertname") == rule_name:
                    now = utc_now_iso()
                    alert["status"] = "resolved"
                    alert["ends_at"] = now
                    alert["updated_at"] = now
                    alert["resolution_reason"] = "rule_deleted"
                    storage.save("alerts/history", alert["id"], alert)
                    storage.delete("alerts/active", alert["id"])
                    moved_count += 1
    
    return {"status": "deleted"}


@api_router.put("/rules/{rule_id}", response_model=AlertRule)
async def update_rule(rule_id: str, rule: AlertRule, request: Request = None):
    # Check folder access based on the rule's folder
    existing_rule = storage.get("rules", rule_id)
    folder_to_check = existing_rule.get("folder") if existing_rule else rule.folder
    auth_module.require_folder_access(request, folder_to_check)
    """Update an existing alert rule."""
    existing = storage.get("rules", rule_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    # Preserve original id and created_at
    now = utc_now_iso()
    rule.id = rule_id
    rule.created_at = existing.get("created_at", now)
    rule.updated_at = now
    
    # Save updated rule to storage
    storage.save("rules", rule_id, rule.dict())
    
    # Regenerate and update rule file
    if rule.query_type == "logql":
        rule_data = rule_generator.generate_loki_rule(
            name=rule.name,
            query=rule.query,
            condition=rule.condition,
            duration=rule.duration,
            severity=rule.severity,
            labels=rule.labels,
            annotations=rule.annotations,
        )
        rule_generator.update_rule_file(rule_id, rule_data, "logql")
        await rule_generator.reload_loki()
    else:
        rule_data = rule_generator.generate_prometheus_rule(
            name=rule.name,
            query=rule.query,
            condition=rule.condition,
            duration=rule.duration,
            severity=rule.severity,
            labels=rule.labels,
            annotations=rule.annotations,
        )
        rule_generator.update_rule_file(rule_id, rule_data, "promql")
        await rule_generator.reload_prometheus()
    
    return rule


@api_router.get("/rules/{rule_id}/runbook")
async def get_rule_runbook(rule_id: str, request: Request = None):
    """Get the runbook for a rule (Markdown text or URL)."""
    rule = storage.get("rules", rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    auth_module.require_folder_access(request, rule.get("folder"))
    return {"rule_id": rule_id, "runbook": rule.get("runbook")}


@api_router.put("/rules/{rule_id}/runbook")
async def update_rule_runbook(rule_id: str, body: RunbookUpdate, request: Request = None):
    """Save or update the runbook for a rule. Empty/null removes it."""
    existing = storage.get("rules", rule_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Rule not found")
    auth_module.require_folder_access(request, existing.get("folder"))

    runbook = (body.runbook or "").strip() or None
    existing["runbook"] = runbook
    existing["updated_at"] = utc_now_iso()
    storage.save("rules", rule_id, existing)
    return {"rule_id": rule_id, "runbook": runbook}


# Rule Health Dashboard
@api_router.get("/rules/stats", response_model=RuleStats)
async def get_rules_stats(request: Request = None):
    """Return aggregated statistics across all alert rules."""
    auth_module.require_auth(request)
    
    rules = storage.list("rules")
    active_alerts = storage.list("alerts/active")
    history = storage.list("alerts/history")
    
    from datetime import datetime, timezone, timedelta
    
    now = datetime.now(timezone.utc)
    seven_days_ago = now - timedelta(days=7)
    
    # Count by severity
    by_severity: Dict[str, int] = {}
    for r in rules:
        sev = r.get("severity", "warning")
        by_severity[sev] = by_severity.get(sev, 0) + 1
    
    # Count by folder
    by_folder: Dict[str, int] = {}
    for r in rules:
        folder = r.get("folder") or "Uncategorized"
        by_folder[folder] = by_folder.get(folder, 0) + 1
    
    # Silenced rules (silenced_until is not null and still in the future)
    silenced_count = 0
    for r in rules:
        silenced_until = r.get("silenced_until")
        if silenced_until:
            try:
                su = datetime.fromisoformat(silenced_until.replace("Z", "+00:00"))
                if su > now:
                    silenced_count += 1
            except (ValueError, TypeError):
                pass
    
    return RuleStats(
        total_rules=len(rules),
        rules_by_severity=by_severity,
        rules_by_folder=by_folder,
        silenced_rules=silenced_count,
        active_alerts_count=len(active_alerts),
    )


def _parse_duration(duration_str: str) -> float:
    """Parse duration string like '5m', '2h', '1d' to minutes."""
    if not duration_str:
        return 0
    duration_str = duration_str.strip().lower()
    total_minutes = 0
    i = 0
    num_str = ""
    while i < len(duration_str) and (duration_str[i].isdigit() or duration_str[i] == '.'):
        num_str += duration_str[i]
        i += 1
    if num_str:
        num = float(num_str)
        unit = duration_str[i:].strip()
        if unit.startswith('s'):
            total_minutes = num / 60
        elif unit.startswith('m'):
            total_minutes = num
        elif unit.startswith('h'):
            total_minutes = num * 60
        elif unit.startswith('d'):
            total_minutes = num * 1440
        else:
            total_minutes = num
    return total_minutes


def _calculate_rule_health(rule: Dict, active_alerts: List[Dict], history: List[Dict], now: datetime) -> Dict:
    """Calculate health score and metrics for a single rule."""
    rule_id = rule.get("id", "")
    rule_name = rule.get("name", "")
    severity = rule.get("severity", "warning")
    folder = rule.get("folder")
    created_at_str = rule.get("created_at", "")
    silenced_until = rule.get("silenced_until")
    
    # Check if currently silenced
    is_silenced = False
    if silenced_until:
        try:
            su = datetime.fromisoformat(silenced_until.replace("Z", "+00:00"))
            is_silenced = su > now
        except (ValueError, TypeError):
            pass
    
    # Find matching active alerts (match by alertname)
    current_status = None
    for a in active_alerts:
        if a.get("alertname") == rule_name and a.get("status") == "firing":
            current_status = "firing"
            break
    
    # Find matching history entries (match by alertname)
    matching_history = [h for h in history if h.get("alertname") == rule_name]
    
    # Calculate fire count in last 7 days
    seven_days_ago = now - timedelta(days=7)
    fires_7d = []
    for h in matching_history:
        starts_at = h.get("starts_at")
        if starts_at:
            try:
                ts = datetime.fromisoformat(starts_at.replace("Z", "+00:00"))
                if ts >= seven_days_ago:
                    fires_7d.append(h)
            except (ValueError, TypeError):
                pass
    
    fire_count_7d = len(fires_7d)
    
    # Calculate average duration from history
    durations = []
    for h in matching_history:
        starts_at = h.get("starts_at")
        ends_at = h.get("ends_at")
        if starts_at and ends_at:
            try:
                start_ts = datetime.fromisoformat(starts_at.replace("Z", "+00:00"))
                end_ts = datetime.fromisoformat(ends_at.replace("Z", "+00:00"))
                dur_minutes = (end_ts - start_ts).total_seconds() / 60
                if dur_minutes > 0:
                    durations.append(dur_minutes)
            except (ValueError, TypeError):
                pass
    
    avg_duration = sum(durations) / len(durations) if durations else 0
    
    # Last fired time
    last_fired = None
    if matching_history:
        sorted_hist = sorted(matching_history, key=lambda x: x.get("starts_at", ""), reverse=True)
        last_fired = sorted_hist[0].get("starts_at")
    
    # Calculate health score
    score = 100
    
    # Fire frequency penalties
    if fire_count_7d > 50:
        score -= 30
    elif fire_count_7d > 20:
        score -= 15
    
    # Duration penalties
    if avg_duration > 240:
        score -= 20
    elif avg_duration > 60:
        score -= 10
    
    # Silenced penalty
    if is_silenced:
        score -= 5
    
    # Dead rule penalty
    if fire_count_7d == 0 and created_at_str:
        try:
            created = datetime.fromisoformat(created_at_str.replace("Z", "+00:00"))
            if (now - created).days > 30:
                score -= 20
        except (ValueError, TypeError):
            pass
    
    score = max(0, score)
    
    # Build fire history for chart (last 30 days of fire events)
    thirty_days_ago = now - timedelta(days=30)
    fire_history = []
    for h in matching_history:
        starts_at = h.get("starts_at")
        if starts_at:
            try:
                ts = datetime.fromisoformat(starts_at.replace("Z", "+00:00"))
                if ts >= thirty_days_ago:
                    fire_history.append({
                        "timestamp": starts_at,
                        "status": h.get("status", "resolved"),
                    })
            except (ValueError, TypeError):
                pass
    
    fire_history.sort(key=lambda x: x["timestamp"])
    
    return {
        "rule_id": rule_id,
        "rule_name": rule_name,
        "folder": folder,
        "severity": severity,
        "last_fired": last_fired,
        "fire_count_7d": fire_count_7d,
        "avg_duration_minutes": round(avg_duration, 1),
        "current_status": current_status,
        "health_score": score,
        "fire_history": fire_history,
    }


@api_router.get("/rules/health/list")
async def get_rules_health_list(request: Request = None):
    """Return all rules with their health scores, sorted worst first."""
    auth_module.require_auth(request)
    
    rules = storage.list("rules")
    active_alerts = storage.list("alerts/active")
    history = storage.list("alerts/history")
    
    from datetime import datetime, timezone
    
    now = datetime.now(timezone.utc)
    
    results = []
    for rule in rules:
        health = _calculate_rule_health(rule, active_alerts, history, now)
        results.append(RuleHealthItem(**health))
    
    # Sort by health_score ASC (worst first)
    results.sort(key=lambda x: x.health_score)
    
    return results


@api_router.get("/rules/{rule_id}/health")
async def get_rule_health(rule_id: str, request: Request = None):
    """Return health score and details for a specific rule."""
    auth_module.require_auth(request)
    
    rule = storage.get("rules", rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    active_alerts = storage.list("alerts/active")
    history = storage.list("alerts/history")
    
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    
    health = _calculate_rule_health(rule, active_alerts, history, now)
    return health


# AI Alert Generation
@api_router.post("/ai/generate-alerts", response_model=List[AlertVariant])
async def generate_alert_variants(data: Dict[str, Any], request: Request = None):
    auth_module.require_admin(request)
    query = data.get("query")
    query_type = data.get("query_type", "promql")
    dashboard_title = data.get("dashboard_title", "")
    panel_title = data.get("panel_title", "")
    provider_id = data.get("provider_id")
    
    if not query:
        raise HTTPException(status_code=400, detail="Query is required")
    
    return await alert_ai_generator.generate_variants(
        query=query,
        query_type=query_type,
        dashboard_title=dashboard_title,
        panel_title=panel_title,
        provider_id=provider_id,
    )


@api_router.post("/validate-query")
async def validate_query(data: Dict[str, Any], request: Request = None):
    auth_module.require_admin(request)
    query = data.get("query")
    query_type = data.get("query_type", "promql")
    
    if not query:
        raise HTTPException(status_code=400, detail="Query is required")
    
    return await query_validator.validate(query, query_type)


# Webhook
@api_router.post("/webhooks/alerts")
async def receive_alert_webhook(
    data: Dict[str, Any], background_tasks: BackgroundTasks
):
    """Receive alerts from Alertmanager. Save immediately, diagnose in background.
    
    Deduplication logic:
    - Firing: check if active alert with same fingerprint exists. If yes, update starts_at.
      If no, create new active alert.
    - Resolved: find active alert with same fingerprint, move to history. If no active found,
      do nothing (user may have already resolved it manually).
    """
    alerts = data.get("alerts", [])
    created_count = 0
    resolved_count = 0
    
    for alert_data in alerts:
        now = utc_now_iso()
        status = alert_data.get("status", "firing")
        fingerprint = alert_data.get("fingerprint", "")
        alertname = alert_data.get("labels", {}).get("alertname", "Unknown")
        
        # Check if rule is silenced (either directly or via folder)
        is_silenced = False
        matching_rule = None
        rules = storage.list("rules")
        for rule in rules:
            if rule.get("name") == alertname:
                matching_rule = rule
                break
        
        if matching_rule:
            # Check rule-level silence first (has priority over folder)
            if "silenced_until" in matching_rule:
                silence_until = matching_rule["silenced_until"]
                if silence_until is None:
                    # null could mean "never set" or "explicitly unsilenced"
                    # Only ignore folder if user explicitly unsilenced
                    if matching_rule.get("user_unsilenced") is True:
                        is_silenced = False
                    else:
                        # Never silenced, check folder
                        folder_name = matching_rule.get("folder")
                        if folder_name:
                            is_silenced = folder_manager.is_folder_silenced(folder_name)
                else:
                    try:
                        dt = datetime.fromisoformat(silence_until.replace("Z", "+00:00"))
                        if datetime.now(timezone.utc) < dt:
                            is_silenced = True
                    except (ValueError, TypeError):
                        pass
            else:
                # No explicit rule-level silence — check folder
                folder_name = matching_rule.get("folder")
                if folder_name:
                    is_silenced = folder_manager.is_folder_silenced(folder_name)
        
        if is_silenced:
            # Silenced alert: skip creation/diagnosis but log it
            print(f"Alert '{alertname}' is silenced, skipping webhook processing")
            continue
        
        if status == "firing":
            # Check for existing active alert with same fingerprint
            active_alerts = storage.list("alerts/active")
            existing = None
            for a in active_alerts:
                if a.get("fingerprint") == fingerprint and a.get("alertname") == alertname:
                    existing = a
                    break
            
            if existing:
                # Update existing alert's start time, don't create duplicate
                existing["starts_at"] = alert_data.get("startsAt", now)
                existing["updated_at"] = now
                # If was resolving, cancel the delayed resolve by resetting status
                if existing.get("status") == "resolving":
                    existing["resolve_at"] = None
                existing["status"] = "firing"
                storage.save("alerts/active", existing["id"], existing)
            else:
                # Create new active alert
                alert_id = str(uuid.uuid4())
                # Try to find matching rule to get resolve_timeout, folder, and runbook
                resolve_timeout = 5  # default
                folder = None
                runbook = None
                rules = storage.list("rules")
                for rule in rules:
                    if rule.get("name") == alertname:
                        resolve_timeout = rule.get("resolve_timeout", 5)
                        folder = rule.get("folder")
                        runbook = rule.get("runbook")
                        break
                
                alert = {
                    "id": alert_id,
                    "alertname": alertname,
                    "status": "firing",
                    "severity": alert_data.get("labels", {}).get("severity", "warning"),
                    "summary": alert_data.get("annotations", {}).get("summary", ""),
                    "description": alert_data.get("annotations", {}).get("description", ""),
                    "labels": alert_data.get("labels", {}),
                    "annotations": alert_data.get("annotations", {}),
                    "starts_at": alert_data.get("startsAt", now),
                    "ends_at": None,
                    "generator_url": alert_data.get("generatorURL", ""),
                    "fingerprint": fingerprint,
                    "diagnosis": None,
                    "diagnosis_status": "pending",
                    "read": False,
                    "created_at": now,
                    "updated_at": now,
                    "resolve_timeout": resolve_timeout,
                    "resolve_at": None,
                    "folder": folder,
                    "runbook": runbook,
                }
                storage.save("alerts/active", alert_id, alert)
                # Run diagnosis first, then send notification with diagnosis
                # Use asyncio.create_task directly - it works correctly in async context
                asyncio.create_task(_diagnose_and_notify(alert_id))
                created_count += 1
        
        elif status == "resolved":
            # Find active alert with same fingerprint
            active_alerts = storage.list("alerts/active")
            existing = None
            for a in active_alerts:
                if a.get("fingerprint") == fingerprint and a.get("alertname") == alertname:
                    existing = a
                    break
            
            if existing:
                # Start delayed resolve instead of immediate move to history
                existing_status = existing.get("status")
                if existing_status == "firing":
                    resolve_timeout = existing.get("resolve_timeout", 5)
                    resolve_at = (datetime.now(timezone.utc) + __import__('datetime').timedelta(minutes=resolve_timeout)).isoformat().replace("+00:00", "Z")
                    existing["status"] = "resolving"
                    existing["resolve_at"] = resolve_at
                    existing["updated_at"] = now
                    storage.save("alerts/active", existing["id"], existing)
                    # Save to persistent queue for reliability across restarts
                    webhook_queue.enqueue(existing["id"], resolve_at)
                    # Schedule background task to complete resolve after timeout
                    # Use asyncio.create_task for async function in async context
                    asyncio.create_task(_process_delayed_resolve(existing["id"], resolve_at))
                    # Do NOT send notification here - it will be sent when alert is fully resolved
                    # This prevents duplicate notifications (one on resolve webhook, one after timeout)
                    resolved_count += 1
                # If already resolving, do nothing (timeout already scheduled)
            # If no active alert found, do nothing (already resolved manually)
    
    return {
        "status": "received",
        "count": len(alerts),
        "created": created_count,
        "resolved": resolved_count,
    }


# Alert History - MUST be before /alerts/{alert_id} to avoid route conflict
@api_router.get("/alerts/history", response_model=List[Alert])
async def list_alert_history(
    q: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    request: Request = None,
):
    user = auth_module.require_auth(request)
    alerts = storage.list("alerts/history")
    
    # Filter alerts for user role - only show alerts from assigned folders
    if user["role"] == "user":
        user_folders = user.get("folders", [])
        alerts = [a for a in alerts if a.get("folder") in user_folders]
    
    if q:
        alerts = [
            alert
            for alert in alerts
            if q.lower() in alert.get("alertname", "").lower()
            or q.lower() in alert.get("description", "").lower()
        ]
    
    if start or end:
        from datetime import datetime as dt
        
        start_dt = dt.fromisoformat(start) if start else None
        end_dt = dt.fromisoformat(end) if end else None
        
        filtered = []
        for alert in alerts:
            try:
                alert_dt = dt.fromisoformat(alert.get("starts_at", ""))
                if start_dt and alert_dt < start_dt:
                    continue
                if end_dt and alert_dt > end_dt:
                    continue
                filtered.append(alert)
            except (ValueError, TypeError):
                continue
        alerts = filtered
    
    return alerts


@api_router.delete("/alerts/history")
async def clear_alert_history(request: Request = None):
    auth_module.require_admin(request)
    """Clear all alert history. Active alerts are preserved."""
    import shutil
    history_dir = os.path.join(settings.data_dir, "alerts", "history")
    if os.path.exists(history_dir):
        shutil.rmtree(history_dir)
        os.makedirs(history_dir, exist_ok=True)
    return {"status": "cleared", "message": "Alert history cleared"}


# Active Alerts
@api_router.get("/alerts", response_model=List[Alert])
async def list_active_alerts(request: Request = None):
    user = auth_module.require_auth(request)
    alerts = storage.list("alerts/active")
    
    # Filter alerts for user role - only show alerts from assigned folders
    if user["role"] == "user":
        user_folders = user.get("folders", [])
        alerts = [a for a in alerts if a.get("folder") in user_folders]
    
    return alerts


@api_router.get("/alerts/unread-count")
async def get_unread_count(request: Request = None):
    """Return the number of active alerts."""
    user = auth_module.require_auth(request)
    alerts = storage.list("alerts/active")
    
    # Filter alerts for user role - only count alerts from assigned folders
    if user["role"] == "user":
        user_folders = user.get("folders", [])
        alerts = [a for a in alerts if a.get("folder") in user_folders]
    
    return {"unread_count": len(alerts)}


@api_router.post("/alerts/{alert_id}/feedback")
async def submit_feedback(
    alert_id: str, 
    feedback: Dict[str, Any], 
    request: Request = None
):
    """Submit feedback for an alert's AI diagnosis.
    
    Body: {"helpful": true/false, "user_id": "optional"}
    Returns existing or new feedback record.
    """
    auth_module.require_auth(request)
    
    user = auth_module.get_current_user(request)
    user_id = user.get("username", "anonymous") if isinstance(user, dict) else str(user)
    
    # Get user_id from request body if provided, otherwise use authenticated user
    helpful = feedback.get("helpful")
    if helpful is None:
        raise HTTPException(status_code=400, detail="helpful field is required")
    
    fb_user_id = feedback.get("user_id", user_id)
    
    # Check if feedback already exists for this alert+user+helpful combo
    existing = storage.list("alert_feedback")
    for f in existing:
        if (f.get("alert_id") == alert_id and 
            f.get("user_id") == fb_user_id and 
            f.get("helpful") == helpful):
            return f
    
    # Create new feedback record
    now = utc_now_iso()
    record = {
        "id": str(uuid.uuid4()),
        "alert_id": alert_id,
        "user_id": fb_user_id,
        "helpful": helpful,
        "timestamp": now,
    }
    storage.save("alert_feedback", record["id"], record)
    return record


@api_router.get("/alerts/feedback/stats")
async def get_feedback_stats(request: Request = None):
    """Get aggregated feedback statistics."""
    auth_module.require_auth(request)
    
    feedbacks = storage.list("alert_feedback")
    
    total = len(feedbacks)
    helpful_count = sum(1 for f in feedbacks if f.get("helpful"))
    not_helpful_count = total - helpful_count
    helpful_rate = round(helpful_count / total * 100, 1) if total > 0 else 0
    
    # Breakdown by severity — need to look up alerts to get severity/folder
    by_severity: Dict[str, Dict[str, int]] = {}
    by_folder: Dict[str, Dict[str, int]] = {}
    
    for f in feedbacks:
        aid = f.get("alert_id", "")
        alert = storage.get("alerts/active", aid) or storage.get("alerts/history", aid)
        severity = alert.get("severity", "unknown") if alert else "unknown"
        folder = alert.get("folder") or "Uncategorized" if alert else "Unknown"
        
        if severity not in by_severity:
            by_severity[severity] = {"helpful": 0, "not_helpful": 0}
        if folder not in by_folder:
            by_folder[folder] = {"helpful": 0, "not_helpful": 0}
        
        if f.get("helpful"):
            by_severity[severity]["helpful"] += 1
            by_folder[folder]["helpful"] += 1
        else:
            by_severity[severity]["not_helpful"] += 1
            by_folder[folder]["not_helpful"] += 1
    
    return {
        "total": total,
        "helpful_count": helpful_count,
        "not_helpful_count": not_helpful_count,
        "helpful_rate": helpful_rate,
        "by_severity": by_severity,
        "by_folder": by_folder,
    }


@api_router.post("/alerts/mark-all-read")
async def mark_all_alerts_read(request: Request = None):
    auth_module.require_editor(request)
    """Mark all active alerts as read."""
    alerts = storage.list("alerts/active")
    count = 0
    for alert in alerts:
        if not alert.get("read", False):
            alert["read"] = True
            alert["updated_at"] = utc_now_iso()
            storage.save("alerts/active", alert["id"], alert)
            count += 1
    
    return {"status": "read", "count": count}


@api_router.get("/alerts/{alert_id}", response_model=Alert)
async def get_alert(alert_id: str, request: Request = None):
    auth_module.require_auth(request)
    alert = storage.get("alerts/active", alert_id)
    if not alert:
        # Check history
        alert = storage.get("alerts/history", alert_id)
        if not alert:
            raise HTTPException(status_code=404, detail="Alert not found")
    return Alert(**alert)


@api_router.post("/alerts/{alert_id}/read")
async def mark_alert_read(alert_id: str, request: Request = None):
    auth_module.require_editor(request)
    """Mark a single alert as read."""
    alert = storage.get("alerts/active", alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    
    alert["read"] = True
    alert["updated_at"] = utc_now_iso()
    storage.save("alerts/active", alert_id, alert)
    
    return {"status": "read"}


@api_router.post("/alerts/{alert_id}/force-resolve")
async def force_resolve_alert(alert_id: str, request: Request = None):
    auth_module.require_editor(request)
    """Force move an alert to history immediately. Use when Alertmanager resolved webhook was lost."""
    alert = storage.get("alerts/active", alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    
    now = utc_now_iso()
    alert["status"] = "resolved"
    alert["ends_at"] = now
    alert["updated_at"] = now
    alert["resolution_reason"] = "manual_force_resolve"
    
    storage.save("alerts/history", alert_id, alert)
    storage.delete("alerts/active", alert_id)
    webhook_queue.dequeue(alert_id)
    
    # Send resolved notification
    asyncio.create_task(_send_notifications(alert_id, alert))
    
    return {"status": "resolved", "message": "Alert moved to history"}


@api_router.get("/webhooks/queue")
async def get_webhook_queue(request: Request = None):
    """Get pending resolved alerts from persistent queue (for debugging)."""
    auth_module.require_auth(request)
    pending = webhook_queue.list_pending()
    return {
        "pending_count": len(pending),
        "items": pending,
    }


# Notification Channels
@api_router.get("/notification-channels", response_model=List[NotificationChannel])
async def list_notification_channels(request: Request = None):
    auth_module.require_auth(request)
    return storage.list("notification_channels")


@api_router.post("/notification-channels", response_model=NotificationChannel)
async def create_notification_channel(channel: NotificationChannel, request: Request = None):
    auth_module.require_admin(request)
    if not channel.id:
        channel.id = str(uuid.uuid4())
    now = utc_now_iso()
    channel.created_at = now
    channel.updated_at = now
    storage.save("notification_channels", channel.id, channel.dict())
    return channel


@api_router.put("/notification-channels/{channel_id}", response_model=NotificationChannel)
async def update_notification_channel(channel_id: str, channel: NotificationChannel, request: Request = None):
    auth_module.require_admin(request)
    existing = storage.get("notification_channels", channel_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Channel not found")
    
    channel.id = channel_id
    channel.created_at = existing.get("created_at")
    channel.updated_at = utc_now_iso()
    storage.save("notification_channels", channel_id, channel.dict())
    return channel


@api_router.delete("/notification-channels/{channel_id}")
async def delete_notification_channel(channel_id: str, request: Request = None):
    auth_module.require_admin(request)
    existing = storage.get("notification_channels", channel_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Channel not found")
    
    # Remove channel from any rules that reference it
    rules = storage.list("rules")
    for rule in rules:
        if channel_id in rule.get("channels", []):
            rule["channels"] = [c for c in rule["channels"] if c != channel_id]
            rule["updated_at"] = utc_now_iso()
            storage.save("rules", rule["id"], rule)
    
    # Remove channel from any folders that reference it
    folder_manager.remove_channel_from_all_folders(channel_id)
    
    storage.delete("notification_channels", channel_id)
    return {"status": "deleted"}


@api_router.post("/notification-channels/{channel_id}/test")
async def test_notification_channel(channel_id: str, request: Request = None):
    auth_module.require_admin(request)
    """Test notification channel by sending a test alert."""
    channel_data = storage.get("notification_channels", channel_id)
    if not channel_data:
        raise HTTPException(status_code=404, detail="Channel not found")
    
    ch_type = channel_data.get("channel_type")
    config = channel_data.get("config", {})
    
    test_alert = {
        "alertname": "Test Alert",
        "status": "firing",
        "severity": "warning",
        "description": "This is a test notification from AlertOps.",
        "summary": "Test notification",
        "labels": {"test": "true", "source": "alertops"},
        "annotations": {},
        "starts_at": utc_now_iso(),
        "diagnosis": None,
        "generator_url": "",
        "fingerprint": "test-fingerprint",
    }
    
    notifier: Optional[BaseNotifier] = None
    if ch_type == "telegram":
        notifier = TelegramNotifier(config)
    elif ch_type == "webhook":
        notifier = WebhookNotifier(config)
    elif ch_type == "discord":
        notifier = DiscordNotifier(config)
    elif ch_type == "email":
        notifier = EmailNotifier(config)
    if not notifier:
        raise HTTPException(status_code=400, detail=f"Unknown channel type: {ch_type}")
    
    success = await notifier.send(test_alert)
    if success:
        return {"status": "sent", "channel_id": channel_id}
    else:
        raise HTTPException(status_code=502, detail="Failed to send test notification")


# LLM Providers
@api_router.get("/providers", response_model=List[LLMProvider])
async def list_providers(request: Request = None):
    auth_module.require_auth(request)
    return storage.list("providers")


@api_router.post("/providers", response_model=LLMProvider)
async def create_provider(provider: LLMProvider, request: Request = None):
    auth_module.require_admin(request)
    now = utc_now_iso()
    provider.created_at = now
    
    # If this is the first provider or marked as default, unset others
    if provider.is_default:
        existing = storage.list("providers")
        for p in existing:
            if p.get("is_default"):
                p["is_default"] = False
                storage.save("providers", p["id"], p)
    
    storage.save("providers", provider.id, provider.dict())
    return provider


@api_router.put("/providers/{provider_id}", response_model=LLMProvider)
async def update_provider(provider_id: str, provider: LLMProvider, request: Request = None):
    auth_module.require_admin(request)
    """Update an existing LLM provider."""
    if provider_id == "demo-default":
        raise HTTPException(status_code=403, detail="Cannot edit the built-in Demo provider")
    
    existing = storage.get("providers", provider_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Provider not found")
    
    # Preserve created_at
    provider.id = provider_id
    provider.created_at = existing.get("created_at")
    
    # If setting as default, unset others
    if provider.is_default:
        existing_providers = storage.list("providers")
        for p in existing_providers:
            if p.get("id") != provider_id and p.get("is_default"):
                p["is_default"] = False
                storage.save("providers", p["id"], p)
    
    storage.save("providers", provider_id, provider.dict())
    return provider


@api_router.delete("/providers/{provider_id}")
async def delete_provider(provider_id: str, request: Request = None):
    auth_module.require_admin(request)
    if provider_id == "demo-default":
        raise HTTPException(status_code=403, detail="Cannot delete the built-in Demo provider")
    
    storage.delete("providers", provider_id)
    return {"status": "deleted"}


@api_router.post("/providers/{provider_id}/default")
async def set_default_provider(provider_id: str, request: Request = None):
    auth_module.require_admin(request)
    provider = storage.get("providers", provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    
    # Unset all others
    existing = storage.list("providers")
    for p in existing:
        if p.get("is_default"):
            p["is_default"] = False
            storage.save("providers", p["id"], p)
    
    provider["is_default"] = True
    storage.save("providers", provider_id, provider)
    
    return {"status": "updated"}


@api_router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: str, request: Request = None):
    auth_module.require_admin(request)
    """Test LLM provider connectivity by making a minimal API call."""
    provider_data = storage.get("providers", provider_id)
    if not provider_data:
        raise HTTPException(status_code=404, detail="Provider not found")
    
    provider_type = provider_data.get("provider_type", "openai")
    
    # Demo provider is always healthy
    if provider_type == "demo":
        return {"status": "healthy", "provider_id": provider_id, "error": None}
    
    base_url = provider_data.get("base_url", "").strip()
    api_key = provider_data.get("api_key", "")
    model = provider_data.get("model", "gpt-4")
    
    if not base_url or base_url == "http://localhost":
        return {"status": "unhealthy", "provider_id": provider_id, "error": "Invalid base URL"}
    
    try:
        from llm import get_provider
        
        llm = get_provider(provider_type, base_url, api_key, model)
        # Make a minimal test call
        response = await llm.generate("Say 'ok' and nothing else.", temperature=0, max_tokens=10)
        
        if response and len(response.strip()) > 0:
            return {"status": "healthy", "provider_id": provider_id, "error": None}
        else:
            return {"status": "unhealthy", "provider_id": provider_id, "error": "Empty response"}
            
    except httpx.ConnectError as e:
        return {"status": "unhealthy", "provider_id": provider_id, "error": f"Connection failed: {str(e)}"}
    except httpx.HTTPStatusError as e:
        return {"status": "unhealthy", "provider_id": provider_id, "error": f"HTTP {e.response.status_code}: {e.response.text[:200]}"}
    except Exception as e:
        return {"status": "unhealthy", "provider_id": provider_id, "error": str(e)[:200]}


# Grafana embed proxy - fixes relative paths in Grafana 11 solo panels
@api_router.get("/grafana-proxy/solo/{uid}/{slug}")
async def grafana_solo_proxy(uid: str, slug: str, request: Request):
    """
    Proxy Grafana solo panel requests and fix relative paths.
    Grafana 11 generates relative paths like 'public/build/...' 
    which break when loaded from /d-solo/... paths.
    """
    query_string = str(request.query_params)
    grafana_url = f"http://grafana:3000/d-solo/{uid}/{slug}"
    if query_string:
        grafana_url += f"?{query_string}"
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(grafana_url)
            resp.raise_for_status()
            html = resp.text
            
            # Fix relative paths by adding leading slash
            html = html.replace('src="public/', 'src="/public/')
            html = html.replace('href="public/', 'href="/public/')
            
            return HTMLResponse(content=html, status_code=200)
    except Exception as e:
        return HTMLResponse(
            content=f"<html><body>Failed to load panel: {e}</body></html>",
            status_code=502
        )


@api_router.post("/query-range", response_model=QueryRangeResponse)
async def query_range(req: QueryRangeRequest, request: Request = None):
    auth_module.require_auth(request)
    """
    Execute a range query against Prometheus or Loki and return time-series data for charting.
    """
    now = datetime.utcnow()
    start = now.timestamp() - req.seconds
    end = now.timestamp()
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            if req.query_type == "logql":
                # Loki range query
                url = f"{settings.loki_url}/loki/api/v1/query_range"
                params = {
                    "query": req.query,
                    "start": int(start * 1e9),  # nanoseconds
                    "end": int(end * 1e9),
                    "step": req.step or "30s",
                }
            else:
                # Prometheus range query
                url = f"{settings.prometheus_url}/api/v1/query_range"
                params = {
                    "query": req.query,
                    "start": start,
                    "end": end,
                    "step": req.step or "30s",
                }
            
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
            
            if data.get("status") != "success":
                return QueryRangeResponse(
                    status="error",
                    error=data.get("error", "Query failed"),
                    series=[],
                )
            
            result = data.get("data", {}).get("result", [])
            series = []
            
            for item in result:
                metric = item.get("metric", {})
                values = item.get("values", [])
                
                # Convert to simple [timestamp, value] pairs
                points = []
                for v in values:
                    if isinstance(v, list) and len(v) == 2:
                        ts = float(v[0])
                        val = v[1]
                        # Try to parse as float, fallback to string
                        try:
                            val = float(val)
                        except (ValueError, TypeError):
                            pass
                        points.append([ts, val])
                
                series.append({
                    "metric": metric,
                    "values": points,
                })
            
            return QueryRangeResponse(
                status="success",
                series=series,
            )
            
    except Exception as e:
        return QueryRangeResponse(
            status="error",
            error=str(e),
            series=[],
        )


# Test query cache: (query, query_type) -> (timestamp, response)
_test_query_cache: Dict[tuple, tuple] = {}
TEST_QUERY_CACHE_TTL = 10  # seconds


@api_router.post("/rules/test-query")
async def test_query(req: TestQueryRequest, request: Request = None) -> Union[TestQueryResponse, TestQueryErrorResponse]:
    """
    Execute an instant query against Prometheus (PromQL) or Loki (LogQL)
    and return the result count plus up to 10 sample results.
    Results are cached for 10 seconds to avoid repeated queries during testing.
    """
    auth_module.require_admin(request)

    if req.query_type not in ("promql", "logql"):
        raise HTTPException(status_code=400, detail="query_type must be 'promql' or 'logql'")
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail="Query is required")

    cache_key = (req.query.strip(), req.query_type)
    cached = _test_query_cache.get(cache_key)
    if cached and (time.time() - cached[0]) < TEST_QUERY_CACHE_TTL:
        return cached[1]

    start_time = time.time()

    try:
        async with httpx.AsyncClient(timeout=settings.query_test_timeout) as client:
            if req.query_type == "logql":
                # Loki instant query
                url = f"{settings.loki_url}/loki/api/v1/query"
                params = {
                    "query": req.query,
                    "time": int(time.time() * 1e9),  # nanoseconds
                }
            else:
                # Prometheus instant query
                url = f"{settings.prometheus_url}/api/v1/query"
                params = {
                    "query": req.query,
                }

            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()

            if data.get("status") != "success":
                return {
                    "error": data.get("error", "Query failed"),
                    "query_type": req.query_type,
                }

            result = data.get("data", {}).get("result", [])
            samples = []

            for item in result[:10]:
                if req.query_type == "logql":
                    # Loki: entries with labels and log lines
                    entry = {
                        "labels": item.get("stream", {}),
                        "values": [],
                    }
                    for v in item.get("values", [])[:10]:
                        if isinstance(v, list) and len(v) == 2:
                            entry["values"].append(v[1])
                    samples.append(entry)
                else:
                    # Prometheus: metric labels + instant value
                    value = item.get("value", [])
                    samples.append({
                        "labels": item.get("metric", {}),
                        "values": [value[1] if len(value) == 2 else None],
                    })

            response = TestQueryResponse(
                result_count=len(result),
                results=samples,
                query_type=req.query_type,
                execution_time_ms=int((time.time() - start_time) * 1000),
            )
            _test_query_cache[cache_key] = (time.time(), response)
            return response

    except httpx.ConnectError:
        target = "Loki" if req.query_type == "logql" else "Prometheus"
        return {"error": f"Cannot connect to {target}. Is the service running?", "query_type": req.query_type}
    except httpx.TimeoutException:
        return {"error": f"Query timed out after {settings.query_test_timeout:.0f}s", "query_type": req.query_type}
    except httpx.HTTPStatusError as e:
        detail = ""
        try:
            detail = e.response.json().get("error", "")
        except Exception:
            pass
        return {"error": f"HTTP {e.response.status_code}: {detail or e.response.text[:200]}", "query_type": req.query_type}
    except Exception as e:
        return {"error": str(e), "query_type": req.query_type}


# Cleanup endpoints
@api_router.post("/cleanup/run")
async def run_cleanup(dry_run: bool = False, request: Request = None):
    auth_module.require_admin(request)
    """Manually trigger alert history cleanup."""
    return cleanup_service.run_cleanup(dry_run=dry_run)


@api_router.get("/cleanup/logs")
async def get_cleanup_logs(limit: int = 100, request: Request = None):
    """Get recent cleanup operation logs."""
    auth_module.require_auth(request)
    return {"logs": cleanup_service.get_logs(limit)}


@api_router.get("/cleanup/config")
async def get_cleanup_config(request: Request = None):
    """Get current cleanup configuration."""
    auth_module.require_auth(request)
    return {
        "retention_days": settings.alert_history_retention_days,
        "action": settings.alert_history_cleanup_action,
        "schedule": "Daily at 3:00 AM UTC",
    }


@api_router.get("/cleanup/archives")
async def get_archives(request: Request = None):
    """Get information about archived alert history."""
    auth_module.require_auth(request)
    return cleanup_service.get_archive_info()



# Public Status Page endpoint (no auth required when enabled)
_status_cache = {"data": None, "time": 0}


@api_router.get("/status")
async def get_public_status(request: Request = None):
    """Public status page data. No authentication required. Returns aggregated folder/service status."""
    import time
    
    # Check if status page is enabled
    if not settings.status_page_enabled:
        raise HTTPException(status_code=404, detail="Status page is not enabled")
    
    # Use cache for 5 seconds to avoid excessive polling
    now = time.time()
    if now - _status_cache["time"] < 5 and _status_cache["data"] is not None:
        return _status_cache["data"]
    
    alerts = storage.list("alerts/active")
    history = storage.list("alerts/history")
    
    # Group active alerts by folder
    folder_alerts: Dict[str, List[Dict]] = {}
    for a in alerts:
        folder = a.get("folder") or "Uncategorized"
        folder_alerts.setdefault(folder, []).append(a)
    
    # Determine status per folder
    SEVERITY_RANK = {"critical": 3, "warning": 2, "info": 1}
    
    folders_status = []
    for folder_name in sorted(folder_alerts.keys()):
        folder_active = folder_alerts[folder_name]
        max_sev_rank = 0
        max_severity = "info"
        for a in folder_active:
            r = SEVERITY_RANK.get(a.get("severity", "info"), 0)
            if r > max_sev_rank:
                max_sev_rank = r
                max_severity = a.get("severity", "info")
        
        if max_sev_rank >= 3:
            status = "outage"
        elif max_sev_rank >= 2:
            status = "degraded"
        else:
            status = "operational"
        
        folders_status.append({
            "name": folder_name,
            "status": status,
            "alert_count": len(folder_active),
            "max_severity": max_severity,
            "alerts": [
                {
                    "id": a["id"],
                    "alertname": a.get("alertname", ""),
                    "severity": a.get("severity", "warning"),
                    "description": a.get("description", "")[:200],
                    "starts_at": a.get("starts_at", ""),
                    "diagnosis": a.get("diagnosis"),
                }
                for a in sorted(folder_active, key=lambda x: x.get("starts_at", ""))
            ],
        })
    
    # Add folders with no active alerts (operational)
    all_folders_set = set(f["name"] for f in folders_status)
    rules = storage.list("rules")
    known_folders = set()
    for r in rules:
        f = r.get("folder")
        if f:
            known_folders.add(f)
    
    for fname in sorted(known_folders - all_folders_set):
        folders_status.append({
            "name": fname,
            "status": "operational",
            "alert_count": 0,
            "max_severity": None,
            "alerts": [],
        })
    
    # Build incident timeline from recent history (last 100 resolved alerts)
    timeline_events = []
    resolved = sorted(
        [a for a in history if a.get("status") == "resolved"],
        key=lambda x: x.get("ends_at", ""),
        reverse=True,
    )[:100]
    
    for a in resolved:
        timeline_events.append({
            "type": "resolved",
            "alertname": a.get("alertname", ""),
            "folder": a.get("folder") or "Uncategorized",
            "severity": a.get("severity", "warning"),
            "starts_at": a.get("starts_at", ""),
            "ends_at": a.get("ends_at", ""),
            "duration_seconds": 0,  # computed below
        })
    
    # Calculate durations
    for evt in timeline_events:
        try:
            start = datetime.fromisoformat(evt["starts_at"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(evt["ends_at"].replace("Z", "+00:00"))
            evt["duration_seconds"] = int((end - start).total_seconds())
        except (ValueError, TypeError):
            evt["duration_seconds"] = 0
    
    # MTTA / MTTF stats
    total_duration = sum(e["duration_seconds"] for e in timeline_events)
    mttr = total_duration / len(timeline_events) if timeline_events else 0
    
    # Count incidents by severity
    severity_counts = {"critical": 0, "warning": 0, "info": 0}
    for evt in timeline_events:
        sev = evt.get("severity", "warning")
        if sev in severity_counts:
            severity_counts[sev] += 1
    
    data = {
        "folders": folders_status,
        "timeline": timeline_events[:50],  # last 50 events
        "stats": {
            "total_incidents": len(timeline_events),
            "mttr_seconds": round(mttr),
            "severity_counts": severity_counts,
            "active_alert_count": len(alerts),
        },
        "branding": {
            "title": settings.status_page_title,
            "logo_url": settings.status_page_logo_url,
            "footer_text": settings.status_page_footer_text,
        },
    }
    
    _status_cache["data"] = data
    _status_cache["time"] = now
    
    return data


# Register router
app.include_router(api_router)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)