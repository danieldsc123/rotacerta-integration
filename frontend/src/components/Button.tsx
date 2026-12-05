import type {ComponentPropsWithoutRef} from "react";

type Props = ComponentPropsWithoutRef<"button">;

export function Button({className = "", type = "button", ...props}: Props) {
  return (
    <button
      type={type}
      className={`cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 hover:bg-slate-100 disabled:cursor-default disabled:opacity-50 ${className}`}
      {...props}
    />
  );
}
