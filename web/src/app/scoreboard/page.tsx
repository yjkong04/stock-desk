import { PageView } from "@/components/PageView";
import { Scoreboard } from "@/components/Scoreboard";
import { getStore } from "@/lib/db";
import { pagePlayerId } from "@/lib/page-session";
import { getLeaderboard } from "@/lib/service";

export const dynamic = "force-dynamic";

export default async function ScoreboardPage() {
  const data = await getLeaderboard(getStore(), await pagePlayerId());
  return (
    <>
      <PageView path="/scoreboard" />
      <Scoreboard data={data} />
    </>
  );
}
