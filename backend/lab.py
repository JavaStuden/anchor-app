"""Loopback-only integration lab. Uses the project's real DB code, never its data or credentials."""

import mimetypes

mimetypes.add_type("application/javascript", ".js")
import json, os, secrets, sys, threading, time, uuid
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / ".local"
if BASE.resolve() != BASE:
    raise RuntimeError("Unexpected lab root")
DB = BASE / (
    "test-" + uuid.uuid4().hex
    if "pytest" in sys.modules or os.getenv("ANCHOR_LAB_FRESH") == "1"
    else "lab-v1"
)
if DB.resolve() != DB:
    raise RuntimeError("Unexpected lab path")
for name in tuple(os.environ):
    if name.startswith(("TTS_", "VIDEO_", "DOUYIN_", "QWEN_")):
        os.environ.pop(name)
os.environ.update(
    TTS_DATA_DIR=str(DB), TTS_PASSWORD=secrets.token_urlsafe(48), TTS_DEVICE="cpu"
)
sys.path.insert(0, str(ROOT.parent / "qwen3-tts-server"))
from app import main as core
from app.access import account_owner
from .mobile import mobile_router

if core.store.path.resolve() != DB / "jobs.sqlite3":
    raise RuntimeError("Lab isolation failed")
app = core.app
from .hotpath import install

pool = None if os.environ.get("ANCHOR_PROBE_BASELINE") == "1" else install(core)
accounts = core.accounts
store = core.store
app.include_router(mobile_router(core, sandbox=True))
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)
core.capacity = lambda: dict(
    model_ready=False,
    gpu_error="",
    device="local-speech",
    free_disk_gb=20,
    memory_gb=16,
)


# Keep GPU and third-party browser integrations entirely outside the local runtime.
@app.middleware("http")
async def isolate(request, call_next):
    p = request.url.path
    if p.startswith("/api/"):
        allowed = (
            "/api/account/remote/",
            "/api/account/playback/",
            "/api/mobile/",
            "/api/lab/",
            "/api/scripts/",
            "/api/live-preloads/",
            "/api/live-preload-batches/",
            "/api/jobs/",
            "/api/public/voices/",
        )
        fixed = {
            "/api/account/" + s
            for s in (
                "me",
                "login",
                "logout",
                "session",
                "wallet",
                "redeem",
                "register",
                "profile",
            )
        }
        fixed.update(
            (
                "/api/config",
                "/api/scripts",
                "/api/voice-consent",
                "/api/live-events/douyin/bind",
                "/api/live-preloads",
                "/api/live-preload-batches",
                "/api/public/voices",
                "/api/client-events",
            )
        )
        if not p.startswith(allowed) and p not in fixed:
            return JSONResponse(
                {"detail": "本地隔离环境未开启平台授权、真实克隆或外部接口"}, 403
            )
    if p.startswith(("/anchor", "/static", "/docs", "/redoc", "/openapi")):
        return JSONResponse({}, 404)
    return await call_next(request)


def local_reply(body):
    key = store.create(
        {
            "kind": "interaction",
            "voices": [body.voice_id],
            "segments": [body.text],
            "text": body.text,
            "_priority": 10,
        }
    )
    return dict(id=key, segments=1, status="queued")


core.create_live_reply = local_reply


# Only the sandbox uses Windows SAPI. Input is plain text, never SSML or a filename.
def run_speech(row):
    import pythoncom, win32com.client

    pythoncom.CoInitialize()
    try:
        payload = json.loads(row["payload"])
        key = row["id"]
        folder = DB / key
        folder.mkdir(exist_ok=True)
        (folder / "request.json").write_text(row["payload"], encoding="utf-8")
        synth = win32com.client.Dispatch("SAPI.SpVoice")
        voices = synth.GetVoices("Language=804")
        if voices.Count:
            synth.Voice = voices.Item(0)
        started = time.time()
        for n, text in enumerate(payload["segments"], 1):
            if store.get(key)["status"] == "cancelled":
                return
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            stream.Format.Type = 26
            stream.Open(
                str(folder / f"part-{payload['voices'][0]}-{n:03}.wav"), 3, False
            )
            try:
                synth.AudioOutputStream = stream
                synth.Speak(text, 16)
            finally:
                stream.Close()
            core.atomic_json(
                folder / "progress.json", dict(done=n, total=len(payload["segments"]))
            )
        if payload.get("preload_id"):
            store.finalize_live_preloads(key, folder, "done")
            accounts.settle_generation_usage(
                row["owner_id"],
                key,
                row["created"],
                {"synthesis_spans": [[started, time.time()]]},
            )
        store.state(key, "done")
    finally:
        pythoncom.CoUninitialize()


