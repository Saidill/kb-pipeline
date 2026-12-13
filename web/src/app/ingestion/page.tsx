import { Suspense } from "react";

import { IngestionView } from "@/components/ingestion/IngestionView";
import { Loading } from "@/components/ui";

export default function IngestionPage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Ingestion</h1>
        <p className="text-sm text-slate-500">
          Status setiap sumber dan setiap item yang dibuang atau diperbaiki beserta alasannya.
          Diperbarui otomatis saat <code className="text-xs">kb ingest</code> atau{" "}
          <code className="text-xs">kb refresh</code> berjalan.
        </p>
      </div>
      <Suspense fallback={<Loading />}>
        <IngestionView />
      </Suspense>
    </div>
  );
}
