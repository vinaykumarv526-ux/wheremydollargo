"""
Reach Observer & Auto-Pivot Engine for @WhereMyDollarGo.
Inspects recent public Shorts views and automatically rotates creative visual theme,
voice, and pacing if average views fall below threshold (< 50 views).
"""
import datetime
import json
import os
import statistics
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

PIPELINE_DIR = Path(__file__).resolve().parent
ROOT = PIPELINE_DIR.parent.parent
STATE_FILE = PIPELINE_DIR / "strategy_state.json"
BUFFER_FILE = PIPELINE_DIR / "state.json"
REPORT_FILE = PIPELINE_DIR / "reach_report.md"


def parse_iso(s: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


def get_youtube_service():
    rt = os.environ.get("YT_REFRESH_TOKEN")
    cid = os.environ.get("YT_CLIENT_ID")
    csec = os.environ.get("YT_CLIENT_SECRET")

    if not (rt and cid and csec):
        tok_file = ROOT / "youtube_token.json"
        if tok_file.exists():
            d = json.loads(tok_file.read_text(encoding="utf-8"))
            rt = d.get("refresh_token")
            cid = d.get("client_id")
            csec = d.get("client_secret")

    if not (rt and cid and csec):
        raise RuntimeError("Missing YouTube OAuth credentials for reach_observer.")

    creds = Credentials(
        token=None,
        refresh_token=rt,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=cid,
        client_secret=csec,
        scopes=[
            "https://www.googleapis.com/auth/youtube.readonly",
            "https://www.googleapis.com/auth/youtube.upload",
        ],
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def observe_and_pivot(force: bool = False) -> dict:
    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    th = state["thresholds"]
    now = datetime.datetime.now(datetime.timezone.utc)

    last_obs = state.get("last_observation_utc")
    if last_obs and not force:
        hours_since = (now - parse_iso(last_obs)).total_seconds() / 3600.0
        if hours_since < th.get("min_interval_hours", 72):
            print(
                f"[REACH OBSERVER] Checked {hours_since:.1f}h ago (<{th.get('min_interval_hours', 72)}h). "
                f"Active method remains: {state['active_method']}"
            )
            return state

    youtube = get_youtube_service()
    ch_res = youtube.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    ch = ch_res["items"][0]
    stats = ch["statistics"]
    snap = {
        "views": int(stats.get("viewCount", 0)),
        "subscribers": int(stats.get("subscriberCount", 0)),
        "videos": int(stats.get("videoCount", 0)),
    }

    uploads_pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = youtube.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=25).execute()
    vids = [it["contentDetails"]["videoId"] for it in pl.get("items", [])]

    buf = json.loads(BUFFER_FILE.read_text(encoding="utf-8")) if BUFFER_FILE.exists() else {}
    method_by_yt = {
        s.get("youtube_id"): s.get("method")
        for s in buf.get("scheduled_slots", {}).values()
        if s.get("youtube_id")
    }

    active_method = state["active_method"]
    method_start = parse_iso(state["method_started_utc"])
    min_age = datetime.timedelta(hours=th["min_age_hours"])

    evaluated = []
    if vids:
        vres = youtube.videos().list(part="snippet,statistics,status", id=",".join(vids)).execute()
        for v in vres.get("items", []):
            if v["status"].get("privacyStatus") != "public":
                continue
            pub_dt = parse_iso(v["snippet"]["publishedAt"])
            if (now - pub_dt) < min_age:
                continue
            rec_method = method_by_yt.get(v["id"])
            if rec_method == active_method or (rec_method is None and pub_dt >= method_start):
                vs = v.get("statistics", {})
                evaluated.append({
                    "id": v["id"],
                    "title": v["snippet"]["title"],
                    "views": int(vs.get("viewCount", 0)),
                })

    prev_snap = state.get("last_channel_snapshot", snap)
    sub_delta = snap["subscribers"] - prev_snap.get("subscribers", 0)
    view_delta = snap["views"] - prev_snap.get("views", 0)

    if len(evaluated) < th["min_evaluated_videos"]:
        decision = "WAIT_FOR_DATA"
        next_method = active_method
        avg_v = statistics.mean([x["views"] for x in evaluated]) if evaluated else 0.0
        max_v = max([x["views"] for x in evaluated]) if evaluated else 0
        reason = (
            f"Only {len(evaluated)} public video(s) >= {th['min_age_hours']}h old for "
            f"{active_method} (need {th['min_evaluated_videos']})."
        )
    else:
        views_list = [x["views"] for x in evaluated]
        avg_v = statistics.mean(views_list)
        max_v = max(views_list)
        is_working = (
            avg_v >= th["keep_min_avg_views"]
            or max_v >= th["keep_min_max_views"]
            or sub_delta >= th["keep_min_sub_gain"]
        )
        if is_working:
            decision = "KEEP_METHOD"
            next_method = active_method
            reason = f"Reach target met on {active_method}: avg={avg_v:.1f}, max={max_v}, sub_delta={sub_delta:+d}."
        else:
            decision = "SWITCH_METHOD"
            rot = state["method_rotation"]
            idx = rot.index(active_method) if active_method in rot else 0
            next_method = rot[(idx + 1) % len(rot)]
            reason = (
                f"Low reach on {active_method} across {len(evaluated)} videos "
                f"(avg={avg_v:.1f} < {th['keep_min_avg_views']}, max={max_v} < {th['keep_min_max_views']}). "
                f"Auto-switching to {next_method}."
            )
            state["active_method"] = next_method
            state["method_started_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
            state["generation"] = state.get("generation", 1) + 1

    state["last_observation_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    state["last_channel_snapshot"] = snap
    state.setdefault("history", []).append({
        "observed_utc": state["last_observation_utc"],
        "evaluated_method": active_method,
        "decision": decision,
        "next_method": next_method,
        "evaluated_count": len(evaluated),
        "avg_views": round(avg_v, 2),
        "max_views": max_v,
        "view_delta": view_delta,
        "sub_delta": sub_delta,
        "reason": reason,
    })
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    md = [
        f"# @WhereMyDollarGo Reach Report ({now.strftime('%Y-%m-%d')})",
        f"- **Evaluated Method:** `{active_method}`",
        f"- **Decision:** **{decision}** -> Active next: `{next_method}`",
        f"- **Channel Totals:** {snap['views']} views ({view_delta:+d}), {snap['subscribers']} subs ({sub_delta:+d}), {snap['videos']} videos",
        f"- **Reason:** {reason}",
    ]
    REPORT_FILE.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[REACH OBSERVER] {decision}: {reason}")
    return state


if __name__ == "__main__":
    observe_and_pivot(force="--force" in sys.argv)
