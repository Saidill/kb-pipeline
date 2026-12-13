"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

const LINKS = [
  { href: "/", label: "Search" },
  { href: "/ingestion", label: "Ingestion" },
  { href: "/evals", label: "Evaluation" },
  { href: "/admin", label: "Admin" },
];

/** Page links that keep the selected role when switching pages. */
export function Nav() {
  const pathname = usePathname();
  const role = useSearchParams().get("role");
  return (
    <nav className="flex gap-1">
      {LINKS.map((link) => {
        const active = pathname === link.href;
        return (
          <Link
            key={link.href}
            href={role ? `${link.href}?role=${role}` : link.href}
            className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
              active ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            {link.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function NavFallback() {
  return (
    <nav className="flex gap-1">
      {LINKS.map((link) => (
        <span key={link.href} className="px-3 py-1.5 text-sm font-medium text-slate-400">
          {link.label}
        </span>
      ))}
    </nav>
  );
}
