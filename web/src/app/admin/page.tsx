import { Suspense } from "react";

import { AdminView } from "@/components/admin/AdminView";
import { Loading } from "@/components/ui";

export default function AdminPage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Admin</h1>
        <p className="text-sm text-slate-500">
          Jalankan operasi pipeline dari browser: reset data, ingest, refresh, dan eval. Sama
          persis dengan perintah <code className="text-xs">kb</code> di terminal.
        </p>
      </div>
      <Suspense fallback={<Loading />}>
        <AdminView />
      </Suspense>
    </div>
  );
}
