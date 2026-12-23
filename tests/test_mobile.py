from backend.lab import app, seed, accounts, store, run_speech, DB
from backend.rules import InteractionQueue
from fastapi.testclient import TestClient
import time, uuid, pytest


@pytest.fixture(scope="module", autouse=True)
def setup_lab():
    assert DB.parent.name == ".local" and DB.name.startswith("test-")
    seed()
    while row := store.claim():
        run_speech(row)


@pytest.fixture(scope="module")
def devices():
    clients = []
    for n in range(2):
        c = TestClient(app)
        assert (
            c.post(
                "/api/account/login",
                json={"username": "studio", "password": "studio-demo-01"},
            ).status_code
            == 200
        )
        clients.append(c)
    return clients


def post(c, path, body, expected=200, **kw):
    result = c.post("/api/" + path, json=body, **kw)
    assert result.status_code == expected, result.text
    return result.json()


def test_identity_and_permissions(devices):
    a, _ = devices
    assert TestClient(app).get("/api/mobile/profile").status_code == 401
    assert a.get("/api/admin/accounts").status_code == 403
    post(a, "account/remote/receiver", dict(platform="video"), 403)
    post(a, "scripts/sync", dict(profiles=[dict(owner_id="not-mine", scripts=[])]), 403)
    assert a.get("/api/account/video/status").status_code == 403


def test_profile_conflict_and_validation(devices):
    a, b = devices
    r = a.get("/api/mobile/profile").json()

    def save(c, v, code):
        return post(c, "mobile/profile", dict(revision=r["revision"], patch=v), code)

    for v in [
        {"appVolume": -1},
        {"speechRate": "1"},
        {"auxiliary": {"questions": {"rules": [None]}}},
        {"scriptLoop": 1},
        {"livePlatform": "unbound"},
        {"wallet": 999},
    ]:
        save(a, v, 422)
    latest = save(a, {"appVolume": 55}, 200)
    assert latest["profile"]["auxiliary"] == r["profile"]["auxiliary"]
    save(b, {"appVolume": 20}, 409)
    post(
        a, "mobile/profile", dict(revision=latest["revision"], patch={"appVolume": 65})
    )


def test_wallet_redeem_once(devices):
    a, b = devices
    before = a.get("/api/account/wallet").json()["remaining_seconds"]
    code = dict(code="lab-one-hour")
    post(a, "account/redeem", code)
    post(b, "account/redeem", code, 409)
    assert b.get("/api/account/wallet").json()["remaining_seconds"] == pytest.approx(
        before + 3600, abs=0.01
    )


def test_script_generation_and_isolation(devices):
    a, b = devices
    owner = a.get("/api/account/me").json()["account"]["id"]
    now = time.time() * 1000
    x = dict(
        id="dbtest", title="测试话术", text="新建一段独立的茶会话术。", updated=now
    )

    def sync():
        post(a, "scripts/sync", dict(profiles=[dict(owner_id=owner, scripts=[x])]))

    sync()
    batch = post(
        b,
        "live-preload-batches",
        dict(
            script_ids=["dbtest"],
            voice_id="video",
            speed_percent=100,
            shared_audio=True,
            auto_pauses=False,
            spread_minutes=0,
        ),
        202,
    )
    run_speech(store.claim())
    assert a.get("/api/live-preload-batches/" + batch["id"]).json()["done"] == 1

    def audio():
        return next(
            r
            for r in a.get("/api/live-preloads").json()["preloads"]
            if r["script_id"] == "dbtest"
        )

    assert audio()["current_text"]
    url = "/api/live-preloads/" + audio()["id"] + "/segments/1"
    assert b.get(url).content[:4] == b"RIFF"
    other = TestClient(app)
    post(
        other,
        "account/register",
        dict(username="outsider", name="测试账号", password="other-password"),
    )
    assert other.get(url).status_code in (403, 404)
    assert other.get("/api/live-preload-batches/" + batch["id"]).status_code == 404
    post(other, "account/remote/pair", dict(code="123456", platform="douyin"), 409)
    x.update(text="内容发生变化。", updated=now + 600)
    sync()
    assert not audio()["current_text"]
    assert a.delete("/api/scripts/" + owner + "/dbtest").status_code == 200


