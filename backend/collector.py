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
from storage import connect, prepare_schema, record_portal_health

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


def summary_for(raw):
    """Extrai o contrato mínimo que a tabela local exibe."""
    recipient = raw.get("destinatario") or {}
    return {
        "codigo_rastreio": raw["codigo_rastreio"],
        "nota_fiscal": raw.get("nota_fiscal"),
        "destinatario": {key: recipient.get(key) for key in ("nome", "cidade", "uf")},
        "status": raw.get("status"),
        "atualizado_em": raw.get("atualizado_em"),
    }


def save_summary(conn, item, updated):
    # Sem versão, preserva o resumo conhecido e pede ao detalhe a versão correta.
    conn.execute(
        """
        INSERT INTO deliveries (
            tracking_code, status, updated_at, details, summary, detail_pending
        )
        VALUES (%s, %s, COALESCE(%s, '-infinity'::timestamptz), '{}'::jsonb, %s, true)
        ON CONFLICT (tracking_code) DO UPDATE
        SET status = CASE WHEN EXCLUDED.updated_at > deliveries.updated_at
                          THEN EXCLUDED.status ELSE deliveries.status END,
            summary = CASE WHEN EXCLUDED.updated_at > deliveries.updated_at
                           THEN EXCLUDED.summary ELSE deliveries.summary END,
            updated_at = GREATEST(deliveries.updated_at, EXCLUDED.updated_at),
            detail_pending = true
        WHERE EXCLUDED.updated_at > deliveries.updated_at
           OR EXCLUDED.updated_at = '-infinity'::timestamptz
        """,
        (item["codigo_rastreio"], item.get("status") or "", updated, Jsonb(summary_for(item))),
    )


def requeue_unnamed_details(conn):
    """Reabre detalhes salvos sem nome e mantém o histórico já disponível."""
    return conn.execute(
        """
        UPDATE deliveries
        SET detail_pending = true, detail_retry_at = now(), detail_failures = 0
        WHERE NOT detail_pending
          AND NULLIF(btrim(details #>> '{destinatario,nome}'), '') IS NULL
        """
    ).rowcount


