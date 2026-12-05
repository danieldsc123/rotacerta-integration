import {useId} from "react";
import {formatLabel} from "../formatters";

type Props = {
  value: string;
  options: string[];
  onChange: (value: string) => void;
};

export function StatusFilter({value, options, onChange}: Props) {
  const id = useId();
  return (
    <div className="flex flex-wrap items-center gap-3">
      <label htmlFor={id} className="font-medium">Status</label>
      <select
        id={id}
        className="rounded-md border border-slate-300 bg-white px-3 py-1.5"
        value={value}
        onChange={event => onChange(event.target.value)}
      >
        <option value="">Todos</option>
        {options.map(status => <option key={status} value={status}>{formatLabel(status)}</option>)}
      </select>
    </div>
  );
}
