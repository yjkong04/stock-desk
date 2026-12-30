import type { Metadata } from "next";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { DISCLAIMER, HOOK } from "@/lib/constants";
import "./globals.css";

export const metadata: Metadata = {
  title: "StockDesk — Are you smarter than the S&P 500?",
  description: `${HOOK} ${DISCLAIMER}`,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link
          href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&family=Source+Serif+4:opsz,wght@8..60,500;8..60,600;8..60,700&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-screen antialiased">
        <div className="mx-auto max-w-3xl px-4 py-8 md:px-6">
          <SiteHeader />
          <main className="mt-8">{children}</main>
          <SiteFooter />
        </div>
      </body>
    </html>
  );
}
