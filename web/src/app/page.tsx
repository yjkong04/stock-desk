import { PageView } from "@/components/PageView";
import { TodayClient } from "@/components/TodayClient";
import { getStore } from "@/lib/db";
import { pagePlayerId } from "@/lib/page-session";
import { getToday } from "@/lib/service";

export const dynamic = "force-dynamic";

export default async function Home() {
  const data = await getToday(getStore(), await pagePlayerId());
  return (
    <>
      <PageView path="/" />
      <TodayClient initial={data} />
    </>
  );
}
