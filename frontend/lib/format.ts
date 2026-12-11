export const usd = (n: number | null | undefined, digits = 4) =>
  n == null ? "—" : `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: digits })}`;

export const num = (n: number | null | undefined) => (n == null ? "—" : n.toLocaleString());

export const dateTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";
