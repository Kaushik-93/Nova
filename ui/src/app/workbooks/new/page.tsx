"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { ErrorState, Loading } from "@/components/states";
import { api } from "@/lib/api";
import type { ChartSpec } from "@/lib/charts";

/** The chart an Explore link carries, or null if there isn't one or it can't be read. */
function chartFrom(encoded: string | null): ChartSpec | null {
  if (!encoded) return null;
  try {
    const base64 = encoded.replace(/-/g, "+").replace(/_/g, "/");
    const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes)) as ChartSpec;
  } catch {
    return null;
  }
}

/** Makes a workbook, from an answer's Explore link or empty, and opens it. */
function NewWorkbook() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return; // once, even when React runs effects twice in development
    started.current = true;
    const chart = chartFrom(params.get("chart"));
    api.createWorkbook(chart?.title ?? null, chart).then(({ slug }) => router.replace(`/workbooks/${slug}`))
      .catch((cause) => setError(cause.message));
  }, [params, router]);
  return error ? <div className="m-auto w-96 p-6"><ErrorState message={error} /></div> : <div className="m-auto p-6"><Loading label="Opening a workbook…" /></div>;
}

export default function NewWorkbookPage() {
  return <Suspense fallback={<Loading />}><NewWorkbook /></Suspense>;
}