def test_speaker_controller_flow(devices):
    a, b = devices
    platform = dict(platform="douyin")
    d = post(a, "account/remote/receiver", platform)
    pair = {**platform, "code": d["code"]}
    rid = d["id"]
    post(a, "account/remote/pair", pair, 409)
    post(b, "account/remote/pair", pair)
    post(b, "account/remote/receiver", platform, 409)

    def pulse(n, code=200, key=d["key"], client=a, **data):
        return post(
            client,
            "mobile/pulse",
            {**platform, "receiver": rid, "serial": n, **data},
            code,
            headers={"X-Receiver-Key": key},
        )

    def cmd(action, request_id=None):
        return post(
            b,
            "account/remote/command",
            {
                **pair,
                "action": action,
                "receiver_id": rid,
                "request_id": request_id or uuid.uuid4().hex,
                "payload": {"script_id": "demo1", "play": True},
            },
        )

    pulse(1, 409, key="bad")
    pulse(1, 409, client=b)
    pulse(1)
    pulse(3, 409)
    post(b, "lab/event", {"kind": "enter"})
    key = uuid.uuid4().hex
    assert cmd("select_script", key) == cmd("select_script", key)
    r = pulse(2)
    assert r == pulse(2) and r["lease"] and not r["reply"]
    track = r["plan"]["track"]
    cmd("pause")
    assert pulse(3)["paused"]
    cmd("resume")
    assert not pulse(4)["paused"]
    pulse(5, track=track, audible=True, position=200)
    assert (
        b.get("/api/account/remote/status?platform=douyin").json()["last_command"][
            "status"
        ]
        == "done"
    )
    post(b, "lab/event", dict(kind="comment", text="多少钱"))
    pulse(6)
    job = store.claim()
    assert job is not None
    run_speech(job)
    reply = pulse(7)["reply"]
    assert reply["kind"] == "comment"
    assert (
        a.get(f"/api/jobs/{reply['id']}/segments/{reply['voice']}/1").content[:4]
        == b"RIFF"
    )
    assert not pulse(8, finished=reply["id"], played=0.05)["reply"]
    cmd("stop")
    end = pulse(9, played=0.05)
    assert not end["plan"] and not end["lease"]
    assert pulse(9, played=0.05) == end
    with accounts.db() as db:
        row = db.execute(
            "SELECT * FROM account_playback WHERE id=?", (r["lease"],)
        ).fetchone()
        assert row["closed"] and 0 < row["charged"] <= 0.051
    listen = pulse(10, action="monitor_on", played=0.05)
    assert listen["state"]["status"] == "monitor" and listen["state"]["monitor"]
    post(b, "lab/event", {"kind": "like"})
    pulse(11, played=0.05)
    run_speech(store.claim())
    assert pulse(12, played=0.05)["reply"]["kind"] == "like"
    pulse(13, action="release", played=0.05)
    pulse(14, 409)


def test_revoked_lease_and_no_charge_for_main(devices):
    a, _ = devices
    d = post(a, "account/remote/receiver", dict(platform="douyin"))
    headers = {"X-Receiver-Key": d["key"]}
    data = dict(receiver=d["id"], platform="douyin")

    def tick(n, action, code=200):
        return post(
            a,
            "mobile/pulse",
            {
                **data,
                "serial": n,
                "script": "demo1",
                "action": action,
                "played": 10 if n >= 3 else 0,
            },
            code,
            headers=headers,
        )

    r = tick(1, "start")
    post(
        a,
        "mobile/pulse",
        {**data, "serial": 2, "action": "stop", "played": 10},
        headers=headers,
    )
    with accounts.db() as db:
        assert (
            db.execute(
                "SELECT charged FROM account_playback WHERE id=?", (r["lease"],)
            ).fetchone()[0]
            == 0
        )
    r = tick(3, "start")
    with accounts.db() as db:
        db.execute("UPDATE account_playback SET closed=1 WHERE id=?", (r["lease"],))
    tick(4, "", 409)
    with accounts.db() as db:
        db.execute("DELETE FROM remote_receivers WHERE id=?", (d["id"],))


def test_interaction_priority_expiry_and_cooldown():
    p = {
        "auxiliary": {
            "welcome": {"enabled": True, "interval": 30, "text": "欢迎{昵称}"},
            "questions": {
                "enabled": True,
                "rules": [{"keywords": "价格", "answerDraft": "请看商品详情"}],
            },
        }
    }
    q = InteractionQueue(0)

    def event(i, k="enter", **kw):
        return dict(
            id=i,
            received=100,
            event_type=k,
            nickname="小林" + str(i),
            viewer_key=str(i),
            content="价格",
            **kw,
        )

    q.receive(
        dict(
            events=[event(1), event(2, "comment"), event(3), event(4, is_self=True)],
            cursor=4,
        ),
        p,
        100,
    )
    assert q.take(p, 100)["kind"] == "comment"
    q.finish(101, True)
    assert q.take(p, 101)["id"] == 1
    q.finish(108, True)
    assert q.take(p, 137) is None
    assert q.take(p, 138)["id"] == 3
    q.finish(139, True)
    q.receive(dict(events=[event(5)], cursor=5), p, 180)
    assert not q.items


