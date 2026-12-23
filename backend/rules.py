"""One interaction scheduler per active speaker. No platform or UI dependencies."""

from dataclasses import dataclass, field
import re
from app.account_douyin_browser import _matching_answers


@dataclass
class InteractionQueue:
    cursor: int
    last_welcome: float = -1e12
    recent: dict = field(default_factory=dict)
    items: list = field(default_factory=list)
    rotation: int = 0
    active: dict | None = None

    def receive(self, batch, profile, now):
        aux = profile.get("auxiliary", {})
        self.recent = {k: t for k, t in self.recent.items() if now - t < 120}
        for e in batch["events"]:
            if e["id"] <= self.cursor or e.get("is_self") or now - e["received"] > 30:
                continue
            kind = e["event_type"]
            name = (
                re.sub(r"[^\w\u4e00-\u9fff]", "", e.get("nickname") or "")[:6] or "朋友"
            )
            key = (kind, name if kind == "enter" else e.get("viewer_key") or name)
            if kind == "comment":
                options = sorted(_matching_answers(profile, e["content"], name))
                if not options:
                    continue
                text = options[e["id"] % len(options)]
            else:
                feature = {"enter": "welcome", "follow": "follow", "like": "likes"}.get(
                    kind
                )
                cfg = aux.get(feature, {})
                if (
                    not cfg.get("enabled")
                    or (self.active and self.active["key"] == key)
                    or key in self.recent
                    or any(i["key"] == key for i in self.items)
                ):
                    continue
                text = str(cfg.get("text", "")).strip().replace("{昵称}", name)
                if kind == "enter" and cfg.get("alternate"):
                    lines = [v.strip() for v in text.splitlines() if v.strip()]
                    if lines:
                        text = lines[self.rotation % len(lines)]
                        self.rotation += 1
            if not text:
                continue
            self.items.append(
                dict(
                    id=e["id"],
                    kind=kind,
                    key=key,
                    text=text[:500],
                    until=e["received"] + (30 if kind == "comment" else 240),
                )
            )
            if len(self.items) > 80:
                self.items.pop(
                    next(
                        (i for i, x in enumerate(self.items) if x["kind"] != "comment"),
                        0,
                    )
                )
        self.cursor = max(self.cursor, batch["cursor"])

    def take(self, profile, now):
        if self.active:
            return None
        aux = profile.get("auxiliary", {})
        interval = max(30, min(40, int(aux.get("welcome", {}).get("interval") or 30)))
        self.items = [x for x in self.items if now <= x["until"]]
        for item in sorted(self.items, key=lambda x: x["kind"] != "comment"):
            feature = {
                "enter": "welcome",
                "follow": "follow",
                "like": "likes",
                "comment": "questions",
            }[item["kind"]]
            if (
                not aux.get(feature, {}).get("enabled", feature == "questions")
                or item["key"] in self.recent
            ):
                self.items.remove(item)
                continue
            if item["kind"] == "enter" and now - self.last_welcome < interval:
                continue
            self.items.remove(item)
            self.active = item
            return item

    def finish(self, now, ok):
        item = self.active
        if ok and item:
            if item["kind"] == "enter":
                self.last_welcome = now
            if item["kind"] != "comment":
                self.recent[item["key"]] = now
        self.active = None
