"""Local scheduling probe. In-process ASGI, isolated lab DB, no external connections or audio generation."""

import asyncio, json, os, statistics, sys, time
from pathlib import Path
import httpx
from fastapi import Response, Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["ANCHOR_LAB_FRESH"] = "1"
if "--baseline" in sys.argv:
    os.environ["ANCHOR_PROBE_BASELINE"] = "1"
from backend.lab import DB, app, accounts, pool

assert DB.name.startswith("test-")


async def measure(n, seconds=14):
    clients = []

    def session(owner):
        req = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/",
                "headers": [],
                "query_string": b"",
            }
        )
        token = accounts.login_session(owner, Response(), req)["remember_token"]
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            cookies={"anchor_account": token},
        )

    for i in range(n):
        owner = accounts.create_account(
            f"probe-{n}-{i}", "本机并发测试", "probe-only-123"
        )
        card = accounts.issue(owner, None, None, 1, "trial_3h")[0]
        accounts.redeem(owner, card["code"])
        accounts.bind_room(owner, "douyin", f"800{n}{i}")
        with accounts.db() as db:
            db.execute(
                "UPDATE accounts SET profile=? WHERE id=?",
                (json.dumps({"ttsVoiceId": "video", "livePlatform": "douyin"}), owner),
            )
        clients.append((session(owner), session(owner)))
    metrics = {"pulse": [], "status": []}
    errors = []
    start = time.perf_counter()

    async def pair(i, a, b):
        await asyncio.sleep(0.75 * i / n)
        d = (
            await a.post("/api/account/remote/receiver", json={"platform": "douyin"})
        ).json()
        r = await b.post(
            "/api/account/remote/pair", json={"platform": "douyin", "code": d["code"]}
        )
        r.raise_for_status()
        packet = {
            "platform": "douyin",
            "receiver": d["id"],
            "serial": 1,
            "action": "monitor_on",
        }
        head = {"X-Receiver-Key": d["key"]}
        begin = time.perf_counter()
        step = 0
        while time.perf_counter() - begin < seconds:
            t = time.perf_counter()
            r = await a.post("/api/mobile/pulse", json=packet, headers=head)
            elapsed = time.perf_counter() - t
            if r.status_code != 200 or not r.json().get("lease"):
                errors.append(r.status_code)
                break
            if step >= 2:
                metrics["pulse"].append(elapsed * 1000)
            if step % 2 == 0:
                t = time.perf_counter()
                status = await b.get("/api/account/remote/status?platform=douyin")
                elapsed = time.perf_counter() - t
                if step >= 2:
                    metrics["status"].append(elapsed * 1000)
                if status.status_code != 200:
                    errors.append(status.status_code)
            step += 1
            packet.update(serial=step + 1, action="")
            await asyncio.sleep(max(0, begin + 0.75 * step - time.perf_counter()))
        packet["action"] = "release"
        await a.post("/api/mobile/pulse", json=packet, headers=head)
        await a.aclose()
        await b.aclose()

    await asyncio.gather(
        *(pair(i, *pairClients) for i, pairClients in enumerate(clients))
    )
    print(f"{n} pairs, {time.perf_counter() - start:.1f}s, {len(errors)} errors")
    for label, samples in metrics.items():
        if samples:
            print(
                label,
                len(samples),
                "p50/p95/max (ms)",
                *[
                    round(v, 1)
                    for v in [
                        statistics.median(samples),
                        sorted(samples)[int(len(samples) * 0.95)],
                        max(samples),
                    ]
                ],
            )
    assert not errors


async def main():
    import sqlite3

    # Never change the journal mode outside this run's newly created private DB.
    assert DB.name.startswith("test-") and DB.parent.name == ".local"
    db = sqlite3.connect(DB / "jobs.sqlite3", isolation_level=None)
    try:
        if "--wal" in sys.argv:
            db.execute("PRAGMA journal_mode=WAL")
        print("journal", db.execute("PRAGMA journal_mode").fetchone()[0])
        for n in (5, 20):
            await measure(n)
    finally:
        if pool:
            pool.close()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
