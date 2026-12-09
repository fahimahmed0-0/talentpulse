import type { SyncMetaPayload } from "@/types/market";

interface AttributionFooterProps {
  syncMeta: SyncMetaPayload;
}

export function AttributionFooter({ syncMeta }: AttributionFooterProps) {
  const attributions = syncMeta.attributions ?? [];

  return (
    <footer className="mt-auto border-t border-border/60 bg-card/40">
      <div className="mx-auto flex max-w-7xl flex-col gap-2 px-4 py-4 text-xs text-muted-foreground sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-medium text-foreground">Data & Taxonomy Attribution:</span>
          {attributions.map((item) => (
            <a
              key={item.name}
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="underline decoration-border underline-offset-4 hover:text-foreground"
            >
              {item.name}
            </a>
          ))}
          <a
            href="https://www.onetcenter.org/database.html"
            target="_blank"
            rel="noreferrer"
            className="underline decoration-border underline-offset-4 hover:text-foreground"
          >
            O*NET 31.0 (CC BY 4.0)
          </a>
          <a
            href="https://esco.ec.europa.eu/"
            target="_blank"
            rel="noreferrer"
            className="underline decoration-border underline-offset-4 hover:text-foreground"
          >
            EU ESCO
          </a>
          <a
            href="https://www.frankfurter.app/"
            target="_blank"
            rel="noreferrer"
            className="underline decoration-border underline-offset-4 hover:text-foreground"
          >
            Frankfurter / ECB FX
          </a>
        </div>
        <p className="text-[11px]">
          Public derived metrics only · Full job descriptions excluded · Nominal FX (not PPP)
        </p>
      </div>
    </footer>
  );
}
