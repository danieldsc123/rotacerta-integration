import {useId} from "react";
import type {FormEvent} from "react";
import {Button} from "./Button";

type Props = {
  page: number;
  totalPages: number;
  onPageChange: (page: number) => void;
  label?: string;
};

export function Pagination({page, totalPages, onPageChange, label = "Paginação"}: Props) {
  const id = useId();
  if (totalPages <= 1) return null;

  const visiblePages = [...new Set([1, page - 1, page, page + 1, totalPages])]
    .filter(number => number >= 1 && number <= totalPages)
    .sort((a, b) => a - b);

  function jump(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const destination = Number(new FormData(event.currentTarget).get("pagina"));
    if (Number.isInteger(destination) && destination >= 1 && destination <= totalPages) {
      onPageChange(destination);
    }
  }

  return (
    <nav className="flex flex-wrap items-center justify-between gap-3" aria-label={label}>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button disabled={page <= 1} onClick={() => onPageChange(page - 1)}>Anterior</Button>
        {visiblePages.map((number, index) => (
          <span key={number} className="inline-flex items-center gap-1.5">
            {number - visiblePages[index - 1] > 1 && <span aria-hidden="true">…</span>}
            <Button
              aria-label={number === 1 ? "Primeira página" : number === totalPages ? "Última página" : `Página ${number}`}
              aria-current={number === page ? "page" : undefined}
              className="aria-[current=page]:border-sky-700 aria-[current=page]:bg-sky-50 aria-[current=page]:font-semibold aria-[current=page]:text-sky-900"
              onClick={() => onPageChange(number)}
            >
              {number}
            </Button>
          </span>
        ))}
        <Button disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}>Próxima</Button>
      </div>
      <form className="flex flex-wrap items-center gap-2 text-sm" onSubmit={jump}>
        <label htmlFor={id}>Ir para página</label>
        <input
          id={id}
          key={page}
          name="pagina"
          type="number"
          inputMode="numeric"
          defaultValue={page}
          min={1}
          max={totalPages}
          step={1}
          required
          className="w-20 rounded-md border border-slate-300 bg-white px-2 py-1.5"
        />
        <span className="text-slate-600">de {totalPages}</span>
        <Button type="submit">Ir</Button>
      </form>
    </nav>
  );
}
