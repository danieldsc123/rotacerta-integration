export const formatLabel = (value: string) => value.replaceAll("_", " ").replace(/^./, char => char.toUpperCase());
const currency = new Intl.NumberFormat("pt-BR", {style: "currency", currency: "BRL"});
const dateTime = new Intl.DateTimeFormat("pt-BR", {
  dateStyle: "short", timeStyle: "short", timeZone: "America/Sao_Paulo"
});
export function formatDate(value: string | null) {
  if (!value) return "—";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value.split("-").reverse().join("/");
  if (!/(Z|[+-]\d{2}:\d{2})$/.test(value)) return value.replace("T", " ");
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : dateTime.format(parsed);
}

export const formatCurrency = (value: number) => currency.format(value);
