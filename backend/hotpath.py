"""Opt-in per-process SQLite connection reuse on the two high-frequency read paths.

An exclusive checkout lasts through commit/rollback. No identity, SQL result or
transaction is cached between requests. Other API paths retain their old code.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from queue import Empty, Full, LifoQueue
import sqlite3

hot = ContextVar("mobile_request", default=False)


class RequestScope:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        use = scope["type"] == "http" and (scope.get("method"), scope.get("path")) in {
            ("POST", "/api/mobile/pulse"),
            ("GET", "/api/account/remote/status"),
        }
        token = hot.set(use)
        try:
            await self.app(scope, receive, send)
        finally:
            hot.reset(token)


class Connections:
    def __init__(self, path, limit=8):
        self.path = path
        self.free = LifoQueue(maxsize=limit)
        self.closed = False

    @contextmanager
    def checkout(self):
        try:
            db = self.free.get_nowait()
        except Empty:
            db = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
            db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        except BaseException:
            db.close()
            raise
        else:
            if self.closed or db.in_transaction:
                db.close()
                return
            try:
                self.free.put_nowait(db)
            except Full:
                db.close()

    def close(self):
        self.closed = True
        while True:
            try:
                self.free.get_nowait().close()
            except Empty:
                return


def install(core):
    if getattr(core.app.state, "mobile_pool", None):
        raise RuntimeError("mobile pool already installed")
    if core.accounts.path.resolve() != core.store.path.resolve():
        raise RuntimeError("Two distinct DB paths")
    pool = Connections(core.store.path)
    core.app.state.mobile_pool = pool
    core.app.add_middleware(RequestScope)

    def choose(original):
        def connection():
            return pool.checkout() if hot.get() and not pool.closed else original()

        return connection

    core.accounts.db = choose(core.accounts.db)
    core.store.connect = choose(core.store.connect)
    # The existing account guard and endpoint both ask for the same cookie within one HTTP request.
    # Share a successful result only in this ASGI scope. New requests always consult account_sessions.
    session = core.accounts.session

    def checked(request):
        if not hot.get():
            return session(request)
        key = "anchor.mobile.checked"
        if key not in request.scope:
            request.scope[key] = session(request)
        return request.scope[key]

    core.accounts.session = checked
    return pool
