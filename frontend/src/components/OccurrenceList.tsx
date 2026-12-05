import {formatDate, formatLabel} from "../formatters";
import type {Occurrence} from "../types";

export function OccurrenceList({occurrences}: {occurrences: Occurrence[]}) {
  return (
    <div className="space-y-2">
      <h3 className="text-lg font-semibold">Ocorrências</h3>
      {occurrences.length === 0 ? (
        <p>Nenhuma ocorrência registrada.</p>
      ) : (
        <ol className="list-decimal space-y-3 pl-5">
          {occurrences.map((event, index) => (
            <li key={index}>
              <strong>{formatLabel(event.tipo)}</strong>
              <p>{event.descricao}</p>
              <p className="text-sm text-slate-600">
                {[event.local, formatDate(event.data_hora)].filter(Boolean).join(" · ")}
              </p>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
