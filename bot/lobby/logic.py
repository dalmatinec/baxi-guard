"""Чистая логика игр с записью, без Telegram. Номера записей идут подряд с 1. При отписке во время записи
номера сдвигаются, после закрытия записи номера уже не меняются."""

import random
from dataclasses import asdict, dataclass, field

KINDS = ("roul", "shoot")
MIN_PLAYERS = 2
TURN_SECONDS = 60


@dataclass
class Entry:
    num: int
    user_id: int
    name: str
    alive: bool = True


@dataclass
class Game:
    kind: str                     # roul | shoot
    status: str = "open"          # open | run | done
    msg_id: int = 0               # сообщение со списком
    entries: list[Entry] = field(default_factory=list)
    turn: int = 0                 # номер записи стрелка, 0: хода нет
    turn_ts: float = 0
    vtops: list[int] = field(default_factory=list)   # временные топы: 2 записи только в этой игре, потом сбрасываются

    # ---------- запись ----------

    def count_of(self, user_id: int) -> int:
        return sum(1 for e in self.entries if e.user_id == user_id)

    def join(self, user_id: int, name: str, is_top: bool) -> tuple[str, list[int]]:
        """ok и номера человека, или top_only (второй раз не топу), или max (уже 2)."""
        have = self.count_of(user_id)
        if have >= 2:
            return "max", self.nums_of(user_id)
        if have == 1 and not is_top:
            return "top_only", self.nums_of(user_id)
        self.entries.append(Entry(len(self.entries) + 1, user_id, name))
        return "ok", self.nums_of(user_id)

    def leave(self, user_id: int) -> bool:
        before = len(self.entries)
        self.entries = [e for e in self.entries if e.user_id != user_id]
        for i, e in enumerate(self.entries, 1):
            e.num = i
        return len(self.entries) != before

    def nums_of(self, user_id: int) -> list[int]:
        return [e.num for e in self.entries if e.user_id == user_id]

    def players(self) -> int:
        return len({e.user_id for e in self.entries})

    # ---------- игра ----------

    def entry(self, num: int) -> Entry | None:
        return next((e for e in self.entries if e.num == num), None)

    def alive(self) -> list[Entry]:
        return [e for e in self.entries if e.alive]

    def alive_users(self) -> set[int]:
        return {e.user_id for e in self.entries if e.alive}

    def draw(self, top: int | None, rng: random.Random | None = None) -> Entry | None:
        """Рандом от 1 до top: если выпал выбывший или пустой номер, перекидываем в том же диапазоне.
        Это то же самое, что выбрать случайного живого с номером не больше top."""
        rng = rng or random.SystemRandom()
        pool = [e for e in self.alive() if top is None or e.num <= top]
        return rng.choice(pool) if pool else None

    def check_target(self, shooter_id: int, num: int) -> str:
        """ok, own (свой номер), dead (уже выбыл), none (нет такого)."""
        e = self.entry(num)
        if e is None:
            return "none"
        if e.user_id == shooter_id:
            return "own"
        if not e.alive:
            return "dead"
        return "ok"

    def random_target(self, shooter_id: int, rng: random.Random | None = None) -> Entry | None:
        rng = rng or random.SystemRandom()
        pool = [e for e in self.alive() if e.user_id != shooter_id]
        return rng.choice(pool) if pool else None

    def kill(self, num: int) -> None:
        e = self.entry(num)
        if e:
            e.alive = False

    def winner(self) -> int | None:
        users = self.alive_users()
        return next(iter(users)) if len(users) == 1 else None

    # ---------- хранение ----------

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Game":
        g = cls(**{k: v for k, v in d.items() if k != "entries"})
        g.entries = [Entry(**e) for e in d.get("entries", [])]
        return g
