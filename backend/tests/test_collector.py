import os
import unittest
from datetime import datetime
from urllib.parse import quote

import psycopg
from psycopg.types.json import Jsonb

from collector import process_detail, requeue_unnamed_details, sync
from portal import LIST_PATH, PortalError
from storage import prepare_schema


class FakePortal:
    """Simula um portal paginado que pode falhar ao carregar a segunda página."""
    code = "RC TESTE"
    date = "2026-01-01T12:00:00-03:00"
    status = "coletada"
    interrupted = True
    retries = 0

    def __init__(self):
        self.requests = []
        self.fail_details = False
        self.recipient_name = "Exemplo"

    def get(self, path, params=None, *, defer_retry=False):
        self.requests.append((path, params))
        if path == LIST_PATH:
            page = params["pagina"]
            if page == 2 and self.interrupted:
                raise PortalError("Interrupção simulada")
            return {
                "pagina": page,
                "total_paginas": 2,
                "itens": [{"codigo_rastreio": self.code, "atualizado_em": self.date, "status": self.status}],
            }
        if path != f"{LIST_PATH}/{quote(self.code, safe='')}":
            raise AssertionError(f"Caminho inesperado: {path}")
        if self.fail_details:
            raise PortalError("Detalhe indisponível")
        return {
            "codigo_rastreio": self.code,
            "atualizado_em": self.date,
            "status": self.status,
            "origem": {"cidade": "Origem", "uf": "SP"},
            "destinatario": {"nome": self.recipient_name, "cidade": "Destino", "uf": "RJ"},
            "ocorrencias": [{
                "tipo": self.status, "descricao": "Evento de teste",
                "local": "Destino/RJ", "horario": self.date,
            }],
        }


class InsertingPortal(FakePortal):
    """Insere uma entrega no topo entre duas consultas da carga inicial."""

    def get(self, path, params=None, *, defer_retry=False):
        if path != LIST_PATH:
            self.code = path.rsplit("/", 1)[-1]
            return super().get(path, params, defer_retry=defer_retry)

        page = params["pagina"]
        if "atualizado_desde" in params:
            codes = ["NOVA"]
        elif page == 1:
            codes = ["A", "B"]
        elif page == 2:
            codes = ["B", "C"]
        else:
            codes = ["D"]
        return {
            "pagina": page,
            "total_paginas": 1 if "atualizado_desde" in params else (2 if page == 1 else 3),
            "itens": [{"codigo_rastreio": code, "atualizado_em": self.date} for code in codes],
        }


