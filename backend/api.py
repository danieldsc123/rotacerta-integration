import os

import psycopg
from fastapi import FastAPI, HTTPException, Query

app = FastAPI()


@app.get("/api/entregas")
def deliveries(pagina: int = Query(1, ge=1, le=1_000_000), status: str | None = None):
    """Lista entregas da base local com paginação e filtro opcional por status."""
    with psycopg.connect(os.environ["DATABASE_URL"], password=os.getenv("POSTGRES_PASSWORD")) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        where = " WHERE status = %s" if status else ""
        params = (status,) if status else ()
        total = conn.execute("SELECT count(*) FROM deliveries" + where, params).fetchone()[0]
        items = conn.execute(
            "SELECT details - 'ocorrencias' FROM deliveries" + where
            + " ORDER BY updated_at DESC, tracking_code LIMIT 20 OFFSET %s",
            (*params, (pagina - 1) * 20),
        ).fetchall()
        statuses = conn.execute("SELECT DISTINCT status FROM deliveries ORDER BY status").fetchall()
        return {
            "itens": [row[0] for row in items],
            "pagina": pagina,
            "total": total,
            "total_paginas": (total + 19) // 20,
            "status_disponiveis": [row[0] for row in statuses],
        }


@app.get("/api/entregas/{codigo}")
def detail(codigo: str):
    """Retorna o detalhe e o histórico de ocorrências pelo código de rastreio."""
    with psycopg.connect(os.environ["DATABASE_URL"], password=os.getenv("POSTGRES_PASSWORD")) as conn:
        row = conn.execute(
            "SELECT details FROM deliveries WHERE tracking_code = %s", (codigo,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Entrega não encontrada")
    return row[0]
