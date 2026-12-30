import { TodayClient } from "@/components/TodayClient";
import { getToday, ensurePlayer } from "@/lib/db";
import { cookies } from "next/headers";
import { PLAYER_COOKIE } from "@/lib/constants";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const jar = await cookies();
  const existing = jar.get(PLAYER_COOKIE)?.value;
  const player = ensurePlayer(existing);
  const initial = await getToday(player.id);

  // Fire-and-forget page_view is handled client-side-ish via a tiny server note;
  // events API remains available for explicit client posts.
  return <TodayClient initial={initial} />;
}
