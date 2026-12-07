import {formatDate, formatLabel} from "../formatters";
import type {DeliverySummary} from "../types";

const columns = ["Rastreio", "Nota fiscal", "Destinatário", "Destino", "Status", "Atualização"];

type Props = {
  deliveries: DeliverySummary[];
  selectedCode: string;
  onSelect: (code: string) => void;
};

export function DeliveryTable({deliveries, selectedCode, onSelect}: Props) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-300 bg-white">
      <table className="w-full text-left text-sm">
        <thead className="bg-slate-100">
          <tr>
            {columns.map(column => <th key={column} scope="col" className="px-3 py-3">{column}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-200 [&_td]:px-3 [&_td]:py-3">
          {deliveries.map(item => (
            <tr key={item.codigo_rastreio} className="hover:bg-slate-50">
              <td>
                <button
                  type="button"
                  className="cursor-pointer font-medium whitespace-nowrap text-sky-800 underline underline-offset-2"
                  aria-expanded={selectedCode === item.codigo_rastreio}
                  onClick={() => onSelect(item.codigo_rastreio)}
                >
                  {item.codigo_rastreio}
                </button>
              </td>
              <td>{item.nota_fiscal ?? "—"}</td>
              <td>{item.destinatario.nome?.trim() || (item.detalhe_pendente ? "Em coleta" : "—")}</td>
              <td>{[item.destinatario.cidade, item.destinatario.uf].filter(Boolean).join("/") || "—"}</td>
              <td>{item.status ? formatLabel(item.status) : "—"}</td>
              <td className="whitespace-nowrap">{formatDate(item.atualizado_em)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
