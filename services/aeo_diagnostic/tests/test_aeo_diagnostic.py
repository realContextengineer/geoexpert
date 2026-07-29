from __future__ import annotations

import json
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from aeo_diagnostic import DiagnosticError, audit_local_repository, inspect_html, validate_public_url


class UrlValidationTests(unittest.TestCase):
    def test_rejects_loopback_ip(self) -> None:
        with self.assertRaises(DiagnosticError):
            validate_public_url("http://127.0.0.1:8000")

    def test_rejects_localhost_name(self) -> None:
        with self.assertRaises(DiagnosticError):
            validate_public_url("https://localhost")

    @patch("aeo_diagnostic.socket.getaddrinfo")
    def test_rejects_private_dns_result(self, getaddrinfo) -> None:
        getaddrinfo.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 443))]
        with self.assertRaises(DiagnosticError):
            validate_public_url("https://example.com")

    @patch("aeo_diagnostic.socket.getaddrinfo")
    def test_allows_public_dns_result(self, getaddrinfo) -> None:
        getaddrinfo.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        self.assertEqual(validate_public_url("example.com"), "https://example.com/")


class SourceAuditTests(unittest.TestCase):
    def test_inspects_semantics_and_json_ld(self) -> None:
        page = '<h1>Answer</h1><h2>Question</h2><p>42% proof</p><ul><li>One</li></ul><script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization"}</script>'
        signals = inspect_html(page)
        self.assertTrue(signals["has_json_ld"])
        self.assertTrue(signals["answer_structure"]["has_single_h1"])
        self.assertEqual(signals["schema_types"], ["Organization"])

    def test_audits_the_real_repository_without_claiming_public_status(self) -> None:
        baseline = audit_local_repository(REPO_ROOT)
        self.assertTrue(baseline["is_host_baseline"])
        self.assertIn("local repository", baseline["measurement_scope"])
        self.assertTrue(baseline["metrics"]["seo_findability"]["llms_txt_present"])
        json.dumps(baseline)


if __name__ == "__main__":
    unittest.main()
