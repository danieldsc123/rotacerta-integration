import logging
import os
import time
from datetime import UTC, datetime, timedelta
from dataclasses import dataclass
from urllib.parse import quote
from zoneinfo import ZoneInfo

import psycopg
from playwright.sync_api import Error as BrowserError, sync_playwright
from psycopg.types.json import Jsonb

from portal import LIST_PATH, Portal, PortalError

LOG = logging.getLogger("collector")
DETAIL_FIELDS = """
codigo_rastreio nota_fiscal pedido_cliente destinatario origem peso_kg volumes
valor_mercadoria valor_frete status previsao_entrega entregue_em criado_em atualizado_em
""".split()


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


@dataclass
class CycleStats:
    pages: int = 0
    fetched: int = 0
    reused: int = 0


def sync(conn, portal):
    stats = CycleStats()
    started = time.monotonic()
    initial_retries = portal.retries
    try:
        run_cycle(conn, portal, stats)
    finally:
        LOG.info(
            "Resumo do ciclo: duração=%.1f s, páginas=%s, detalhes solicitados=%s, "
            "detalhes reaproveitados=%s, novas tentativas HTTP=%s",
            time.monotonic() - started, stats.pages, stats.fetched, stats.reused,
            portal.retries - initial_retries,
        )


def run_cycle(conn, portal, stats):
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
                stats.reused += 1
                latest = max(latest, item_updated) if latest else item_updated
                continue
            stats.fetched += 1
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
        stats.pages += 1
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
    LOG.info(
        "Ciclo concluído: %s entregas conferidas, %s gravadas ou atualizadas, conclusão=%s",
        len(seen), stored, datetime.now(UTC).isoformat(),
    )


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
