"""Additive mobile API. Share the existing accounts, remote protocol and jobs store.
Volatile state is single-process and fails closed after a restart. No schema migration.
"""

from dataclasses import dataclass, field
import hashlib, json, secrets, threading, time
import httpx
from fastapi import BackgroundTasks, APIRouter, Request, HTTPException
from pydantic import BaseModel, Field
from typing import Literal
from .rules import InteractionQueue


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def merge(original, patch):
    result = dict(original)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = merge(result[k], v)
        else:
            result[k] = v
    return result


def validate(p):
    def need(ok):
        if not ok:
            raise HTTPException(422, "语速、音量或互动设置无效")

    for k, lo, hi in [("speechRate", 0.5, 2), ("appVolume", 0, 100)]:
        value = p.get(k, 1)
        need(type(value) in (float, int) and lo <= value <= hi)
    need(p.get("livePlatform", "douyin") in ("wechat", "douyin"))
    need(p.get("scriptLoopMode", "single") in ("single", "random"))
    for k in ("scriptLoop", "autoSpeechPauses"):
        need(isinstance(p.get(k, True), bool))
    for k in ("ttsVoiceId", "voice"):
        need(isinstance(p.get(k, ""), str))
    ids = p.get("scriptLoopIds", [])
    need(isinstance(ids, list) and all(isinstance(v, str) for v in ids))
    aux = p.get("auxiliary", {})
    need(isinstance(aux, dict))
    for key in ("welcome", "follow", "likes", "questions", "rooms"):
        c = aux.get(key, {})
        need(
            isinstance(c, dict)
            and isinstance(c.get("enabled", True), bool)
            and isinstance(c.get("text", ""), str)
        )
    interval = aux.get("welcome", {}).get("interval", 30)
    need(type(interval) in (int, float) and 30 <= interval <= 40)
    rules = aux.get("questions", {}).get("rules", [])
    need(isinstance(rules, list))
    for r in rules:
        need(
            isinstance(r, dict)
            and isinstance(r.get("keywords", ""), str)
            and isinstance(r.get("answerDraft", ""), str)
        )
        need(
            isinstance(r.get("answers", []), list)
            and all(isinstance(x, str) for x in r.get("answers", []))
        )


class ScriptEdit(BaseModel):
    id: str = Field(pattern="^[A-Za-z0-9_-]{1,100}$")
    title: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1)
    previous: float = Field(ge=0, allow_inf_nan=False)


class Pulse(BaseModel):
    platform: Literal["douyin", "video"]
    receiver: str = Field(max_length=64)
    serial: int = Field(ge=1)
    action: Literal[
        "",
        "start",
        "pause",
        "resume",
        "stop",
        "sync_settings",
        "release",
        "select_script",
        "monitor_on",
    ] = ""
    script: str = Field("", max_length=100)
    track: str = Field("", max_length=64)
    position: int = Field(0, ge=0, le=86400000)
    played: float = Field(0, ge=0, le=8640000, allow_inf_nan=False)
    finished: str = Field("", max_length=64)
    failed: str = Field("", max_length=64)
    audible: bool = False
    interrupted: bool = False


@dataclass
class Speaker:
    owner: str
    device: str
    platform: str
    seen: float
    lease: str = ""
    room: str = ""
    seq: int = 0
    billed: float = 0
    observed: float = 0
    acknowledged_audio: float = 0
    offered_reply: str = ""
    last_bill: float = 0
    serial: int = 0
    response: dict = field(default_factory=dict)
    paused: bool = False
    plan: dict = field(default_factory=dict)
    profile: dict = field(default_factory=dict)
    queue: InteractionQueue | None = None
    source: object = None
    notice: str = ""
    pending: int = 0
    text_status: str = ""
    text_event: int = 0
    lock: threading.RLock = field(default_factory=threading.RLock)