def worker(stop):
    while not stop.wait(0.1):
        row = store.claim()
        if not row:
            continue
        try:
            run_speech(row)
        except Exception as exc:
            store.state(row["id"], "failed", "本地语音引擎异常 " + type(exc).__name__)
            import traceback

            traceback.print_exc()


def seed():
    with accounts.db() as db:
        if db.execute("SELECT 1 FROM accounts WHERE username='studio'").fetchone():
            return
    owner = accounts.create_account("studio", "体验直播间", "studio-demo-01")
    card = accounts.issue(owner, None, None, 1, "trial_3h")[0]
    accounts.redeem(owner, card["code"])
    accounts.bind_room(owner, "douyin", "10086")
    with accounts.db() as db:
        db.execute(
            "INSERT OR IGNORE INTO reusable_account_codes VALUES(?,?,?,?,?)",
            ("LAB-ONE-HOUR", 1, 7, time.time(), 0),
        )
        p = dict(
            ttsVoiceId="video",
            livePlatform="douyin",
            liveSpeechMode="preloaded",
            autoSpeechPauses=False,
            scriptLoop=True,
            scriptLoopMode="single",
            speechRate=1,
            appVolume=65,
            auxiliary=dict(
                welcome=dict(enabled=True, interval=30, text="欢迎{昵称}来到直播间！"),
                follow=dict(enabled=True, text="谢谢{昵称}的关注！"),
                likes=dict(enabled=True, text="谢谢{昵称}的点赞！"),
                questions=dict(
                    enabled=True,
                    rules=[
                        dict(
                            keywords="多少钱，价格",
                            answerDraft="今天的价格请看下方商品详情。",
                        )
                    ],
                ),
            ),
        )
        db.execute(
            "UPDATE accounts SET profile=? WHERE id=?",
            (json.dumps(p, ensure_ascii=False), owner),
        )
    scripts = [
        dict(
            id="demo1",
            title="春日茶会 · 开场",
            text="欢迎来到今天的茶会。今天我们来聊聊怎么泡出一杯香气清爽的绿茶。先用温水洗杯，再放入一小撮茶叶。等热水稍稍放凉，沿着杯壁缓缓注入。看着叶片慢慢舒展，闻一闻杯中的清香。大家平时更喜欢清淡一点，还是浓一点的茶呢？欢迎在评论区说一说。",
            updated=time.time() * 1000,
        ),
        dict(
            id="demo2",
            title="茶具介绍",
            text="接下来为大家介绍这只透明玻璃杯。杯口圆润，握在手里很轻巧，透过杯壁可以清楚看到茶叶在水中慢慢舒展。",
            updated=time.time() * 1000,
        ),
    ]
    store.sync_scripts(
        [
            dict(
                owner_id=owner,
                active_script_id="demo1",
                active_updated=time.time() * 1000,
                scripts=scripts,
            )
        ]
    )
    token = account_owner.set(owner)
    try:
        import hashlib

        for s in scripts:
            store.create(
                dict(
                    kind="tts",
                    voices=["video"],
                    text=s["text"],
                    segments=core.split_text(s["text"], 40, 60),
                    preload_id=uuid.uuid4().hex,
                    preload_owner=owner,
                    preload_script_id=s["id"],
                    preload_auto_pauses=False,
                    preload_speed_percent=100,
                    preload_text_sha256=hashlib.sha256(s["text"].encode()).hexdigest(),
                )
            )
    finally:
        account_owner.reset(token)


@app.post("/api/lab/event")
def event(request: Request, body: dict):
    a = accounts.require(request)
    kind = body["kind"]
    room = accounts.room(a["id"], "douyin")
    if not room or kind not in ("comment", "enter", "like", "follow"):
        raise HTTPException(422, "请先绑定测试直播间")
    key = uuid.uuid4().hex
    return {
        "id": store.add_live_event(
            key,
            kind,
            "小林",
            str(body.get("text", "多少钱"))[:120],
            time.time(),
            "douyin",
            room,
            False,
            key,
        )
    }


@asynccontextmanager
async def lifespan(_):
    store.recover()
    seed()
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(3)
        if pool:
            pool.close()


app.router.lifespan_context = lifespan
# Serve compiled H5 assets from the same origin, including the account HttpOnly cookie.
app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != "/"]
app.mount(
    "/", StaticFiles(directory=str(ROOT / "dist/build/h5"), html=True, check_dir=False)
)
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)
