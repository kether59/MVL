"""Tests des fonctions de hachage de mots de passe."""

from __future__ import annotations

import pytest

from myvidlib.utils.security import hash_password, verify_password


def test_hash_password_returns_string():
    hashed = hash_password("monmotdepasse")
    assert isinstance(hashed, str)
    assert hashed.startswith("$2b$")  # préfixe bcrypt


def test_hash_password_different_each_time():
    """Le salt est aléatoire → deux hash du même mot de passe sont différents."""
    h1 = hash_password("secret")
    h2 = hash_password("secret")
    assert h1 != h2


def test_verify_password_correct():
    hashed = hash_password("correct-horse-battery")
    assert verify_password("correct-horse-battery", hashed) is True


def test_verify_password_incorrect():
    hashed = hash_password("correct-horse-battery")
    assert verify_password("mauvais-mot-de-passe", hashed) is False


def test_verify_password_empty():
    hashed = hash_password("")
    assert verify_password("", hashed) is True
    assert verify_password("quelquechose", hashed) is False


def test_verify_password_invalid_hash():
    """Un hash corrompu ou invalide doit retourner False (pas d'exception)."""
    assert verify_password("test", "pas-un-vrai-hash") is False
    assert verify_password("test", "") is False