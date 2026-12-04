"use client";

import { MessageCircleQuestion } from "lucide-react";
import type { AskFocus } from "../lib/api";
import { useCompany } from "./CompanyContext";

/** Opens the Ask panel about the thing this button sits beside. With `question`, that question is asked at once. */
export function AskAbout({ focus, question, children = "Ask about this", className = "" }: { focus: AskFocus; question?: string; children?: React.ReactNode; className?: string }) {
  const { ask } = useCompany();
  return (
    <button onClick={() => ask(focus, question)}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-line px-2 py-1 text-[12.5px] font-medium text-muted hover:border-rule hover:text-ink ${className}`}>
      <MessageCircleQuestion aria-hidden className="size-3.5" />{children}
    </button>
  );
}
