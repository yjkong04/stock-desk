import { route } from "@/lib/http";
import { newRound, settlePractice } from "@/lib/practice";

export const dynamic = "force-dynamic";
export const GET = route("practice", 60, () => newRound());
export const POST = route("practice-pick", 60, ({ body }) => ({ ok: true, result: settlePractice(body) }));
