"use client";

export default function ErrorPage() {
  return (
    <section className="panel">
      <h1 className="font-display text-2xl font-semibold">This page didn&apos;t load</h1>
      <p className="mt-2 text-mute">Something went wrong on our side. Try again in a moment.</p>
      <button type="button" className="btn mt-4" onClick={() => window.location.reload()}>Try again</button>
    </section>
  );
}