def test_atomic_script_edit(devices):
    a, b = devices
    draft = dict(id="revision-test", title="同名", text="测试初稿", previous=0)
    created = post(a, "mobile/scripts", draft)
    post(b, "mobile/scripts", draft, 409)
    draft.update(previous=created["updated"], text="已更新")
    post(a, "mobile/scripts", draft)
    post(b, "mobile/scripts", draft, 409)
    assert (
        next(
            x
            for x in b.get("/api/scripts").json()["profiles"][0]["scripts"]
            if x["id"] == draft["id"]
        )["text"]
        == "已更新"
    )


def test_welcome_dedup_and_question_priority():
    q = InteractionQueue(0)
    p = {
        "auxiliary": {
            "welcome": {
                "enabled": True,
                "interval": 30,
                "text": "欢迎{昵称}，{昵称}好",
            },
            "follow": {"enabled": True, "text": "感谢{昵称}"},
            "questions": {
                "enabled": True,
                "rules": [{"keywords": "多少钱", "answers": ["欢迎查看价格"]}],
            },
        }
    }

    def event(i, kind="enter"):
        return dict(
            id=i,
            received=50,
            event_type=kind,
            nickname="a🍵小明",
            viewer_key=str(i),
            content="多少",
        )

    q.receive(dict(events=[event(1), event(2)], cursor=2), p, 50)
    assert len(q.items) == 1
    assert q.take(p, 50)["text"] == "欢迎a小明，a小明好"
    q.finish(51, True)
    q.receive(
        dict(events=[event(3, "follow"), event(4, "comment"), event(5)], cursor=5),
        p,
        52,
    )
    assert q.take(p, 52)["kind"] == "comment"
    q.finish(53, True)
    assert q.take(p, 53)["kind"] == "follow"
    q.finish(54, True)
    assert not q.items


def test_timeout_wrong_platform_and_duplicate_start(devices):
    a, b = devices
    d = post(a, "account/remote/receiver", dict(platform="douyin"))
    headers = {"X-Receiver-Key": d["key"]}
    packet = dict(
        platform="douyin", receiver=d["id"], serial=1, action="start", script="demo1"
    )
    r = post(a, "mobile/pulse", packet, headers=headers)
    assert post(a, "mobile/pulse", packet, headers=headers) == r
    post(b, "account/playback/start", dict(platform="douyin"), 409)
    post(a, "mobile/pulse", {**packet, "platform": "video"}, 403, headers=headers)
    with accounts.db() as db:
        db.execute(
            "UPDATE remote_receivers SET updated=? WHERE id=?",
            (time.time() - 21, d["id"]),
        )
    post(a, "mobile/pulse", {**packet, "serial": 2}, 409, headers=headers)
    with accounts.db() as db:
        db.execute("UPDATE account_playback SET closed=1 WHERE id=?", (r["lease"],))
        db.execute("DELETE FROM remote_receivers WHERE id=?", (d["id"],))


def test_cancel_queued_batch_without_debit(devices):
    a, b = devices
    before = a.get("/api/account/wallet").json()["remaining_seconds"]
    batch = post(
        a,
        "live-preload-batches",
        dict(
            script_ids=["demo1"],
            voice_id="17",
            speed_percent=100,
            shared_audio=True,
            auto_pauses=False,
            spread_minutes=0,
        ),
        202,
    )
    assert batch["cancel_available"]
    cancelled = post(b, "live-preload-batches/" + batch["id"] + "/cancel", {})
    assert cancelled["cancelled"] == 1 and store.claim() is None
    assert b.get("/api/account/wallet").json()["remaining_seconds"] == before


def test_revocation_not_cached_across_requests():
    c = TestClient(app)
    post(
        c,
        "account/register",
        dict(username="cachetest", name="验证退出登录", password="test-pass-1234"),
    )
    d = post(c, "account/remote/receiver", dict(platform="douyin"))
    original = c.cookies.get("anchor_account")
    data = dict(platform="douyin", receiver=d["id"], serial=1)
    headers = {"X-Receiver-Key": d["key"]}
    post(c, "mobile/pulse", data, headers=headers)
    assert c.get("/api/account/remote/status?platform=douyin").status_code == 200
    post(c, "account/logout", {})
    c.cookies.set("anchor_account", original)
    post(c, "mobile/pulse", {**data, "serial": 2}, 401, headers=headers)
    assert c.get("/api/account/remote/status?platform=douyin").status_code == 401


def test_pool_rolls_back_failed_writes():
    from backend.hotpath import Connections

    p = Connections(store.path, limit=1)
    try:
        with pytest.raises(RuntimeError):
            with p.checkout() as db:
                db.execute(
                    "UPDATE accounts SET name='不应被写入' WHERE username='studio'"
                )
                raise RuntimeError("rollback")
        with p.checkout() as db:
            assert (
                db.execute(
                    "SELECT name FROM accounts WHERE username='studio'"
                ).fetchone()[0]
                == "体验直播间"
            )
    finally:
        p.close()
