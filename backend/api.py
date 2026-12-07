from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from storage import connect, prepare_schema


@asynccontextmanager
async def lifespan(_app):
    with connect(autocommit=True) as conn:
        prepare_schema(conn)
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/api/status")
def system_status(response: Response):
    """Informa o estado do banco e a última verificação feita pelo coletor."""
    response.headers["Cache-Control"] = "no-store"
    try:
        with connect(connect_timeout=2) as conn:
            row = conn.execute(
                "SELECT reachable, valid_until >= now(), last_success_at FROM portal_health WHERE singleton"
            ).fetchone()
    except psycopg.Error:
        return {"banco": "indisponivel", "portal": "sem_verificacao", "ultimo_sucesso": None}

    if row is None:
        return {"banco": "conectado", "portal": "aguardando", "ultimo_sucesso": None}
    reachable, recent, last_success = row
    portal = "sem_sinal"
    if recent:
        portal = "conectado" if reachable else "em_tentativa"
    return {"banco": "conectado", "portal": portal, "ultimo_sucesso": last_success}


@app.get("/api/entregas")
def deliveries(pagina: int = Query(1, ge=1, le=1_000_000), status: str | None = None):
    """Lista entregas da base local com paginação e filtro opcional por status."""
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        where = " WHERE status = %s" if status else ""
        params = (status,) if status else ()
        total = conn.execute("SELECT count(*) FROM deliveries" + where, params).fetchone()[0]
        rows = conn.execute(
            "SELECT summary, detail_pending, details #>> '{destinatario,nome}' FROM deliveries" + where
            + " ORDER BY updated_at DESC, tracking_code LIMIT 20 OFFSET %s",
            (*params, (pagina - 1) * 20),
        ).fetchall()
        statuses = conn.execute("SELECT DISTINCT status FROM deliveries WHERE status <> '' ORDER BY status").fetchall()
        items = []
        for summary, pending, saved_name in rows:
            if pending and saved_name and not (summary["destinatario"]["nome"] or "").strip():
                summary["destinatario"]["nome"] = saved_name
            summary["detalhe_pendente"] = pending
            items.append(summary)
        return {
            "itens": items,
            "pagina": pagina,
            "total": total,
            "total_paginas": (total + 19) // 20,
            "status_disponiveis": [row[0] for row in statuses],
        }


@app.get("/api/entregas/{codigo}")
def detail(codigo: str):
    """Retorna o detalhe e o histórico de ocorrências pelo código de rastreio."""
    with connect() as conn:
        row = conn.execute(
            "SELECT details, detail_pending, detail_updated_at FROM deliveries WHERE tracking_code = %s", (codigo,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Entrega não encontrada")
    stored, pending, version = row
    if pending:
        return JSONResponse(
            status_code=202,
            content={"estado": "pendente", "detalhe": stored if version else None},
        )
    return stored


@app.post("/api/entregas/{codigo}/prioridade", status_code=204)
def prioritize_detail(codigo: str):
    """Promove um detalhe pendente sem criar outra entrada na fila."""
    with connect() as conn:
        scheduled = conn.execute(
            """
            UPDATE deliveries
            SET detail_priority = now()
            WHERE tracking_code = %s AND detail_pending
            RETURNING tracking_code
            """,
            (codigo,),
        ).fetchone()
        if scheduled:
            return Response(status_code=202)
        exists = conn.execute("SELECT 1 FROM deliveries WHERE tracking_code = %s", (codigo,)).fetchone()
    if not exists:
        raise HTTPException(404, "Entrega não encontrada")
    return Response(status_code=204)
