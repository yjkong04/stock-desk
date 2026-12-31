import { DISCLAIMER } from "@/lib/constants";

export function SiteFooter() {
  return (
    <footer className="mt-14 border-t border-rule py-6 text-sm text-mute">
      <p>{DISCLAIMER}</p>
    </footer>
  );
}
