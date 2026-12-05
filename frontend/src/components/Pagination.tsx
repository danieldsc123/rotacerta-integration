import {Button} from "./Button";

type Props = {
  page: number;
  totalPages: number;
  onPageChange: (page: number) => void;
};

export function Pagination({page, totalPages, onPageChange}: Props) {
  return (
    <nav className="flex flex-wrap items-center gap-3" aria-label="Paginação">
      <Button disabled={page <= 1} onClick={() => onPageChange(page - 1)}>Anterior</Button>
      <span>Página {page} de {Math.max(1, totalPages)}</span>
      <Button disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}>Próxima</Button>
    </nav>
  );
}
