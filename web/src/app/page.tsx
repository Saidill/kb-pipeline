import { Suspense } from "react";

import { SearchView } from "@/components/search/SearchView";
import { Loading } from "@/components/ui";

export default function SearchPage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Search</h1>
        <p className="text-sm text-slate-500">
          Cari sebagai role tertentu, lihat versi yang berlaku, rincian skor, dan asal setiap hasil.
        </p>
      </div>
      <Suspense fallback={<Loading />}>
        <SearchView />
      </Suspense>
    </div>
  );
}
