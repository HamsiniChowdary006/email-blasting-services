import random
from collections.abc import Sequence
from typing import TypeVar

Item = TypeVar("Item")


class SystemRng:
    def __init__(self, seed: int | None = None) -> None:
        self._random = random.Random(seed)

    def randint(self, low: int, high: int) -> int:
        return self._random.randint(low, high)

    def uniform(self, low: float, high: float) -> float:
        return self._random.uniform(low, high)

    def shuffled(self, items: Sequence[Item]) -> list[Item]:
        values = list(items)
        self._random.shuffle(values)
        return values
