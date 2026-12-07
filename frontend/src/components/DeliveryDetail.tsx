import {useEffect, useState} from "react";
import {formatCurrency, formatDate, formatLabel} from "../formatters";
import {usePolling} from "../hooks/usePolling";
import type {DeliveryDetailResponse} from "../types";
import {Button} from "./Button";
import {OccurrenceList} from "./OccurrenceList";

type Props = {code: string; onClose: () => void};

export function DeliveryDetail({code, onClose}: Props) {
  const url = "/api/entregas/" + encodeURIComponent(code);
  const details = usePolling<DeliveryDetailResponse>(url);
  const [priorityError, setPriorityError] = useState(false);

  useEffect(() => {
    const abort = new AbortController();
    fetch(url + "/prioridade", {method: "POST", signal: abort.signal})
      .then(response => {
        if (!response.ok && !abort.signal.aborted) setPriorityError(true);
      })
      .catch(() => {
        if (!abort.signal.aborted) setPriorityError(true);
      });
    return () => abort.abort();
  }, [url]);

  const data = details?.data;
  const pending = data && "estado" in data;
  const delivery = data && ("estado" in data ? data.detalhe : data);
  const fields = delivery ? {
    Status: formatLabel(delivery.status),
    "Nota fiscal": delivery.nota_fiscal,
    Pedido: delivery.pedido_cliente,
    Destinatário: delivery.destinatario.nome,
    Destino: `${delivery.destinatario.cidade}/${delivery.destinatario.uf}`,
    Origem: `${delivery.origem.cidade}/${delivery.origem.uf}`,
    Peso: `${delivery.peso_kg} kg`,
    Volumes: delivery.volumes,
    Mercadoria: formatCurrency(delivery.valor_mercadoria),
    Frete: formatCurrency(delivery.valor_frete),
    Previsão: formatDate(delivery.previsao_entrega),
    "Entregue em": formatDate(delivery.entregue_em),
    Registro: formatDate(delivery.criado_em),
    Atualização: formatDate(delivery.atualizado_em),
  } : null;

  return (
    <section className="space-y-4 rounded-lg border border-slate-300 bg-white p-4 sm:p-6" aria-labelledby="delivery-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="delivery-title" className="text-xl font-semibold">Entrega {code}</h2>
        <Button onClick={onClose}>Fechar</Button>
      </div>
      {details?.error && <p role="status">Detalhe indisponível. A tela tentará novamente.</p>}
      {!details && <p role="status">Carregando detalhe…</p>}
      {pending && (
        <p role="status">
          {delivery
            ? "Atualizando detalhe. A versão salva aparece abaixo."
            : "O detalhe e o histórico estão na fila de coleta."}
          {priorityError && " A prioridade não pôde ser solicitada."}
        </p>
      )}
      {delivery && fields && (
        <>
          <dl className="grid grid-cols-[repeat(auto-fit,minmax(10rem,1fr))] gap-4">
            {Object.entries(fields).map(([key, value]) => (
              <div key={key}>
                <dt className="text-sm text-slate-600">{key}</dt>
                <dd className="mt-1">{value ?? "—"}</dd>
              </div>
            ))}
          </dl>
          <OccurrenceList occurrences={delivery.ocorrencias} />
        </>
      )}
    </section>
  );
}
