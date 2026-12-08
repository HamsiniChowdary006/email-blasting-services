from mailer.infra.system.passwords import Argon2PasswordHasher


def test_argon2_hash_round_trip_verifies_the_password() -> None:
    hasher = Argon2PasswordHasher()
    stored = hasher.hash("correct horse battery staple")

    assert stored.startswith("$argon2id$")
    assert hasher.verify("correct horse battery staple", stored) is True


def test_argon2_verify_rejects_a_wrong_password() -> None:
    hasher = Argon2PasswordHasher()
    stored = hasher.hash("correct horse battery staple")

    assert hasher.verify("wrong password", stored) is False


def test_argon2_verify_returns_false_for_an_invalid_stored_hash() -> None:
    hasher = Argon2PasswordHasher()

    assert hasher.verify("anything", "not-a-hash") is False
    assert hasher.verify("anything", "") is False
    assert hasher.verify("anything", "$argon2id$broken") is False


def test_argon2_hashes_are_salted() -> None:
    hasher = Argon2PasswordHasher()
    first = hasher.hash("same password")
    second = hasher.hash("same password")

    assert first != second
    assert hasher.verify("same password", first) is True
    assert hasher.verify("same password", second) is True
