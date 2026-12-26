import { useState } from "react";

const base =
  "inline-flex h-11 shrink-0 items-center justify-center rounded-[10px] px-4.5 text-sm font-semibold whitespace-nowrap transition-colors disabled:cursor-default disabled:opacity-50";

export const button = {
  main: `${base} bg-tape text-tape-ink enabled:hover:bg-tape-strong`,
  solid: `${base} bg-ink text-page hover:opacity-85`,
  quiet: `${base} border border-line enabled:hover:border-soft`,
  danger: `${base} border border-bad text-bad enabled:hover:bg-bad enabled:hover:text-page`,
  icon: "inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-soft transition-colors hover:bg-fill hover:text-ink disabled:cursor-default disabled:opacity-50",
};

const PATHS = {
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
  moon: "M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7Z",
  close: "M6 6l12 12M18 6 6 18",
  save: "M12 4v11M7 10.5l5 5 5-5M5 20h14",
  trash: "M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13",
  again: "M20 11a8 8 0 1 0-2.3 6M20 5v6h-6",
};

export function Icon({ name }: { name: keyof typeof PATHS }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className="size-5"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}

export function IconButton({
  icon,
  label,
  onClick,
  disabled,
}: {
  icon: keyof typeof PATHS;
  label: string;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className={button.icon}
    >
      <Icon name={icon} />
    </button>
  );
}

export function Thumbnail({ src, className }: { src: string | null; className: string }) {
  const [broken, setBroken] = useState(false);
  return (
    <div className={`aspect-video shrink-0 overflow-hidden bg-fill ${className}`}>
      {src && !broken && (
        <img
          src={src}
          alt=""
          referrerPolicy="no-referrer"
          onError={() => setBroken(true)}
          className="size-full object-cover"
        />
      )}
    </div>
  );
}