def mobile_router(core, *, sandbox=False):
    accounts, store = core.accounts, core.store
    router = APIRouter(prefix="/api/mobile")
    speakers = {}
    guard = threading.Lock()

    def read_profile(db, owner):
        raw = (
            db.execute("SELECT profile FROM accounts WHERE id=?", (owner,)).fetchone()[
                0
            ]
            or "{}"
        )
        profile = json.loads(raw)
        accounts.sync_video_binding(db, owner, profile)
        accounts.sync_douyin_binding(db, owner, profile)
        return dict(profile=profile, revision=digest(raw))

    @router.post("/scripts")
    def edit_script(request: Request, body: ScriptEdit):
        owner = accounts.require(request)["id"]
        if (
            not body.title.strip()
            or not body.text.strip()
            or len(body.text) > core.MAX_SCRIPT_CHARS
        ):
            raise HTTPException(422, "请填写标题和正文，正文过长时请拆分话术")
        # The web sync API assigns positions from the incoming array. A single edit must
        # retain the stored position and cannot overwrite another phone's newer revision.
        with accounts.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT updated FROM managed_scripts WHERE owner_id=? AND script_id=?",
                (owner, body.id),
            ).fetchone()
            if (
                (row and row["updated"] != body.previous)
                or (not row and body.previous != 0)
                or db.execute(
                    "SELECT 1 FROM managed_script_deletions WHERE owner_id=? AND script_id=?",
                    (owner, body.id),
                ).fetchone()
            ):
                raise HTTPException(409, "另一台设备已修改或删除话术，请先刷新")
            now = max(time.time() * 1000, body.previous + 1)
            if row:
                db.execute(
                    "UPDATE managed_scripts SET title=?,text=?,updated=? WHERE owner_id=? AND script_id=?",
                    (body.title, body.text, now, owner, body.id),
                )
            else:
                pos = db.execute(
                    "SELECT COALESCE(MAX(position),-1)+1 FROM managed_scripts WHERE owner_id=?",
                    (owner,),
                ).fetchone()[0]
                db.execute(
                    "INSERT INTO managed_scripts(owner_id,script_id,title,text,updated,position) VALUES(?,?,?,?,?,?)",
                    (owner, body.id, body.title, body.text, now, pos),
                )
            db.execute(
                "INSERT INTO managed_script_state(owner_id,active_script_id,updated) VALUES(?,?,?) ON CONFLICT(owner_id) DO UPDATE SET active_script_id=excluded.active_script_id,updated=excluded.updated",
                (owner, body.id, now),
            )
            return {"id": body.id, "updated": now}

    @router.get("/profile")
    def profile(request: Request):
        a = accounts.require(request)
        with accounts.db() as db:
            return {**read_profile(db, a["id"]), "sandbox": sandbox}

    @router.post("/profile")
    def patch_profile(request: Request, body: dict):
        owner = accounts.require(request)["id"]
        patch = body.get("patch")
        allowed = {
            "ttsVoiceId",
            "voice",
            "speechRate",
            "autoSpeechPauses",
            "livePlatform",
            "auxiliary",
            "scriptLoop",
            "scriptLoopMode",
            "scriptLoopIds",
            "appVolume",
            "liveSpeechMode",
        }
        if not isinstance(patch, dict) or set(patch) - allowed:
            raise HTTPException(422, "不支持的设置")
        if patch.get("livePlatform") == "wechat":
            accounts.require_video_live_permission(owner, "video")
        with accounts.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = read_profile(db, owner)
            if body.get("revision") != old["revision"]:
                raise HTTPException(409, "设置已在另一台设备修改，请刷新后重试")
            p = merge(old["profile"], patch)
            validate(p)
            accounts.sync_video_binding(db, owner, p)
            accounts.sync_douyin_binding(db, owner, p)
            try:
                raw = json.dumps(p, ensure_ascii=False, allow_nan=False)
            except (ValueError, TypeError, RecursionError):
                raise HTTPException(422, "设置数据无效")
            if len(raw) > 60000:
                raise HTTPException(413, "设置内容过长")
            db.execute("UPDATE accounts SET profile=? WHERE id=?", (raw, owner))
            return read_profile(db, owner)

    def resolve(s, script="", monitor=False):
        with accounts.db() as db:
            p = read_profile(db, s.owner)["profile"]
        if sandbox:
            p["autoSpeechPauses"] = False
        validate(p)
        p["auxiliary"] = merge(
            dict(
                welcome=dict(enabled=True, interval=30, text="欢迎{昵称}来到直播间！"),
                follow=dict(enabled=True, text="感谢{昵称}的关注！"),
                likes=dict(enabled=True, text="谢谢{昵称}的点赞！"),
                questions=dict(enabled=True, rules=[]),
            ),
            p.get("auxiliary", {}),
        )
        scripts = store.scripts_for_owners([s.owner])[0]
        selected = script or scripts["active_script_id"]
        voice = p.get("ttsVoiceId") or str(p.get("voice", "")).removeprefix("qwen-")
        if not voice or voice not in core.catalog():
            raise HTTPException(422, "请先选择可用声音")
        if not any(
            x["id"] == voice and x["published"] for x in core.managed_voice_catalog()
        ):
            raise HTTPException(422, "声音已下架")
        core.voice_consent.check_usage(core.catalog()[voice])
        if monitor:
            return p, dict(
                track="monitor",
                script="",
                title="仅互动",
                voice=voice,
                loop=False,
                speed=round(p.get("speechRate", 1) * 100),
                volume=p.get("appVolume", 100),
                pool=[dict(id="", script="", title="", speed=100, count=0)],
            )
        choices = {}
        by_id = {x["id"]: x for x in scripts["scripts"]}
        for x in store.live_preloads(
            s.owner, voice_id=voice, auto_pauses=p.get("autoSpeechPauses", True)
        ):
            key = x["script_id"]
            rows = x["manifest"].get("segments", [])
            if (
                key not in by_id
                or x["status"] != "done"
                or not rows
                or digest(by_id[key]["text"]) != x["text_sha256"]
            ):
                continue
            if any(
                not isinstance(r, dict)
                or r.get("number") != i
                or not str(r.get("file", "")).endswith(".wav")
                for i, r in enumerate(rows, 1)
            ):
                continue
            if (
                key not in choices
                or x["speed_percent"] == 100
                and choices[key]["speed"] != 100
            ):
                choices[key] = dict(
                    id=x["id"],
                    script=key,
                    title=by_id[key]["title"],
                    speed=x["speed_percent"],
                    count=len(rows),
                )
        if selected not in choices:
            raise HTTPException(409, "请先为所选声音和当前话术生成音频")
        current = choices[selected]
        pool = [current]
        if p.get("scriptLoopMode") == "random" and p.get("scriptLoop", True):
            ids = p.get("scriptLoopIds") or list(choices)
            pool += [v for k, v in choices.items() if k != selected and k in ids]
            tail = pool[1:]
            secrets.SystemRandom().shuffle(tail)
            pool[1:] = tail
        return p, dict(
            track=current["id"],
            script=selected,
            title=current["title"],
            voice=voice,
            loop=p.get("scriptLoop", True),
            speed=round(p.get("speechRate", 1) * 100),
            volume=p.get("appVolume", 100),
            pool=pool,
        )

    def events(s):
        if s.source is None:
            s.source = (
                core.video_user_store(core.DATA, s.owner)
                if s.platform == "video"
                else store
            )
        return s.source

    def charge(s, b, closing=False):
        if not s.lease:
            return
        seconds = max(0, min(20, s.acknowledged_audio - s.billed))
        wallet = accounts.heartbeat(
            s.owner, s.lease, seconds, s.seq + 1, closing, s.platform, s.device
        )
        s.seq += 1
        s.last_bill = time.time()
        s.billed = s.acknowledged_audio
        if closing:
            s.lease = ""
            s.text_status = ""
            s.queue = None
            s.plan = {}
            s.paused = False
            s.room = ""
            s.offered_reply = ""
        elif not wallet["has_unlimited"] and wallet["remaining_seconds"] <= 0:
            charge(s, b, True)
            raise HTTPException(402, "算力时长已用完")

    def execute(s, b, action, script, now, play=True):
        if action in ("stop", "release"):
            charge(s, b, True)
            s.notice = "本场已结束"
            return
        if action == "pause":
            if not s.lease:
                raise HTTPException(409, "当前没有播报")
            s.paused = True
            return
        if action in (
            "start",
            "resume",
            "select_script",
            "sync_settings",
            "monitor_on",
            "monitor_off",
        ):
            if action == "sync_settings" and not s.lease:
                return
            if action == "monitor_off":
                s.queue = None
                s.room = ""
                s.notice = "互动监听已暂停"
                return
            if action == "monitor_on" and s.lease and s.room:
                return
            if action == "resume" and s.plan.get("track") == "monitor":
                raise HTTPException(409, "请先选择主话术")
            if action == "resume":
                if not s.lease:
                    raise HTTPException(409, "当前没有播报")
                s.paused = False
                return
            monitor = (
                action == "monitor_on"
                and not s.lease
                or action == "sync_settings"
                and s.plan.get("track") == "monitor"
            )
            if action == "sync_settings":
                script = s.plan.get("script", "")
            p, plan = resolve(
                s, script or (s.plan.get("script", "") if s.lease else ""), monitor
            )
            room = accounts.room(s.owner, s.platform)
            if monitor and not room:
                raise HTTPException(409, "请先绑定直播间")
            if not s.lease:
                if action == "select_script" and not play:
                    s.plan = plan
                    return
                s.lease = accounts.start_playback(s.owner, s.platform, s.device)["id"]
                s.last_bill = now
                s.billed = s.acknowledged_audio
                s.seq = 0
                s.paused = False
            if not s.queue or room != s.room or plan["voice"] != s.plan.get("voice"):
                s.room = room
                cursor = (
                    events(s).live_events_after(-1, platform=s.platform, room_id=room)[
                        "cursor"
                    ]
                    if room
                    else 0
                )
                s.queue = InteractionQueue(cursor)
            if action == "select_script":
                s.paused = not play
            if action == "start":
                s.paused = False
            if monitor:
                s.paused = True
            if (
                action == "sync_settings"
                and s.queue
                and p.get("auxiliary") != s.profile.get("auxiliary")
            ):
                s.queue.items.clear()
            s.profile = p
            s.plan = plan
            s.notice = ""

    async def submit_text(s, lease, room, item, cookie):
        # Reuse existing owner, room, event freshness and answer checks in the same ASGI app.
        # No automatic retry on uncertain delivery and never call an external listener from the lab.
        if sandbox:
            return
        if (
            s.lease != lease
            or s.room != room
            or time.time() > item["until"]
            or accounts.room(s.owner, s.platform) != room
        ):
            return
        route = "douyin-anchor" if s.platform == "douyin" else "video"
        answer = (
            item["text"]
            if s.platform == "douyin"
            else item["text"].partition("，你好，")[2] or item["text"]
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=core.app),
                base_url="http://localhost",
                cookies={"anchor_account": cookie},
            ) as client:
                r = await client.post(
                    "/api/account/" + route + "/reply",
                    json={"event_id": item["id"], "answer": answer},
                )
                status = r.json().get("status") if r.status_code == 200 else ""
        except Exception:
            status = ""
        if s.lease == lease and s.text_event == item["id"]:
            s.text_status = {
                "submitted": "主播文字已提交，待平台确认",
                "duplicate": "该评论已处理",
            }.get(status, "文字发送未确认，请检查主播后台")

    def interaction(s, b, now, tasks, cookie):
        q = s.queue
        if not q or not s.room:
            return None
        if accounts.room(s.owner, s.platform) != s.room:
            s.room = ""
            s.queue = None
            s.notice = "房间已变化，互动已暂停"
            return None
        if q.active and q.active.get("job") in (b.finished, b.failed):
            success = b.finished == q.active["job"]
            q.finish(now, success)
            s.notice = "互动已播完" if success else "互动播放失败"
        batch = events(s).live_events_after(
            q.cursor, platform=s.platform, room_id=s.room
        )
        q.receive(batch, s.profile, now)
        item = q.take(s.profile, now)
        if item:
            questions = s.profile.get("auxiliary", {}).get("questions", {})
            if item["kind"] == "comment" and questions.get("mobileTextReply") is True:
                s.text_event = item["id"]
                if sandbox:
                    s.text_status = "本地联调未发送文字"
                elif (
                    s.platform == "douyin"
                    and questions.get("douyinAnchorRoom") != s.room
                ):
                    s.text_status = "请先扫码核验主播账号"
                else:
                    s.text_status = "正在提交主播文字"
                    tasks.add_task(submit_text, s, s.lease, s.room, item.copy(), cookie)
            try:
                task = core.create_live_reply(
                    core.LiveReplyCreate(text=item["text"], voice_id=s.plan["voice"])
                )
                item.update(job=task["id"], segments=task["segments"], created=now)
            except (ValueError, HTTPException) as exc:
                q.finish(now, False)
                s.notice = getattr(exc, "detail", "互动合成失败")
                return None
        a = q.active
        if not a:
            return None
        job = store.get(a["job"])
        if (
            not job
            or job["status"] in ("cancelled", "failed")
            or now - a["created"] > 120
        ):
            q.finish(now, False)
            s.notice = "互动生成失败或已过期"
            return None
        if job["status"] == "done":
            return dict(
                id=a["job"], kind=a["kind"], voice=s.plan["voice"], count=a["segments"]
            )
        return None

    def ack(db, rid, cmd, status, message):
        db.execute(
            "UPDATE remote_commands SET status=?,message=? WHERE id=? AND receiver_id=? AND status IN ('received','pending')",
            (status, message, cmd, rid),
        )

    @router.post("/pulse")
    def pulse(request: Request, b: Pulse, tasks: BackgroundTasks):
        a = accounts.require(request)
        owner = a["id"]
        device = a["_device_id"]
        now = time.time()
        accounts.require_video_live_permission(owner, b.platform)
        key = digest(request.headers.get("x-receiver-key", ""))
        with accounts.db() as db:
            row = db.execute(
                "SELECT * FROM remote_receivers WHERE id=? AND account_id=? AND platform=? AND device_id=?",
                (b.receiver, owner, b.platform, device),
            ).fetchone()
        if not row or not secrets.compare_digest(row["secret"], key):
            raise HTTPException(409, "发声端已更换，请重新连接")
        with guard:
            for rid, x in list(speakers.items()):
                if now - x.seen > 90:
                    speakers.pop(rid, None)
            s = speakers.setdefault(b.receiver, Speaker(owner, device, b.platform, now))
        with s.lock:
            if now - s.seen >= 20 or now - row["updated"] >= 20:
                raise HTTPException(409, "已失联，请重新启用发声端")
            if b.serial == s.serial:
                return s.response
            if b.serial != s.serial + 1:
                raise HTTPException(409, "发声会话已失效")
            # Only accrue playback for a reply actually offered by this session. Bound reported
            # progress by wall time between pulses and ignore replayed cumulative samples.
            if b.played < s.observed:
                raise HTTPException(409, "播报计时序号已失效，请重新连接")
            if s.lease and s.offered_reply:
                s.acknowledged_audio += min(
                    b.played - s.observed, max(0, now - s.seen) + 0.25
                )
            s.observed = b.played
            s.seen = now
            if s.lease:
                with accounts.db() as db:
                    alive = db.execute(
                        "SELECT 1 FROM account_playback WHERE id=? AND account_id=? AND device_id=? AND platform=? AND closed=0 AND updated>?",
                        (s.lease, owner, device, s.platform, now - 25),
                    ).fetchone()
                if not alive:
                    raise HTTPException(409, "播报已结束，请重新连接")
                if now - s.last_bill >= 5:
                    charge(s, b)
            command = None
            with accounts.db() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "UPDATE remote_commands SET status='expired' WHERE receiver_id=? AND expires<=? AND status IN ('pending','received')",
                    (b.receiver, now),
                )
                if s.pending:
                    if b.track == s.plan.get("track") and b.audible and b.position > 0:
                        ack(db, b.receiver, s.pending, "done", "播放进度已更新")
                        s.pending = 0
                    elif not db.execute(
                        "SELECT 1 FROM remote_commands WHERE id=? AND status='received'",
                        (s.pending,),
                    ).fetchone():
                        s.pending = 0
                command = db.execute(
                    "SELECT * FROM remote_commands WHERE receiver_id=? AND status='pending' AND (action IN ('stop','pause') OR ?=0) ORDER BY (action='stop') DESC,id LIMIT 1",
                    (b.receiver, s.pending),
                ).fetchone()
                if command and (
                    not b.action
                    or command["action"] == "stop"
                    and b.action != "release"
                ):
                    ack(db, b.receiver, command["id"], "received", "执行中")
                else:
                    command = None
            action = command["action"] if command else b.action
            payload = (
                json.loads(command["payload"]) if command else {"script_id": b.script}
            )
            error = ""
            if action in ("stop", "release", "pause"):
                with accounts.db() as db:
                    if s.pending:
                        ack(db, b.receiver, s.pending, "expired", "已被新操作取消")
                        s.pending = 0
                    if action in ("stop", "release"):
                        db.execute(
                            "UPDATE remote_commands SET status='expired' WHERE receiver_id=? AND status='pending'",
                            (b.receiver,),
                        )
            if action:
                try:
                    execute(
                        s,
                        b,
                        action,
                        payload.get("script_id", ""),
                        now,
                        payload.get("play", True),
                    )
                except (ValueError, HTTPException) as exc:
                    error = getattr(exc, "detail", str(exc))
                    s.notice = error
                if command:
                    if (
                        not error
                        and s.lease
                        and action in ("start", "resume", "select_script")
                        and not s.paused
                    ):
                        s.pending = command["id"]
                    else:
                        with accounts.db() as db:
                            ack(
                                db,
                                b.receiver,
                                command["id"],
                                "failed" if error else "done",
                                error or "已执行",
                            )
            reply = (
                interaction(s, b, now, tasks, request.cookies.get("anchor_account", ""))
                if s.lease
                else None
            )
            s.offered_reply = reply["id"] if reply else ""
            status = (
                "idle"
                if not s.lease
                else "monitor"
                if s.plan.get("track") == "monitor"
                else "paused"
                if s.paused
                else "playing"
                if b.track == s.plan.get("track") and b.audible
                else "preparing"
            )
            state = dict(
                status=status,
                script_id=s.plan.get("script", ""),
                script_title=s.plan.get("title", ""),
                cursor=b.position,
                monitor=bool(s.lease and s.room),
                message=s.notice,
                speed=s.plan.get("speed", 100),
                volume=s.plan.get("volume", 100),
                audio_ready=b.audible,
                text_status=s.text_status,
                interrupted=b.interrupted,
                interaction_state="received" if reply else "waiting",
            )
            with accounts.db() as db:
                if b.action == "release":
                    db.execute("DELETE FROM remote_receivers WHERE id=?", (b.receiver,))
                elif not db.execute(
                    "UPDATE remote_receivers SET updated=?,state=? WHERE id=?",
                    (now, json.dumps(state, ensure_ascii=False), b.receiver),
                ).rowcount:
                    raise HTTPException(409, "发声设备已经变更")
            s.serial = b.serial
            s.response = dict(
                serial=b.serial,
                lease=s.lease,
                plan=s.plan if s.lease else None,
                paused=s.paused,
                reply=reply,
                state=state,
                error=error,
            )
            return s.response

    return router
