"""Tests du parsing de noms de fichiers et du matching."""

from myvidlib.core.services.matching import parse_filename


def test_parse_saison_episode_fr():
    p = parse_filename("Demon Slave Saison 2 Episode 01.mp4")
    assert p.is_series
    assert p.season == 2
    assert p.episode == 1
    assert p.title == "Demon Slave"


def test_parse_sxxexx():
    p = parse_filename("Demon Slayer Saison 2 Episode 05.mp4")
    assert p.is_series
    assert p.season == 2
    assert p.episode == 5
    assert "Demon Slayer" in (p.title or "")


def test_parse_s01e02():
    p = parse_filename("One.Piece.S01E02.VOSTFR.1080p.mkv")
    assert p.season == 1
    assert p.episode == 2
    assert p.is_series


def test_parse_1x03():
    p = parse_filename("Naruto 1x03 VF.avi")
    assert p.season == 1
    assert p.episode == 3


def test_parse_movie():
    p = parse_filename("Le Voyage de Chihiro (2001).mkv")
    assert p.is_movie
    assert p.year == 2001
    assert p.season is None
