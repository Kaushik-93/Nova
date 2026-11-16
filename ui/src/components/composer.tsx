"use client";

import { ArrowUp } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** Where a question is typed. Enter sends; Shift+Enter starts a new line. */
export function Composer({ onSend, disabled, placeholder = "Ask a question about your data…", autoFocus, hint, className }: {
  onSend: (text: string) => void | Promise<void>;
  disabled?: boolean;
  placeholder?: string;
  autoFocus?: boolean;
  hint?: string;
  className?: string;
}) {
  const [text, setText] = useState("");
  const ready = text.trim().length > 0 && !disabled;
  const send = () => {
    if (!ready) return;
    const value = text.trim();
    setText("");
    void onSend(value);
  };
  return (
    <div className={cn("rounded-2xl border border-border bg-card p-2.5 shadow-raised focus-within:border-primary", className)}>
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} autoFocus={autoFocus} aria-label="Your question"
        placeholder={placeholder} maxLength={4000}
        className="w-full resize-none bg-transparent px-1.5 pt-0.5 text-sm leading-relaxed outline-none placeholder:text-muted-foreground"
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
      <div className="flex items-center gap-2">
        {hint && <span className="px-1.5 text-[11px] text-muted-foreground">{hint}</span>}
        <Button size="icon" className="ml-auto" aria-label="Send" disabled={!ready} onClick={send}><ArrowUp className="size-4" /></Button>
      </div>
    </div>
  );
}
