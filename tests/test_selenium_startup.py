"""Fetch failures must surface as None, never as raw driver exceptions.

These tests stub Selenium entirely; they never start a browser.
"""

import chromedriver_autoinstaller
import pytest
from selenium import webdriver

from clause import fetching


def _boom(*args, **kwargs):
    raise RuntimeError("chrome not available")


@pytest.mark.parametrize("target", ["install", "chrome"])
def test_selenium_startup_failure_returns_none(monkeypatch, target):
    if target == "install":
        monkeypatch.setattr(chromedriver_autoinstaller, "install", _boom)
    else:
        monkeypatch.setattr(chromedriver_autoinstaller, "install", lambda: None)
    monkeypatch.setattr(webdriver, "Chrome", _boom)
    assert fetching.fetch_content_with_selenium("https://example.com") is None


def test_fetch_policy_text_falls_back_without_crashing(monkeypatch):
    monkeypatch.setattr(fetching, "_extract_text_http", lambda url: None)
    monkeypatch.setattr(chromedriver_autoinstaller, "install", _boom)
    monkeypatch.setattr(webdriver, "Chrome", _boom)
    assert fetching.fetch_policy_text("https://example.com") is None
