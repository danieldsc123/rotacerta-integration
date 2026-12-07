import {formatDate} from "../formatters";
import {usePolling} from "../hooks/usePolling";

type StatusResponse = {
  banco: "conectado" | "indisponivel";
  portal: "conectado" | "em_tentativa" | "aguardando" | "sem_sinal" | "sem_verificacao";
  ultimo_sucesso: string | null;
};

const portalLabels: Record<StatusResponse["portal"], string> = {
  conectado: "Conectado",
  em_tentativa: "Em nova tentativa",
  aguardando: "Aguardando coleta",
  sem_sinal: "Sem verificação recente",
  sem_verificacao: "Sem verificação",
};

const statusInterval = () => 10_000;

export function SystemStatus() {
  const poll = usePolling<StatusResponse>("/api/status", statusInterval);
  const status = poll?.error ? undefined : poll?.data;
  const waiting = poll ? "Sem verificação" : "Verificando";
  const connections = [
    {label: "API local", state: status ? "Conectada" : poll?.error ? "Indisponível" : waiting},
    {label: "Banco", state: status ? (status.banco === "conectado" ? "Conectado" : "Indisponível") : waiting},
    {label: "Portal", state: status ? portalLabels[status.portal] : waiting},
  ];

  return (
    <section className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm"
      aria-label="Status das conexões">
      {connections.map(({label, state}) => (
        <div key={label} className="flex items-center gap-2">
          <span className="font-medium">{label}</span>
          <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
            state === "Conectado" || state === "Conectada"
              ? "bg-emerald-100 text-emerald-800"
              : state === "Indisponível" ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-900"
          }`}>{state}</span>
        </div>
      ))}
      {status?.ultimo_sucesso && (
        <p className="basis-full text-xs text-slate-600 sm:basis-auto">
          Última consulta confirmada ao portal: {formatDate(status.ultimo_sucesso)}
        </p>
      )}
    </section>
  );
}
