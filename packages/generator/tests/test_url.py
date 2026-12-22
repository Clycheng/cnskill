import socket

import pytest

from cnskill_gen.retrieve.url import FetchError, _check_public, _pinned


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


def test_internal_ports_and_cgnat_are_blocked(monkeypatch):
    _resolve(monkeypatch, "93.184.216.34")
    assert _check_public("https://example.com/") == "93.184.216.34"
    with pytest.raises(FetchError):
        _check_public("http://example.com:5432/")
    _resolve(monkeypatch, "100.64.0.1")
    with pytest.raises(FetchError):
        _check_public("https://example.com/")


def test_connection_is_pinned_to_checked_ip(monkeypatch):
    monkeypatch.setattr("cnskill_gen.retrieve.url.getproxies", dict)
    url, extra = _pinned("https://example.com/a?b=1", "93.184.216.34")
    assert url == "https://93.184.216.34/a?b=1"
    assert extra["headers"]["Host"] == "example.com" and extra["extensions"]["sni_hostname"] == "example.com"
