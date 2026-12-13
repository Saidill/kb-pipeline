import { Suspense } from "react";

import { EvalsView } from "@/components/evals/EvalsView";
import { Loading } from "@/components/ui";

export default function EvalsPage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Evaluation</h1>
        <p className="text-sm text-slate-500">
          Bandingkan konfigurasi pencarian, ikuti metrik antar eksperimen, dan buka query yang
          gagal langsung di Search. Diperbarui otomatis saat <code className="text-xs">kb eval</code>{" "}
          berjalan.
        </p>
      </div>
      <Suspense fallback={<Loading />}>
        <EvalsView />
      </Suspense>
    </div>
  );
}
