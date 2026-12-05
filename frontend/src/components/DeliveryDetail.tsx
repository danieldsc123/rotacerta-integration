import {formatCurrency, formatDate, formatLabel} from "../formatters";
import {usePolling} from "../hooks/usePolling";
import type {Delivery} from "../types";
import {Button} from "./Button";
import {OccurrenceList} from "./OccurrenceList";

type Props = {code: string; onClose: () => void};

export function DeliveryDetail({code, onClose}: Props) {
  const details = usePolling<Delivery>("/api/entregas/" + encodeURIComponent(code));
  const delivery = details?.data;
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
