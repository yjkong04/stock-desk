import Link from "next/link";

export function SiteHeader() {
  return (
    <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b-2 border-ink pb-3">
      <Link href="/" className="font-display text-2xl font-bold tracking-tight">
        StockDesk
      </Link>
      <nav className="flex gap-5 text-sm font-medium">
        <Link className="py-2 hover:text-accent" href="/">Today</Link>
        <Link className="py-2 hover:text-accent" href="/practice">Practice</Link>
        <Link className="py-2 hover:text-accent" href="/scoreboard">Scoreboard</Link>
      </nav>
    </header>
  );
}
