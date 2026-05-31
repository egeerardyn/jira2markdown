from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urljoin

import requests
from requests import Response


LOGGER = logging.getLogger(__name__)


class JiraClientError(RuntimeError):
    pass


@dataclass
class JiraClient:
    base_url: str
    email: str
    api_token: str
    timeout_seconds: int = 30
    max_retries: int = 3

    def __post_init__(self) -> None:
        self.api_base = f"{self.base_url.rstrip('/')}/rest/api/3/"
        self.session = requests.Session()
        self.session.auth = (self.email, self.api_token)
        self.session.headers.update({"Accept": "application/json"})

    def close(self) -> None:
        self.session.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Response:
        url = urljoin(self.api_base, path.lstrip("/"))
        timeout = kwargs.pop("timeout", self.timeout_seconds)
        last_error: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.request(method=method, url=url, timeout=timeout, **kwargs)
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", "1"))
                    LOGGER.warning("Rate limited. Waiting %ss before retry.", retry_after)
                    time.sleep(retry_after)
                    continue
                if 500 <= response.status_code < 600 and attempt < self.max_retries:
                    backoff = 2 ** attempt
                    LOGGER.warning("Server error %s. Retrying in %ss", response.status_code, backoff)
                    time.sleep(backoff)
                    continue
                response.raise_for_status()
                return response
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                backoff = 2 ** attempt
                LOGGER.warning("Request failed (%s). Retrying in %ss", exc, backoff)
                time.sleep(backoff)

        raise JiraClientError(f"Request failed for {method} {url}: {last_error}")

    def get_json(self, path: str, **kwargs: Any) -> Any:
        return self._request("GET", path, **kwargs).json()

    def post_json(self, path: str, payload: dict[str, Any], **kwargs: Any) -> Any:
        headers = kwargs.pop("headers", {})
        headers = {"Content-Type": "application/json", **headers}
        return self._request("POST", path, json=payload, headers=headers, **kwargs).json()

    def get_binary(self, absolute_url: str) -> bytes:
        # Attachment download URLs are absolute and outside /rest/api/3 paths.
        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.get(absolute_url, timeout=self.timeout_seconds)
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", "1"))
                    LOGGER.warning("Rate limited while downloading attachment. Waiting %ss.", retry_after)
                    time.sleep(retry_after)
                    continue
                if 500 <= response.status_code < 600 and attempt < self.max_retries:
                    backoff = 2 ** attempt
                    time.sleep(backoff)
                    continue
                response.raise_for_status()
                return response.content
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                backoff = 2 ** attempt
                time.sleep(backoff)
        raise JiraClientError(f"Attachment download failed for {absolute_url}: {last_error}")

    def get_myself(self) -> dict[str, Any]:
        return self.get_json("myself")

    def get_project(self, project_key: str) -> dict[str, Any]:
        return self.get_json(f"project/{project_key}")

    def get_fields(self) -> list[dict[str, Any]]:
        return self.get_json("field")

    def search_issue_keys(self, project_key: str, jql: str | None, max_issues: int | None) -> list[str]:
        if jql:
            full_jql = f"project = {project_key} AND ({jql})"
        else:
            full_jql = f"project = {project_key}"

        keys: list[str] = []
        page_size = 100
        next_page_token: str | None = None

        while True:
            payload = {
                "jql": full_jql,
                "maxResults": page_size,
                "fields": ["key"],
            }
            if next_page_token:
                payload["nextPageToken"] = next_page_token

            try:
                data = self.post_json("search/jql", payload)
            except JiraClientError as exc:
                # Some tenants have already removed /search; keep compatibility with older ones.
                if "410" in str(exc) or "404" in str(exc):
                    data = self._search_issue_keys_legacy(full_jql, page_size, len(keys))
                    if not data:
                        return keys
                else:
                    raise

            issues = data.get("issues", [])
            keys.extend(issue.get("key") for issue in issues if issue.get("key"))

            if max_issues is not None and len(keys) >= max_issues:
                return keys[:max_issues]

            next_page_token = data.get("nextPageToken")
            if not issues or data.get("isLast") is True or not next_page_token:
                return keys

    def _search_issue_keys_legacy(self, full_jql: str, page_size: int, start_at: int) -> dict[str, Any]:
        payload = {
            "jql": full_jql,
            "startAt": start_at,
            "maxResults": page_size,
            "fields": ["key"],
        }
        return self.post_json("search", payload)

    def get_issue(self, issue_key: str) -> dict[str, Any]:
        params = {"expand": "changelog", "fields": "*all"}
        return self.get_json(f"issue/{issue_key}", params=params)

    def get_issue_transitions(self, issue_key: str) -> dict[str, Any]:
        return self.get_json(f"issue/{issue_key}/transitions")
