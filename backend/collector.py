import logging
import os
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import psycopg
from playwright.sync_api import Error as BrowserError, sync_playwright
from psycopg.types.json import Jsonb

LOG = logging.getLogger("collector")
LIST_PATH = "/api/_/v2/entregas"
DETAIL_FIELDS = """
codigo_rastreio nota_fiscal pedido_cliente destinatario origem peso_kg volumes
valor_mercadoria valor_frete status previsao_entrega entregue_em criado_em atualizado_em
""".split()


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

    def get(self, path, params=None):
        """Consulta o portal com limite de tentativas e espera progressiva.

        Após uma resposta 401, permite um novo login. Para falhas transitórias,
        repete a mesma consulta e respeita o Retry-After quando informado.
        """
        renewed = False
        for attempt in range(5):
            if not self.headers:
                self.login()
            time.sleep(max(0, self.last_request + self.interval - time.monotonic()))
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
                        continue
                    if response.status not in (429, 500, 502, 503, 504):
                        raise PortalError(failure)
                    requested = retry_delay(response.headers.get("retry-after"))
                    if requested is not None:
                        delay = max(delay, requested)
                finally:
                    response.dispose()
            if attempt == 4:
                LOG.warning("%s. Pausando por %.0f s antes de reagendar o ciclo.", failure, delay)
                time.sleep(delay)
                raise PortalError(failure)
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


def timestamp(value):
    point = datetime.fromisoformat(value)
    if point.tzinfo is None:
        raise ValueError("Timestamp da entrega sem offset")
    return point


def details_for(raw):
    """Seleciona os campos da entrega e normaliza o histórico para armazenamento.

    Usa o campo de data configurado ou identifica o único timestamp ISO
    presente em cada ocorrência. Um resultado ambíguo interrompe a gravação.
    """
    details = {field: raw.get(field) for field in DETAIL_FIELDS}
    for field, keys in (("destinatario", ("nome", "cidade", "uf")), ("origem", ("cidade", "uf"))):
        details[field] = {key: raw[field].get(key) for key in keys}
    details["ocorrencias"] = []
    for event in raw["ocorrencias"]:
        date_field = os.getenv("PORTAL_EVENT_DATE_FIELD")
        if date_field:
            event_date = event[date_field]
        else:
            dates = []
            for value in event.values():
                if isinstance(value, str) and "T" in value:
                    try:
                        datetime.fromisoformat(value)
                    except ValueError:
                        continue
                    dates.append(value)
            if len(dates) != 1:
                raise PortalError("Configure PORTAL_EVENT_DATE_FIELD para o timestamp de ocorrência")
            event_date = dates[0]
        datetime.fromisoformat(event_date)
        details["ocorrencias"].append({
            "tipo": event["tipo"], "descricao": event["descricao"],
            "local": event.get("local"), "data_hora": event_date,
        })
    return details


def sync(conn, portal):
    """Percorre a listagem e grava a versão mais recente de cada entrega.

    Após a carga inicial, consulta as mudanças com uma sobreposição de tempo.
    O checkpoint só avança depois de todas as páginas. Se o ciclo for
    interrompido, as entregas já gravadas permanecem disponíveis para consulta.
    """
    row = conn.execute("SELECT checkpoint FROM sync_state").fetchone()
    checkpoint = row[0] if row else None
    zone = ZoneInfo(os.getenv("PORTAL_ZONE", "America/Sao_Paulo"))
    params = {"por_pagina": 20, "ordenar": "-criado_em"}
    if checkpoint:
        params["atualizado_desde"] = (checkpoint - timedelta(minutes=3)).astimezone(zone).strftime(
            "%Y-%m-%dT%H:%M"
        )
    seen = set()
    latest = checkpoint
    started = datetime.now(UTC)
    page = 1
    stored = 0
    LOG.info("Iniciando %s", "sincronização incremental" if checkpoint else "carga inicial")
    while True:
        result = portal.get(LIST_PATH, {**params, "pagina": page})
        if result["pagina"] != page or not isinstance(result["itens"], list):
            raise PortalError("Resposta de paginação inesperada")
        codes = [item["codigo_rastreio"] for item in result["itens"]]
        existing = dict(conn.execute(
            "SELECT tracking_code, updated_at FROM deliveries WHERE tracking_code = ANY(%s)",
            (codes,),
        ).fetchall())
        for item in result["itens"]:
            code = item["codigo_rastreio"]
            if code in seen:
                continue
            seen.add(code)
            item_updated = timestamp(item["atualizado_em"]) if item.get("atualizado_em") else None
            previous = existing.get(code)
            if item_updated and previous and previous >= item_updated:
                latest = max(latest, item_updated) if latest else item_updated
                continue
            raw = portal.get(f"{LIST_PATH}/{quote(code, safe='')}")
            updated = timestamp(raw["atualizado_em"])
            if raw["codigo_rastreio"] != code or (item_updated and updated < item_updated):
                raise PortalError("Detalhe incompatível com a listagem")
            latest = max(latest, updated) if latest else updated
            written = conn.execute(
                """
                INSERT INTO deliveries (tracking_code, status, updated_at, details) VALUES (%s, %s, %s, %s)
                ON CONFLICT (tracking_code) DO UPDATE
                SET status = EXCLUDED.status, updated_at = EXCLUDED.updated_at,
                    details = EXCLUDED.details
                WHERE deliveries.updated_at < EXCLUDED.updated_at
                """,
                (code, raw["status"], updated, Jsonb(details_for(raw))),
            )
            stored += written.rowcount
        LOG.info("Página %s de %s conferida", page, result["total_paginas"])
        if page >= result["total_paginas"]:
            break
        page += 1
    # A primeira sincronização incremental revisita mudanças desde o início da carga.
    next_checkpoint = min(latest, started) if latest else None
    if checkpoint and next_checkpoint:
        next_checkpoint = max(checkpoint, next_checkpoint)
    if next_checkpoint:
        conn.execute(
            """
            INSERT INTO sync_state (checkpoint) VALUES (%s)
            ON CONFLICT (singleton) DO UPDATE SET checkpoint = EXCLUDED.checkpoint
            """,
            (next_checkpoint,),
        )
    LOG.info("Ciclo concluído: %s entregas conferidas, %s gravadas ou atualizadas", len(seen), stored)


def main():
    """Executa ciclos periódicos e usa uma trava no banco para evitar coletores concorrentes."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not os.getenv("PORTAL_USER") or not os.getenv("PORTAL_PASSWORD"):
        LOG.error("Preencha PORTAL_USER e PORTAL_PASSWORD no arquivo .env")
        return
    interval = max(10, int(os.getenv("SYNC_INTERVAL", "60")))
    with sync_playwright() as playwright:
        portal = Portal(playwright.chromium.launch())
        delay = interval
        while True:
            try:
                with psycopg.connect(os.environ["DATABASE_URL"], password=os.getenv("POSTGRES_PASSWORD"), autocommit=True) as conn:
                    if conn.execute("SELECT pg_try_advisory_lock(743021)").fetchone()[0]:
                        sync(conn, portal)
                delay = interval
            except (PortalError, BrowserError, psycopg.Error, ValueError, KeyError, TypeError) as exc:
                LOG.warning(
                    "Ciclo interrompido (%s). Nova tentativa em %s s.",
                    str(exc) if isinstance(exc, PortalError) else type(exc).__name__, delay,
                )
                time.sleep(delay)
                delay = min(delay * 2, max(interval, 300))
                continue
            time.sleep(interval)


if __name__ == "__main__":
    main()
