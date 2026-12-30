import Link from "next/link";

export function SiteHeader() {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-rule pb-4">
      <div>
        <p className="font-display text-3xl tracking-tight text-ink md:text-4xl">StockDesk</p>
        <p className="mt-1 text-sm text-mute">Daily paper game · You vs Claude vs the S&P 500</p>
      </div>
      <nav className="flex gap-5 text-sm font-medium">
        <Link className="hover:text-accent" href="/">
          Today
        </Link>
        <Link className="hover:text-accent" href="/practice">
          Practice
        </Link>
        <Link className="hover:text-accent" href="/scoreboard">
          Scoreboard
        </Link>
      </nav>
    </header>
  );
}
