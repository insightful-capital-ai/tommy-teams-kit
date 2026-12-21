"""Addresses a chat with other people may open."""

import urls

REFUSED = [
    "http://127.0.0.1:9119/passwords", "http://localhost:9119", "http://[::1]:9119/", "http://0.0.0.0:9119",
    "http://2130706433/", "http://0x7f.1/", "http://127.1:9119", "https://office-mini.tail1234.ts.net:8443/dashboards/",
    "http://100.64.12.34:9120/", "http://100.100.1.2/", "http://officepc:8080/", "http://192.168.1.1/",
    "http://10.0.0.5/", "http://169.254.169.254/latest/meta-data", "file:///Users/someone/.hermes/.env",
    "chrome://password-manager/passwords", "devtools://devtools/bundled/inspector.html", "view-source:http://x.com",
    "http://printer.local/", "http://mac.lan/",
]
ALLOWED = ["https://www.example.org/", "https://example.com/a?b=c", "http://8.8.8.8/",
           "https://login.microsoftonline.com/"]


def test_refused():
    for u in REFUSED:
        assert urls.refused(u), u


def test_allowed():
    for u in ALLOWED:
        assert urls.refused(u) is None, u


def test_in_text():
    assert urls.refused_in_text("fetch('http://127.0.0.1:9119/api/config')") == "http://127.0.0.1:9119/api/config"
    assert urls.refused_in_text("see https://example.com and chrome://settings") == "chrome://settings"
    assert urls.refused_in_text("nothing local here https://example.com") is None
