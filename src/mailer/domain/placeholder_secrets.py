import hashlib

SHIPPED_EXAMPLE_HASHES = frozenset(
    {
        "17618b95c36548240f814e7382948c8cb8bb8453419dc62eef820cbdfb09beb7",
        "1e7aa31aa660d8ee12406a65a035b9cce18c34c2ef2069a7e6360f4f02f13ed3",
        "a72748c9b78287396feabd7b52e916adaf643205366a215fb384da3938ee078e",
        "dbd22a313155e7ad51d5b2c45d607efd17ce7ecae5e2fd7d82c293df93893f2c",
        "d476efb08bd33603ff3d2bfcff3c3cd036909ff05e6d896c6b4914d7b3289b84",
    }
)
PLACEHOLDER_MARKERS = (
    "replace-with",
    "replace_with",
    "change-me",
    "changeme",
    "placeholder",
    "example",
    "test-secret",
    "test-admin",
    "test-token",
    "your-secret",
    "your-token",
    "your-admin",
    "insert-",
    "local-only",
    "dev-only",
    "for-localhost",
    "todo",
    "xxxxx",
    "1234567890",
)


def is_placeholder_secret(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return False
    digest = hashlib.sha256(stripped.encode()).hexdigest()
    if digest in SHIPPED_EXAMPLE_HASHES:
        return True
    lowered = stripped.lower()
    if any(marker in lowered for marker in PLACEHOLDER_MARKERS):
        return True
    return len(set(stripped)) == 1
