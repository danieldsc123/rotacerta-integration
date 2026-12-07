import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import {DeliveryDetail} from "./components/DeliveryDetail";
import {DeliveryTable} from "./components/DeliveryTable";
import {Pagination} from "./components/Pagination";
import {StatusFilter} from "./components/StatusFilter";
import {SystemStatus} from "./components/SystemStatus";
import {usePolling} from "./hooks/usePolling";
import type {Page} from "./types";
import "./style.css";

function listingInterval(data: Page) {
  return data.total === 0 && data.status_disponiveis.length === 0 ? 2_000 : 20_000;
}

function App() {
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState("");
  const [knownStatuses, setKnownStatuses] = useState<string[]>([]);
  const [lastPageCount, setLastPageCount] = useState(0);
  const query = new URLSearchParams({pagina: String(page), status});
  const list = usePolling<Page>("/api/entregas?" + query, listingInterval);
  const availableStatuses = list?.data?.status_disponiveis;
  const totalPages = list?.data?.total_paginas;

  useEffect(() => {
    if (availableStatuses) setKnownStatuses(availableStatuses);
  }, [availableStatuses]);

  useEffect(() => {
    if (totalPages === undefined) return;
    setLastPageCount(totalPages);
    setPage(current => Math.min(current, Math.max(1, totalPages)));
  }, [totalPages]);

  const statuses = [...new Set([...(availableStatuses ?? knownStatuses), ...(status ? [status] : [])])];

  function changeStatus(value: string) {
    setStatus(value);
    setPage(1);
    setLastPageCount(0);
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
        <header className="border-b border-slate-300 pb-4">
          <p className="font-semibold text-slate-600">RotaCerta</p>
          <h1 className="mt-1 text-3xl font-bold">Entregas</h1>
        </header>
        <SystemStatus />
        <StatusFilter value={status} options={statuses} onChange={changeStatus} />
        <Pagination page={page} totalPages={totalPages ?? lastPageCount} onPageChange={setPage} />
        {list?.error && <p role="status">Consulta indisponível. A tela tentará novamente.</p>}
        {!list && <p role="status">Carregando entregas…</p>}
        {list?.data && (
          <>
            <p>{list.data.total.toLocaleString("pt-BR")} entregas</p>
            {list.data.total === 0 && <p>Nenhuma entrega disponível nesta consulta.</p>}
            <DeliveryTable deliveries={list.data.itens} selectedCode={selected} onSelect={setSelected} />
            <Pagination label="Paginação no fim da lista" page={page} totalPages={list.data.total_paginas}
              onPageChange={setPage} />
          </>
        )}
        {selected && <DeliveryDetail key={selected} code={selected} onClose={() => setSelected("")} />}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
