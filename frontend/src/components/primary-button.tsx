import type { ButtonHTMLAttributes } from "react";

type PrimaryButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className">;

export function PrimaryButton({ type = "button", children, ...props }: PrimaryButtonProps) {
  return (
    <button
      {...props}
      type={type}
      className="inline-flex min-h-11 items-center justify-center rounded-md border border-primary-bg bg-primary-bg px-5 py-2.5 font-semibold text-primary-text shadow-sm transition-colors duration-fast ease-standard hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-60"
    >
      {children}
    </button>
  );
}