def process_detail(conn, portal, *, priority_only=False, prefer_priority=True):
    """Atende um detalhe disponível, preservando detalhes anteriores em caso de falha."""
    row = conn.execute(
        """
        SELECT tracking_code, NULLIF(updated_at, '-infinity'::timestamptz)
        FROM deliveries
        WHERE detail_pending AND detail_retry_at <= now()
          AND (NOT %s OR detail_priority IS NOT NULL)
        ORDER BY CASE WHEN %s THEN detail_priority END DESC NULLS LAST,
                 CASE WHEN NOT %s THEN detail_priority IS NULL END DESC NULLS LAST,
                 detail_retry_at, updated_at DESC, tracking_code
        LIMIT 1
        """,
        (priority_only, prefer_priority, prefer_priority),
    ).fetchone()
    if row is None:
        return False
    code, expected = row
    try:
        raw = portal.get(
            f"{LIST_PATH}/{quote(code, safe='')}", defer_retry=True,
        )
        updated = timestamp(raw["atualizado_em"])
        if raw["codigo_rastreio"] != code or (expected and updated < expected):
            raise PortalError("Detalhe incompatível com a listagem")
        recipient = raw.get("destinatario")
        name = recipient.get("nome") if isinstance(recipient, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise PortalError("Detalhe sem nome do destinatário")
        details = details_for(raw)
    except (PortalError, BrowserError, ValueError, KeyError, TypeError) as exc:
        LOG.warning(
            "Detalhe reagendado (%s).",
            str(exc) if isinstance(exc, PortalError) else type(exc).__name__,
        )
        conn.execute(
            """
            UPDATE deliveries
            SET detail_retry_at = now() + LEAST(300, 30 * (1 << LEAST(detail_failures, 4))) * interval '1 second',
                detail_failures = LEAST(detail_failures + 1, 5)
            WHERE tracking_code = %s
            """,
            (code,),
        )
        return True

    conn.execute(
        """
        UPDATE deliveries
        SET status = %s, updated_at = %s, details = %s, summary = %s,
            detail_updated_at = %s, detail_pending = false, detail_priority = NULL,
            detail_retry_at = now(), detail_failures = 0
        WHERE tracking_code = %s AND updated_at <= %s
          AND (detail_updated_at IS NULL OR detail_updated_at <= %s)
        """,
        (raw["status"], updated, Jsonb(details), Jsonb(summary_for(raw)),
         updated, code, updated, updated),
    )
    return True


@dataclass
class CycleStats:
    pages: int = 0
    summaries: int = 0


def sync(conn, portal, *, serve_priority=False, health_interval=None):
    """Publica resumos por página e só avança o checkpoint após a paginação."""
    stats = CycleStats()
    started = time.monotonic()
    try:
        run_cycle(conn, portal, stats, serve_priority=serve_priority, health_interval=health_interval)
    finally:
        LOG.info(
            "Resumo da listagem: duração=%.1f s, páginas=%s, entregas conferidas=%s",
            time.monotonic() - started, stats.pages, stats.summaries,
        )


def run_cycle(conn, portal, stats, *, serve_priority, health_interval):
    row = conn.execute("SELECT checkpoint FROM sync_state").fetchone()
    checkpoint = row[0] if row else None
    zone = ZoneInfo(os.getenv("PORTAL_ZONE", "America/Sao_Paulo"))
    params = {"por_pagina": 20, "ordenar": "-criado_em"}
    if checkpoint:
        params["atualizado_desde"] = (checkpoint - timedelta(minutes=3)).astimezone(zone).strftime(
            "%Y-%m-%dT%H:%M"
        )
    latest = checkpoint
    started = datetime.now(UTC)
    page = 1
    LOG.info("Iniciando %s", "sincronização incremental" if checkpoint else "carga inicial")
    while True:
        result = portal.get(LIST_PATH, {**params, "pagina": page})
        if result["pagina"] != page or not isinstance(result["itens"], list):
            raise PortalError("Resposta de paginação inesperada")
        with conn.transaction():
            for item in result["itens"]:
                updated = timestamp(item["atualizado_em"]) if item.get("atualizado_em") else None
                save_summary(conn, item, updated)
                if updated is not None:
                    latest = max(latest, updated) if latest else updated
            if health_interval is not None:
                record_portal_health(conn, reachable=True, interval=health_interval)
        stats.pages += 1
        stats.summaries += len(result["itens"])
        LOG.info("Página %s de %s publicada", page, result["total_paginas"])

        if serve_priority:
            process_detail(conn, portal, priority_only=True)
        if page >= result["total_paginas"]:
            break
        page += 1

    next_checkpoint = min(latest, started) if latest else None
    if next_checkpoint:
        conn.execute(
            """
            INSERT INTO sync_state (checkpoint) VALUES (%s)
            ON CONFLICT (singleton) DO UPDATE
            SET checkpoint = GREATEST(sync_state.checkpoint, EXCLUDED.checkpoint)
            """,
            (next_checkpoint,),
        )
    pending = conn.execute("SELECT count(*) FROM deliveries WHERE detail_pending").fetchone()[0]
    LOG.info("Ciclo de listagem concluído: %s detalhes pendentes", pending)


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
                with connect(autocommit=True) as conn:
                    prepare_schema(conn)
                    if conn.execute("SELECT pg_try_advisory_lock(743021)").fetchone()[0]:
                        requeued = requeue_unnamed_details(conn)
                        if requeued:
                            LOG.info("Detalhes sem nome do destinatário recolocados na fila: %s", requeued)
                        collect(conn, portal, interval)
                time.sleep(interval)
            except (PortalError, BrowserError, psycopg.Error, ValueError, KeyError, TypeError) as exc:
                LOG.warning("Coletor interrompido (%s). Retomada em %s s.", type(exc).__name__, delay)
                time.sleep(delay)
                delay = min(delay * 2, max(interval, 300))


def collect(conn, portal, interval):
    """Alterna a atualização da lista e o processamento contínuo da fila."""
    next_listing = 0
    details = 0
    listing_delay = interval
    while True:
        if time.monotonic() >= next_listing:
            try:
                sync(conn, portal, serve_priority=True, health_interval=interval)
                listing_delay = interval
            except (PortalError, BrowserError, ValueError, KeyError, TypeError) as exc:
                LOG.warning("Listagem interrompida (%s). Retomada em %s s.", type(exc).__name__, listing_delay)
                record_portal_health(conn, reachable=False, interval=listing_delay)
                next_listing = time.monotonic() + listing_delay
                listing_delay = min(listing_delay * 2, max(interval, 300))
            else:
                next_listing = time.monotonic() + interval

        # A cada cinco serviços, reserva um turno para o trabalho normal.
        if process_detail(conn, portal, prefer_priority=(details + 1) % 5 != 0):
            details += 1
        else:
            time.sleep(min(1, max(0, next_listing - time.monotonic())))


if __name__ == "__main__":
    main()
