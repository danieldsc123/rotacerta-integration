import logging
import os
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError

LOG = logging.getLogger(__name__)
LIST_PATH = "/api/_/v2/entregas"


class PortalError(Exception):
    """Representa uma falha de comunicação ou de contrato com o portal."""
    pass


class Portal:
    """Mantém a sessão do portal em memória e controla o ritmo das consultas."""
    def __init__(self, browser):
        self.browser = browser
        self.base = os.environ["PORTAL_URL"].rstrip("/")
        self.context = None
        self.headers = {}
        self.last_request = 0.0
        self.retries = 0
        self.not_before = 0.0
        self.interval = max(0.2, float(os.getenv("REQUEST_INTERVAL", "1")))

    def login(self):
        """Obtém a sessão pela interface de login e captura o cabeçalho autenticado."""
        if self.context:
            self.context.close()
        self.headers = {}
        self.context = self.browser.new_context()
        page = self.context.new_page()
        page.goto(self.base + os.getenv("PORTAL_LOGIN_PATH", "/"), wait_until="domcontentloaded")
        page.locator(os.environ["PORTAL_USER_SELECTOR"]).first.fill(os.environ["PORTAL_USER"])
        page.locator(os.environ["PORTAL_PASSWORD_SELECTOR"]).first.fill(os.environ["PORTAL_PASSWORD"])
        with page.expect_request(
            lambda req: req.url.startswith(self.base + "/")
            and urlsplit(req.url).path == LIST_PATH,
            timeout=20000,
        ) as observed:
            page.locator(os.environ["PORTAL_SUBMIT_SELECTOR"]).first.click()
        headers = observed.value.all_headers()
        self.headers = {
            key: headers[key] for key in ("authorization", "x-rc-client") if key in headers
        }
        page.close()
        if "authorization" not in self.headers:
            raise PortalError("Login não produziu uma consulta autenticada de entregas")

    def get(self, path, params=None, *, defer_retry=False):
        """Consulta o portal com limite de tentativas e espera progressiva.

        Após uma resposta 401, permite um novo login. Para falhas transitórias,
        repete a mesma consulta e respeita o Retry-After quando informado.
        """
        renewed = False
        for attempt in range(5):
            time.sleep(max(0, max(self.not_before, self.last_request + self.interval) - time.monotonic()))
            if not self.headers:
                self.login()
            self.last_request = time.monotonic()
            delay = min(2 ** (attempt + 1), 60)
            try:
                response = self.context.request.get(
                    self.base + path, params=params, headers=self.headers,
                    timeout=15000, max_redirects=0,
                )
            except BrowserError:
                failure = "Falha de rede ou timeout"
            else:
                try:
                    if response.ok:
                        return response.json()
                    failure = f"Portal respondeu HTTP {response.status}"
                    if response.status == 401 and not renewed and attempt < 4:
                        self.headers = {}
                        renewed = True
                        self.retries += 1
                        continue
                    if response.status not in (429, 500, 502, 503, 504):
                        raise PortalError(failure)
                    requested = retry_delay(response.headers.get("retry-after"))
                    if requested is not None:
                        delay = max(delay, requested)
                    if requested is not None or response.status == 429:
                        self.not_before = max(self.not_before, time.monotonic() + delay)
                finally:
                    response.dispose()
            if defer_retry:
                raise PortalError(failure)
            if attempt == 4:
                LOG.warning("%s. Pausando por %.0f s antes de reagendar o ciclo.", failure, delay)
                time.sleep(delay)
                raise PortalError(failure)
            self.retries += 1
            LOG.warning("%s. Repetindo a mesma consulta em %.0f s.", failure, delay)
            time.sleep(delay)


def retry_delay(value):
    """Converte o Retry-After em segundos de espera, a partir de uma duração ou data HTTP."""
    if not value:
        return None
    try:
        return max(0, int(value))
    except ValueError:
        try:
            moment = parsedate_to_datetime(value)
            return max(0, (moment.replace(tzinfo=moment.tzinfo or UTC) - datetime.now(UTC)).total_seconds())
        except (ValueError, TypeError):
            return None
