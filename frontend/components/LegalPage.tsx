import { ReactNode } from "react";

/** Layout for the Terms and Privacy pages. `draft` shows a notice until the owner has approved the final text. */
export default function LegalPage({ title, updated, draft, children }: { title: string; updated: string; draft?: boolean; children: ReactNode }) {
  return (
    <article className="mx-auto max-w-3xl animate-fade-in pt-6">
      <h1 className="font-serif text-4xl italic text-cream">{title}</h1>
      <p className="mt-2 text-xs text-muted">Last updated {updated}</p>
      {draft && (
        <div className="mt-5 rounded-xl border border-amber/30 bg-amber/10 px-4 py-3 text-xs leading-relaxed text-amber">
          Draft: this text hasn&apos;t been reviewed for legal accuracy yet. Have it checked, or replace it, before Mindalgi is opened to the public.
        </div>
      )}
      <div className="legal mt-8 space-y-4 text-sm leading-relaxed text-soft [&_a]:text-teal [&_a]:underline [&_h2]:mt-8 [&_h2]:text-base [&_h2]:font-semibold [&_h2]:text-cream [&_li]:ml-5 [&_li]:list-disc [&_ul]:space-y-1">
        {children}
      </div>
    </article>
  );
}
