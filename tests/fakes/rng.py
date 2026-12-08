from collections.abc import Sequence
from typing import TypeVar

Item = TypeVar("Item")


class SeededRng:
    def __init__(self, seed: int) -> None:
        self.state = seed

    def randint(self, low: int, high: int) -> int:
        self.state = (self.state * 1103515245 + 12345) % (2**31)
        return low + self.state % (high - low + 1)

    def uniform(self, low: float, high: float) -> float:
        return low + (high - low) * self.randint(0, 1_000_000) / 1_000_000

    def shuffled(self, items: Sequence[Item]) -> list[Item]:
        values = list(items)
        for index in range(len(values) - 1, 0, -1):
            other = self.randint(0, index)
            values[index], values[other] = values[other], values[index]
        return values


class LowRng:
    def randint(self, low: int, high: int) -> int:
        return low

    def uniform(self, low: float, high: float) -> float:
        return low

    def shuffled(self, items: Sequence[Item]) -> list[Item]:
        return list(items)
