import time
import requests
import http.client
from ..exceptions.api import APIError


def _normalize_zephyr_base_url(base_url: str) -> str:
    """Strip UI paths so REST URLs are built correctly.

    Config must resolve to ``{origin}/flex/services/rest/latest/...``.
    Values like ``https://host/flex/html5/`` would wrongly become
    ``.../flex/html5/flex/services/...`` — remove ``/flex/html5`` suffix.
    """
    u = (base_url or "").strip().rstrip("/")
    lower = u.lower()
    for suffix in ("/flex/html5/index.html", "/flex/html5/", "/flex/html5"):
        if lower.endswith(suffix):
            u = u[: -len(suffix)].rstrip("/")
            lower = u.lower()
            break
    return u


class ZephyrEnterpriseApiClient:
    def __init__(self, base_url, token, logger, max_retries=7, backoff_factor=5):
        base_url = _normalize_zephyr_base_url(base_url)
        if not base_url.endswith("/"):
            base_url += "/"
        self.__url = base_url + "flex/services/rest/latest/"
        self.logger = logger
        self.base_url = base_url

        self.headers = {
            'Authorization': 'Bearer ' + token,
            'Content-Type': 'application/json',
        }
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.page_size = 30

    def get(self, uri):
        return self.send_request(requests.get, uri)

    def send_request(self, request_method, uri, payload=None):
        url = self.__url + uri
        for attempt in range(self.max_retries + 1):
            try:
                response = request_method(url, headers=self.headers, data=payload)
                if response.status_code != 429 and response.status_code <= 201:
                    return self.process_response(response, uri)
                if response.status_code == 403:
                    raise APIError('Access denied.')
                if response.status_code == 400:
                    raise APIError('Invalid data or entity not found.')
                else:
                    time.sleep(self.backoff_factor * (2 ** attempt))
            except (requests.exceptions.Timeout, http.client.RemoteDisconnected, ConnectionResetError, requests.exceptions.ConnectionError) as e:
                time.sleep(self.backoff_factor * (2 ** attempt))
            
            if attempt == self.max_retries:
                raise APIError('Max retries reached or server error.')

    def process_response(self, response, uri):
        if not (response.content or b"").strip():
            raise APIError(
                f"Empty body from {uri!r} (HTTP {response.status_code}). "
                "Check zephyr_enterprise.api.host: use the server root only "
                "(e.g. https://zephyr.example.com), not the /flex/html5 UI URL."
            )
        try:
            return response.json()
        except (ValueError, requests.exceptions.JSONDecodeError) as e:
            snippet = (response.text or "")[:400].replace("\n", " ")
            ct = response.headers.get("Content-Type", "?")
            raise APIError(
                f"Non-JSON from {uri!r} (HTTP {response.status_code}, {ct}). "
                f"Body starts with: {snippet!r}. "
                "Use host = scheme + host with no /flex/html5 path; "
                "confirm the API token and that the server is reachable."
            ) from e