class SyncTest(unittest.TestCase):
    def test_insertion_during_initial_pagination(self):
        portal = InsertingPortal()
        with psycopg.connect(
            os.environ["TEST_DATABASE_URL"], password=os.getenv("POSTGRES_PASSWORD"), autocommit=True,
        ) as conn:
            prepare_schema(conn)
            conn.execute("CREATE TEMP TABLE deliveries (LIKE public.deliveries INCLUDING ALL)")
            conn.execute("CREATE TEMP TABLE sync_state (LIKE public.sync_state INCLUDING ALL)")
            query = "SELECT tracking_code FROM deliveries ORDER BY tracking_code"

            sync(conn, portal)
            self.assertEqual(conn.execute(query).fetchall(), [("A",), ("B",), ("C",), ("D",)])
            self.assertTrue(all(path == LIST_PATH for path, _ in portal.requests))
            while process_detail(conn, portal):
                pass
            self.assertEqual(sum(path == f"{LIST_PATH}/B" for path, _ in portal.requests), 1)

            sync(conn, portal)
            self.assertEqual(conn.execute(query).fetchall(), [("A",), ("B",), ("C",), ("D",), ("NOVA",)])

    def test_interruption_resume_and_update(self):
        """Verifica a retomada sem duplicatas e a atualização do histórico."""
        portal = FakePortal()
        with psycopg.connect(
            os.environ["TEST_DATABASE_URL"], password=os.getenv("POSTGRES_PASSWORD"), autocommit=True,
        ) as conn:
            prepare_schema(conn)
            conn.execute("CREATE TEMP TABLE deliveries (LIKE public.deliveries INCLUDING ALL)")
            conn.execute("CREATE TEMP TABLE sync_state (LIKE public.sync_state INCLUDING ALL)")

            with self.assertRaisesRegex(PortalError, "Interrupção simulada"):
                sync(conn, portal)
            self.assertEqual(conn.execute("SELECT status FROM deliveries").fetchall(), [("coletada",)])
            self.assertIsNone(conn.execute("SELECT checkpoint FROM sync_state").fetchone())
            self.assertEqual(conn.execute("SELECT detail_pending FROM deliveries").fetchone(), (True,))
            self.assertTrue(all(path == LIST_PATH for path, _ in portal.requests))

            portal.interrupted = False
            portal.requests.clear()
            sync(conn, portal)
            self.assertEqual([path for path, _ in portal.requests], [LIST_PATH, LIST_PATH])
            self.assertIsNotNone(conn.execute("SELECT checkpoint FROM sync_state").fetchone())
            self.assertTrue(process_detail(conn, portal))

            portal.date = "2026-01-01T12:05:00-03:00"
            portal.status = "entregue"
            portal.requests.clear()
            sync(conn, portal)
            self.assertIn("atualizado_desde", portal.requests[0][1])
            self.assertEqual(
                conn.execute("SELECT status, details->>'status', detail_pending FROM deliveries").fetchone(),
                ("entregue", "coletada", True),
            )
            portal.fail_details = True
            self.assertTrue(process_detail(conn, portal))
            self.assertFalse(process_detail(conn, portal))
            portal.fail_details = False
            conn.execute("UPDATE deliveries SET detail_retry_at = now()")
            self.assertTrue(process_detail(conn, portal))
            rows = conn.execute("SELECT status, details FROM deliveries").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0], "entregue")
            self.assertEqual(rows[0][1]["ocorrencias"][0]["data_hora"], portal.date)

    def test_priority_moves_delivery_ahead_without_duplicate_request(self):
        portal = InsertingPortal()
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as conn:
            prepare_schema(conn)
            conn.execute("CREATE TEMP TABLE deliveries (LIKE public.deliveries INCLUDING ALL)")
            conn.execute("CREATE TEMP TABLE sync_state (LIKE public.sync_state INCLUDING ALL)")
            sync(conn, portal, serve_priority=True)
            self.assertTrue(all(path == LIST_PATH for path, _ in portal.requests))
            conn.execute("UPDATE deliveries SET detail_priority = now() WHERE tracking_code = 'D'")

            self.assertTrue(process_detail(conn, portal))
            self.assertEqual(portal.requests[-1][0], f"{LIST_PATH}/D")
            self.assertFalse(process_detail(conn, portal, priority_only=True))
            while process_detail(conn, portal):
                pass
            self.assertEqual(sum(path == f"{LIST_PATH}/D" for path, _ in portal.requests), 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM deliveries WHERE detail_pending").fetchone(), (0,))

    def test_retries_missing_recipient_without_discarding_history(self):
        portal = FakePortal()
        portal.recipient_name = None
        version = datetime.fromisoformat(portal.date)
        previous = {"destinatario": {"nome": None}, "ocorrencias": [{"tipo": "evento_salvo"}]}
        with psycopg.connect(
            os.environ["TEST_DATABASE_URL"], password=os.getenv("POSTGRES_PASSWORD"), autocommit=True,
        ) as conn:
            prepare_schema(conn)
            conn.execute("CREATE TEMP TABLE deliveries (LIKE public.deliveries INCLUDING ALL)")
            conn.execute(
                """
                INSERT INTO deliveries (tracking_code, status, updated_at, details, summary, detail_updated_at)
                VALUES (%s, %s, %s, %s, '{}'::jsonb, %s)
                """,
                (portal.code, portal.status, version, Jsonb(previous), version),
            )
            self.assertEqual(requeue_unnamed_details(conn), 1)
            self.assertEqual(requeue_unnamed_details(conn), 0)

            self.assertTrue(process_detail(conn, portal))
            self.assertEqual(
                conn.execute("SELECT details, detail_pending FROM deliveries").fetchone(),
                (previous, True),
            )
            self.assertFalse(process_detail(conn, portal))

            conn.execute("UPDATE deliveries SET detail_retry_at = now()")
            portal.recipient_name = "Nome confirmado"
            self.assertTrue(process_detail(conn, portal))
            self.assertEqual(
                conn.execute("SELECT summary #>> '{destinatario,nome}', detail_pending FROM deliveries").fetchone(),
                ("Nome confirmado", False),
            )


if __name__ == "__main__":
    unittest.main()
