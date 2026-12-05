import os
import unittest
from urllib.parse import quote

import psycopg

from collector import LIST_PATH, PortalError, sync


class FakePortal:
    """Simula um portal paginado que pode falhar ao carregar a segunda página."""
    code = "RC TESTE"
    date = "2026-01-01T12:00:00-03:00"
    status = "coletada"
    interrupted = True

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


class SyncTest(unittest.TestCase):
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
