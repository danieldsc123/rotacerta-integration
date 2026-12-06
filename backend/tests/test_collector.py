import os
import unittest
from urllib.parse import quote

import psycopg

from collector import sync
from portal import LIST_PATH, PortalError


class FakePortal:
    """Simula um portal paginado que pode falhar ao carregar a segunda página."""
    code = "RC TESTE"
    date = "2026-01-01T12:00:00-03:00"
    status = "coletada"
    interrupted = True
    retries = 0

    def __init__(self):
        self.requests = []

    def get(self, path, params=None):
        self.requests.append((path, params))
        if path == LIST_PATH:
            page = params["pagina"]
            if page == 2 and self.interrupted:
                raise PortalError("Interrupção simulada")
            return {
                "pagina": page,
                "total_paginas": 2,
                "itens": [{"codigo_rastreio": self.code, "atualizado_em": self.date}],
            }
        if path != f"{LIST_PATH}/{quote(self.code, safe='')}":
            raise AssertionError(f"Caminho inesperado: {path}")
        return {
            "codigo_rastreio": self.code,
            "atualizado_em": self.date,
            "status": self.status,
            "origem": {"cidade": "Origem", "uf": "SP"},
            "destinatario": {"nome": "Exemplo", "cidade": "Destino", "uf": "RJ"},
            "ocorrencias": [{
                "tipo": self.status, "descricao": "Evento de teste",
                "local": "Destino/RJ", "horario": self.date,
            }],
        }


class InsertingPortal(FakePortal):
    """Insere uma entrega no topo entre duas consultas da carga inicial."""

    def get(self, path, params=None):
        if path != LIST_PATH:
            self.code = path.rsplit("/", 1)[-1]
            return super().get(path, params)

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
            conn.execute("CREATE TEMP TABLE deliveries (LIKE public.deliveries INCLUDING ALL)")
            conn.execute("CREATE TEMP TABLE sync_state (LIKE public.sync_state INCLUDING ALL)")
            query = "SELECT tracking_code FROM deliveries ORDER BY tracking_code"

            sync(conn, portal)
            self.assertEqual(conn.execute(query).fetchall(), [("A",), ("B",), ("C",), ("D",)])
            self.assertEqual(sum(path == f"{LIST_PATH}/B" for path, _ in portal.requests), 1)

            sync(conn, portal)
            self.assertEqual(conn.execute(query).fetchall(), [("A",), ("B",), ("C",), ("D",), ("NOVA",)])

    def test_interruption_resume_and_update(self):
        """Verifica a retomada sem duplicatas e a atualização do histórico."""
        portal = FakePortal()
        with psycopg.connect(
            os.environ["TEST_DATABASE_URL"], password=os.getenv("POSTGRES_PASSWORD"), autocommit=True,
        ) as conn:
            conn.execute("CREATE TEMP TABLE deliveries (LIKE public.deliveries INCLUDING ALL)")
            conn.execute("CREATE TEMP TABLE sync_state (LIKE public.sync_state INCLUDING ALL)")

            with self.assertRaisesRegex(PortalError, "Interrupção simulada"):
                sync(conn, portal)
            self.assertEqual(conn.execute("SELECT status FROM deliveries").fetchall(), [("coletada",)])
            self.assertIsNone(conn.execute("SELECT checkpoint FROM sync_state").fetchone())

            portal.interrupted = False
            portal.requests.clear()
            sync(conn, portal)
            self.assertEqual([path for path, _ in portal.requests], [LIST_PATH, LIST_PATH])
            self.assertIsNotNone(conn.execute("SELECT checkpoint FROM sync_state").fetchone())

            portal.date = "2026-01-01T12:05:00-03:00"
            portal.status = "entregue"
            portal.requests.clear()
            sync(conn, portal)
            self.assertIn("atualizado_desde", portal.requests[0][1])
            rows = conn.execute("SELECT status, details FROM deliveries").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0], "entregue")
            self.assertEqual(rows[0][1]["ocorrencias"][0]["data_hora"], portal.date)


if __name__ == "__main__":
    unittest.main()
