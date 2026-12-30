import type { Metadata } from "next";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { DISCLAIMER, HOOK } from "@/lib/constants";
import "./globals.css";

export const metadata: Metadata = {
  title: `StockDesk — ${HOOK}`,
  description: `${HOOK} ${DISCLAIMER}`,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans antialiased">
        <div className="mx-auto max-w-3xl px-4 py-6 sm:px-6">
          <SiteHeader />
          <main className="mt-8">{children}</main>
          <SiteFooter />
        </div>
      </body>
    </html>
  );
}
