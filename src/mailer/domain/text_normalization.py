import unicodedata
from dataclasses import dataclass

HOMOGLYPHS = {
    "а": "a",
    "е": "e",
    "о": "o",
    "р": "p",
    "с": "c",
    "у": "y",
    "х": "x",
    "і": "i",
    "ј": "j",
    "ѕ": "s",
    "һ": "h",
    "к": "k",
    "м": "m",
    "н": "h",
    "т": "t",
    "в": "b",
    "α": "a",
    "ε": "e",
    "ι": "i",
    "ο": "o",
    "ρ": "p",
    "τ": "t",
    "υ": "u",
    "χ": "x",
    "κ": "k",
    "ν": "v",
    "ı": "i",
    "ł": "l",
    "ø": "o",
    "đ": "d",
    "æ": "ae",
    "ß": "ss",
}
LEET = {
    "0": "o",
    "1": "i",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "8": "b",
    "@": "a",
    "$": "s",
    "€": "e",
}


@dataclass(frozen=True)
class FieldText:
    tokens: tuple[str, ...]
    collapsed: tuple[str, ...]
    alternate: tuple[str, ...]


def normalize_for_screening(text: str) -> str:
    decomposed = unicodedata.normalize(
        "NFKD", unicodedata.normalize("NFKD", text).casefold()
    )
    characters: list[str] = []
    for character in decomposed:
        if unicodedata.combining(character):
            continue
        if unicodedata.category(character) == "Cf":
            continue
        mapped = HOMOGLYPHS.get(character, character)
        for part in mapped:
            characters.append(LEET.get(part, part))
    spaced = "".join(
        character if character.isalnum() else " " for character in characters
    )
    return " ".join(spaced.split())


def collapsed_token(token: str) -> str:
    result: list[str] = []
    for character in token:
        if not result or result[-1] != character:
            result.append(character)
    return "".join(result)


def alternate_token(token: str) -> str:
    return token.translate(str.maketrans("il", "li"))


def field_text(text: str) -> FieldText:
    tokens = tuple(normalize_for_screening(text).split())
    return FieldText(
        tokens,
        tuple(collapsed_token(token) for token in tokens),
        tuple(alternate_token(token) for token in tokens),
    )
