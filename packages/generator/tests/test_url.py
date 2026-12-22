import socket

import pytest

from cnskill_gen.retrieve.url import FetchError, _check_public


def _resolve(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 1, 6, "", (ip, 443))])


def test_fake_ip_blocked_by_default(monkeypatch):
    monkeypatch.delenv("FETCH_FAKE_IP_RANGE", raising=False)
    _resolve(monkeypatch, "198.18.0.5")
    with pytest.raises(FetchError):
        _check_public("https://example.com/")


def test_fake_ip_opt_in_only_for_hostnames(monkeypatch):
    monkeypatch.setenv("FETCH_FAKE_IP_RANGE", "198.18.0.0/15")
    _resolve(monkeypatch, "198.18.0.5")
    _check_public("https://example.com/")
    with pytest.raises(FetchError):
        _check_public("https://198.18.0.5/")
    _resolve(monkeypatch, "10.0.0.8")
    with pytest.raises(FetchError):
        _check_public("https://example.com/")


def test_fake_ip_range_cannot_be_widened(monkeypatch):
    monkeypatch.setenv("FETCH_FAKE_IP_RANGE", "10.0.0.0/8")
    _resolve(monkeypatch, "10.0.0.8")
    with pytest.raises(FetchError):
        _check_public("https://example.com/")
