"""TONE3000 REST API & OAuth PKCE client for searching and downloading NAM captures.

API documentation: https://www.tone3000.com/api
Users obtain a free publishable key (t3k_pub_...) at tone3000.com -> Settings -> API Keys.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

import httpx

T3K_BASE = "https://www.tone3000.com"
DEFAULT_TOKEN_PATH = Path.home() / ".ampero2_mcp" / "tone3000_token.json"


class Tone3000Client:
    def __init__(
        self,
        publishable_key: str | None = None,
        token_path: str | Path = DEFAULT_TOKEN_PATH,
    ):
        self.token_path = Path(token_path)
        self.publishable_key = publishable_key or os.environ.get("TONE3000_PUBLISHABLE_KEY", "")
        self._tokens: dict[str, Any] = self._load_tokens()
        if not self.publishable_key and self._tokens.get("publishable_key"):
            self.publishable_key = self._tokens["publishable_key"]

    def _load_tokens(self) -> dict[str, Any]:
        if self.token_path.is_file():
            try:
                return json.loads(self.token_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_tokens(self, data: dict[str, Any]) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self._tokens = data

    @property
    def is_authenticated(self) -> bool:
        return bool(self._tokens.get("access_token"))

    def login_oauth_pkce(self, publishable_key: str | None = None, timeout: int = 120) -> dict[str, Any]:
        """Run OAuth 2.0 PKCE login via local loopback HTTP server and system browser."""
        key = publishable_key or self.publishable_key
        if not key:
            raise ValueError(
                "A TONE3000 publishable key (t3k_pub_...) is required. "
                "Create one for free at https://www.tone3000.com (Settings -> API Keys)."
            )
        self.publishable_key = key

        verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        state = secrets.token_urlsafe(16)

        result: dict[str, Any] = {}
        done_evt = threading.Event()

        class CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/start":
                    self.send_response(302)
                    self.send_header("Location", auth_url)
                    self.end_headers()
                    return
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                result["code"] = qs.get("code", [None])[0]
                result["state"] = qs.get("state", [None])[0]
                result["error"] = qs.get("error", [None])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    b"<html><body><h2>TONE3000 connected to ampero2-mcp!</h2>"
                    b"<p>You can close this tab and return to your terminal.</p></body></html>"
                )
                done_evt.set()

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), CallbackHandler)
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"
        start_url = f"http://127.0.0.1:{port}/start"

        params = urllib.parse.urlencode(
            {
                "client_id": key,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
            }
        )
        auth_url = f"{T3K_BASE}/api/v1/oauth/authorize?{params}"

        def _serve() -> None:
            while not done_evt.is_set():
                server.handle_request()

        thread = threading.Thread(target=_serve, daemon=True)
        thread.start()

        print(f"OPEN_URL: {start_url}", flush=True)
        try:
            if os.name == "nt":
                os.startfile(start_url)  # type: ignore[attr-defined]
            else:
                webbrowser.open(start_url)
        except Exception:
            webbrowser.open(start_url)

        if not done_evt.wait(timeout):
            server.server_close()
            raise TimeoutError("Timed out waiting for TONE3000 OAuth callback in browser.")
        server.server_close()

        if result.get("error"):
            raise RuntimeError(f"TONE3000 OAuth error: {result['error']}")
        if result.get("state") != state or not result.get("code"):
            raise RuntimeError("Invalid OAuth callback state or missing authorization code.")

        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                f"{T3K_BASE}/api/v1/oauth/token",
                data={
                    "grant_type": "authorization_code",
                    "code": result["code"],
                    "redirect_uri": redirect_uri,
                    "client_id": key,
                    "code_verifier": verifier,
                },
            )
            resp.raise_for_status()
            tok = resp.json()

        saved = {
            "publishable_key": key,
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token", ""),
            "expires_at": time.time() + int(tok.get("expires_in", 3600)),
        }
        self._save_tokens(saved)
        return {"connected": True, "token_path": str(self.token_path)}

    def _get_access_token(self) -> str:
        if not self._tokens.get("access_token"):
            raise RuntimeError("Not authenticated with TONE3000. Run tone3000_login first.")
        if time.time() > float(self._tokens.get("expires_at", 0)) - 60:
            refresh_token = self._tokens.get("refresh_token")
            if refresh_token and self.publishable_key:
                with httpx.Client(timeout=20.0) as client:
                    resp = client.post(
                        f"{T3K_BASE}/api/v1/oauth/token",
                        data={
                            "grant_type": "refresh_token",
                            "refresh_token": refresh_token,
                            "client_id": self.publishable_key,
                        },
                    )
                    if resp.status_code == 200:
                        tok = resp.json()
                        self._save_tokens(
                            {
                                "publishable_key": self.publishable_key,
                                "access_token": tok["access_token"],
                                "refresh_token": tok.get("refresh_token", refresh_token),
                                "expires_at": time.time() + int(tok.get("expires_in", 3600)),
                            }
                        )
        return self._tokens["access_token"]

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        token = self._get_access_token()
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                f"{T3K_BASE}{path}",
                params={k: v for k, v in (params or {}).items() if v is not None},
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            return resp.json()

    def list_trending(self, gear: str | None = None) -> Any:
        return self._get_json("/api/v1/tones/trending", {"gear": gear})

    def list_latest(self) -> Any:
        return self._get_json("/api/v1/tones/latest")

    def search_tones(self, query: str, gear: str | None = None, page: int = 1, page_size: int = 10) -> Any:
        return self._get_json(
            "/api/v1/tones/search",
            {"query": query, "gear": gear, "page": page, "page_size": page_size},
        )

    def get_tone_models(self, tone_id: int | str, architecture: int | None = None) -> Any:
        return self._get_json(
            "/api/v1/models",
            {"tone_id": str(tone_id), "architecture": architecture},
        )

    def download_model(
        self,
        tone_id: int | str,
        output_dir: str | Path,
        model_index: int = 0,
        architecture: int | None = None,
    ) -> dict[str, Any]:
        models_resp = self.get_tone_models(tone_id, architecture=architecture)
        models = models_resp.get("data", models_resp) if isinstance(models_resp, dict) else models_resp
        if not models or model_index >= len(models):
            raise ValueError(f"Model index {model_index} not found for tone_id={tone_id} (count={len(models) if models else 0})")
        model = models[model_index]
        url = model.get("model_url") or model.get("url")
        if not url:
            raise ValueError(f"No download URL found in model metadata: {model}")

        safe_name = re.sub(r'[<>:"/\\|?*]+', "_", str(model.get("name") or f"tone_{tone_id}_{model_index}")).strip()
        if not safe_name.lower().endswith(".nam"):
            safe_name += ".nam"

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / safe_name

        token = self._get_access_token()
        with httpx.Client(timeout=60.0, follow_redirects=True) as client:
            resp = client.get(url, headers={"Authorization": f"Bearer {token}"})
            resp.raise_for_status()
            dest.write_bytes(resp.content)

        return {
            "tone_id": tone_id,
            "model_name": model.get("name"),
            "saved_to": str(dest),
            "size_bytes": dest.stat().st_size,
        }
