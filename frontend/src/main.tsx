import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import "./style.css";

type Place = {cidade: string; uf: string};
type Occurrence = {tipo: string; descricao: string; local: string | null; data_hora: string};
type Delivery = {
  codigo_rastreio: string; nota_fiscal: string; pedido_cliente: string;
  destinatario: Place & {nome: string}; origem: Place;
  status: string; previsao_entrega: string | null; entregue_em: string | null;
  criado_em: string; atualizado_em: string; peso_kg: number;
  volumes: number; valor_frete: number; valor_mercadoria: number;
  ocorrencias: Occurrence[];
};
type Page = {itens: Delivery[]; total: number; total_paginas: number; status_disponiveis: string[]};
const label = (value: string) => value.replaceAll("_", " ").replace(/^./, char => char.toUpperCase());
const currency = new Intl.NumberFormat("pt-BR", {style: "currency", currency: "BRL"});
const dateTime = new Intl.DateTimeFormat("pt-BR", {
  dateStyle: "short", timeStyle: "short", timeZone: "America/Sao_Paulo"
});
function formatDate(value: string | null) {
  if (!value) return "—";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value.split("-").reverse().join("/");
  if (!/(Z|[+-]\d{2}:\d{2})$/.test(value)) return value.replace("T", " ");
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : dateTime.format(parsed);
}

function usePolling<T>(url: string | null) {
  const [result, setResult] = useState<{url: string; data?: T; error: boolean}>();
  useEffect(() => {
    if (!url) return;
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const response = await fetch(url!, {signal: abort.signal});
        if (!response.ok) throw new Error();
        const data: T = await response.json();
        if (!abort.signal.aborted) setResult({url: url!, data, error: false});
      } catch {
        if (!abort.signal.aborted) {
          setResult(previous => ({url: url!, data: previous?.url === url ? previous.data : undefined, error: true}));
        }
      } finally {
        if (!abort.signal.aborted) timer = setTimeout(load, 20_000);
      }
    }
    void load();
    return () => {abort.abort(); clearTimeout(timer);};
  }, [url]);
  return result?.url === url ? result : undefined;
}

function App() {
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState("");
  const [knownStatuses, setKnownStatuses] = useState<string[]>([]);
  const query = new URLSearchParams({pagina: String(page), status});
  const list = usePolling<Page>("/api/entregas?" + query);
  const availableStatuses = list?.data?.status_disponiveis;
  useEffect(() => {
    if (availableStatuses) setKnownStatuses(availableStatuses);
  }, [availableStatuses]);
  const statuses = [...new Set([...knownStatuses, ...(status ? [status] : [])])];
  const details = usePolling<Delivery>(selected ? "/api/entregas/" + encodeURIComponent(selected) : null);
  const delivery = details?.data;
  return <main>
    <header><span>RotaCerta</span><h1>Entregas</h1></header>
    <label>Status <select value={status} onChange={event => {setStatus(event.target.value); setPage(1);}}>
      <option value="">Todos</option>
      {statuses.map(value => <option key={value} value={value}>{label(value)}</option>)}
    </select></label>
    {list?.error && <p role="status">Consulta indisponível. A tela tentará novamente.</p>}
    {!list && <p role="status">Carregando entregas…</p>}
    {list?.data && <>
      <p>{list.data.total.toLocaleString("pt-BR")} entregas</p>
      {list.data.total === 0 && <p>Nenhuma entrega disponível nesta consulta.</p>}
      <div className="table"><table>
        <thead><tr><th>Rastreio</th><th>Nota fiscal</th><th>Destinatário</th><th>Destino</th><th>Status</th><th>Atualização</th></tr></thead>
        <tbody>{list.data.itens.map(item => <tr key={item.codigo_rastreio}>
          <td><button className="link" onClick={() => setSelected(item.codigo_rastreio)}>{item.codigo_rastreio}</button></td>
          <td>{item.nota_fiscal}</td><td>{item.destinatario.nome}</td>
          <td>{item.destinatario.cidade}/{item.destinatario.uf}</td>
          <td>{label(item.status)}</td><td>{formatDate(item.atualizado_em)}</td>
        </tr>)}</tbody>
      </table></div>
      <nav aria-label="Paginação">
        <button disabled={page === 1} onClick={() => setPage(page - 1)}>Anterior</button>
        <span>Página {page} de {Math.max(1, list.data.total_paginas)}</span>
        <button disabled={page >= list.data.total_paginas} onClick={() => setPage(page + 1)}>Próxima</button>
      </nav>
    </>}
    {selected && <section className="detail" aria-labelledby="title">
      <div className="section-heading"><h2 id="title">Entrega {selected}</h2><button onClick={() => setSelected("")}>Fechar</button></div>
      {details?.error && <p role="status">Detalhe indisponível. A tela tentará novamente.</p>}
      {!details && <p role="status">Carregando detalhe…</p>}
      {delivery && <>
        <dl>{Object.entries({
          Status: label(delivery.status), "Nota fiscal": delivery.nota_fiscal, Pedido: delivery.pedido_cliente,
          Destinatário: delivery.destinatario.nome, Destino: delivery.destinatario.cidade + "/" + delivery.destinatario.uf,
          Origem: delivery.origem.cidade + "/" + delivery.origem.uf, Peso: delivery.peso_kg + " kg",
          Volumes: delivery.volumes, Mercadoria: currency.format(delivery.valor_mercadoria), Frete: currency.format(delivery.valor_frete),
          Previsão: formatDate(delivery.previsao_entrega), "Entregue em": formatDate(delivery.entregue_em),
          Registro: formatDate(delivery.criado_em), Atualização: formatDate(delivery.atualizado_em),
        }).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value ?? "—"}</dd></div>)}</dl>
        <h3>Ocorrências</h3>
        <ol>{delivery.ocorrencias.map((event, index) => <li key={index}>
          <strong>{label(event.tipo)}</strong><div>{event.descricao}</div>
          <small>{[event.local, formatDate(event.data_hora)].filter(Boolean).join(" · ")}</small>
        </li>)}</ol>
      </>}
    </section>}
  </main>;
}
createRoot(document.getElementById("root")!).render(<App />);
