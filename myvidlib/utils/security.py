"""Fonctions de sécurité (hachage de mots de passe)."""

from __future__ import annotations

import bcrypt


def hash_password(password: str) -> str:
    """
    Hash un mot de passe avec bcrypt.
    Retourne une chaîne (UTF-8) prête à être stockée en base.
    """
    if not isinstance(password, str):
        raise TypeError("Le mot de passe doit être une chaîne")

    # bcrypt attend des bytes
    password_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)  # 12 est un bon compromis en 2026
    hashed = bcrypt.hashpw(password_bytes, salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Vérifie si le mot de passe en clair correspond au hash stocké.
    """
    if plain_password is None or not hashed_password:
        return False

    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except (ValueError, TypeError):
        return False