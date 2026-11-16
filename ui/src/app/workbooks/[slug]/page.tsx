"use client";

import { use } from "react";

import { WorkbookEditor } from "@/app/workbooks/[slug]/workbook";

export default function WorkbookPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  return <WorkbookEditor slug={slug} />;
}
