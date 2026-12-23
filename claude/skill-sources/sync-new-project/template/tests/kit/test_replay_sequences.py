"""The guarantee of a replay, checked after every step of random but reproducible sequences."""

import random
from pathlib import Path

import pytest

from tests.kit.replay_world import NO_VALUE, NUMBERS_ONLY, UPPER, SpyTransport, World
from tests.kit.test_adapters import MAPPING

SEQUENCES = 400
STEPS = 16
CODES = ("1", "a1", "b1")
MAPPINGS = (NUMBERS_ONLY, NO_VALUE, UPPER, MAPPING)
STEPS_OF_A_SEQUENCE = (
    *("drop_and_run",) * 4,
    *("replay",) * 5,
    *("drop", "run", "dry_run", "dry_replay", "race"),
    *("refuse", "accept", "accept", "mapping", "mapping", "encoding"),
)


class Sequence:
    """A world driven by one seed, with what each export held."""

    def __init__(self, world: World, seed: int) -> None:
        self.world = world
        self.random = random.Random(seed)
        self.exports: list[list[str]] = []  # codes of each export, in the order of its lines
        self.held: dict[str | None, str | None] = {}
        self.history: list[str] = []

    def step(self) -> None:
        name = self.random.choice(STEPS_OF_A_SEQUENCE)
        self.history.append(name)
        getattr(self, name)()

    def drop(self) -> None:
        codes = [code for code in CODES if self.random.random() < 0.7] or ["1"]
        self.exports.append(codes)
        value = f"{len(self.exports):02}"
        refused, twin = self.random.random() < 0.5, self.random.random() < 0.1
        self.history[-1] += f" {value} {codes} refused={refused} twin={twin}"
        self.world.drop(value, *((code, value) for code in codes), refused=refused, twin=twin)

    def drop_and_run(self) -> None:
        self.drop()
        self.world.run()

    def run(self) -> None:
        self.world.run()

    def dry_run(self) -> None:
        self.world.run("dry_run")

    def replay(self) -> None:
        self.world.replay()

    def dry_replay(self) -> None:
        self.world.replay("dry_run")

    def race(self) -> None:
        """A normal run starts while the replay reads its first file."""
        root = self.world.inbox.root
        self.world.replay(transport=SpyTransport(root, on_first_read=self.world.run))

    def refuse(self) -> None:
        keys = [*CODES, "A1", "B1"]
        self.world.target.errors = {k: "conflict" for k in keys if self.random.random() < 0.5}

    def accept(self) -> None:
        self.world.target.errors = {}

    def mapping(self) -> None:
        index = self.random.randrange(len(MAPPINGS))
        self.history[-1] += f" {index}"
        self.world.mapping = MAPPINGS[index]

    def encoding(self) -> None:
        self.world.encoding = self.random.choice(["utf-8", "latin-1", "latin-1"])

    def check(self) -> None:
        """No key went back to an older export, and no newest row is missing in silence."""
        held = {key: value for key, value in self.world.target.held.items() if key != "Z"}
        for key, value in held.items():
            assert (value or "") >= (self.held.get(key) or ""), (key, self.history)
        self.held = held
        for code in CODES:
            exports = [number for number, codes in enumerate(self.exports, 1) if code in codes]
            if exports:
                assert self._accounted_for(code, exports[-1]), (code, self.history)

    def _accounted_for(self, code: str, export: int) -> bool:
        value = f"{export:02}"
        if value in (self.held.get(code), self.held.get(code.upper())):
            return True
        waiting = self.world.inbox.files("incoming")
        if any(name.startswith(f"companies_{value}") for name in waiting):
            return True
        line = self.exports[export - 1].index(code) + 2
        letters = self.world.letters()
        return any(name.startswith(value) and at in (0, line) for name, at, _ in letters)

    def finish(self) -> None:
        """Fix every cause, then run and replay until nothing moves."""
        self.history.append("finish")
        self.world.encoding, self.world.mapping = "latin-1", MAPPING
        self.world.target.errors = {}
        for _ in range(2 * STEPS):
            letters = self.world.letters()
            waiting = self.world.inbox.files("incoming")
            self.world.run()
            self.check()
            self.world.replay()
            self.check()
            if (letters, waiting) == (self.world.letters(), self.world.inbox.files("incoming")):
                return
        pytest.fail(f"never settles: {self.history}")


@pytest.mark.parametrize("block", range(8))
def test_the_guarantee_holds_after_every_step(
    block: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for seed in range(block, SEQUENCES, 8):
        sequence = Sequence(World(tmp_path / str(seed), monkeypatch), seed)
        for _ in range(STEPS):
            sequence.step()
            sequence.check()
        sequence.finish()
