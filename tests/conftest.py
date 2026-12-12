"""Shared by the tests. The tests never use the network: a connection to anything but this machine fails."""

import ipaddress
import socket

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

_connect = socket.socket.connect


def _on_this_machine(host) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not _on_this_machine(address[0]):
            raise OSError(f"the tests must not use the network (a connection to {address!r})")
        return _connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture
def tiny_font(tmp_path):
    """A TrueType font with four glyphs, for "a", "あ", "い" and "字", and a copyright notice."""
    path = tmp_path / "tiny.ttf"
    names = [".notdef", "a", "kana", "kanji"]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord("a"): "a", ord("あ"): "kana", ord("い"): "kana", ord("字"): "kanji"})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((0, 500))
    pen.lineTo((500, 500))
    pen.closePath()
    glyph = pen.glyph()
    fb.setupGlyf({n: glyph for n in names})
    fb.setupHorizontalMetrics({n: (1000, 0) for n in names})
    fb.setupHorizontalHeader(ascent=880, descent=-120)
    fb.setupNameTable({"familyName": "Tiny", "styleName": "Regular", "copyright": "(c) the tests"})
    fb.setupOS2()
    fb.setupPost()
    fb.save(str(path))
    return path
