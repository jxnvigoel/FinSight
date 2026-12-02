"use client";

import { ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { API } from "../lib/api";

export type Box = { bbox: number[]; key: string | number };

/** The original page, with a highlighter box over each figure in `boxes`. */
export function PageView({ docId, page, boxes, pages, onPage }: {
  docId: number; page: number; boxes: Box[]; pages?: number[]; onPage?: (p: number) => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState<number | null>(null);
  const [loaded, setLoaded] = useState<{ src: string; ok: boolean } | null>(null);
  const src = `${API}/documents/${docId}/pages/${page}.png`;
  const state = loaded?.src !== src ? "loading" : loaded.ok ? "ready" : "error";
  const first = boxes[0]?.bbox.join();

  useEffect(() => {
    const el = frame.current;
    const b = boxes[0]?.bbox;
    if (!el || !b || state !== "ready") return;
    const inner = el.firstElementChild as HTMLElement;
    el.scrollTo({
      left: ((b[0] + b[2]) / 2) * inner.offsetWidth - el.clientWidth / 2,
      top: ((b[1] + b[3]) / 2) * inner.offsetHeight - el.clientHeight / 2,
      behavior: "smooth",
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [first, state, zoom]);

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-lg border border-line bg-sunk">
      <div className="flex items-center gap-2 border-b border-line bg-panel px-3 py-1.5 text-[13px]">
        <span className="font-semibold">Page {page}</span>
        {pages && pages.length > 1 && onPage && (
          <span className="flex gap-1">
            {pages.map((p) => (
              <button key={p} onClick={() => onPage(p)} aria-pressed={p === page}
                className={`rounded px-1.5 ${p === page ? "bg-accent-soft font-semibold text-accent" : "text-muted hover:bg-sunk"}`}>{p}</button>
            ))}
          </span>
        )}
        <span className="ml-auto flex items-center gap-1 text-muted">
          <button aria-label="Zoom out" className="rounded p-1 hover:bg-sunk" onClick={() => setZoom((z) => Math.max(0.6, (z ?? 1) - 0.3))}><ZoomOut className="size-4" /></button>
          <button aria-label="Zoom in" className="rounded p-1 hover:bg-sunk" onClick={() => setZoom((z) => Math.min(4, (z ?? 1) + 0.3))}><ZoomIn className="size-4" /></button>
        </span>
      </div>
      <div ref={frame} className="relative min-h-0 flex-1 overflow-auto">
        <div className="relative" style={{ width: `${(zoom ?? 1) * 100}%` }}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img key={src} src={src} alt={`Page ${page} of the report`} className="block w-full bg-white"
            onLoad={(e) => {
              const im = e.currentTarget;
              // A two-page spread is unreadable at full width, so start zoomed onto one half.
              if (zoom === null) setZoom(im.naturalWidth > 1.15 * im.naturalHeight ? 1.9 : 1);
              setLoaded({ src, ok: true });
            }}
            onError={() => setLoaded({ src, ok: false })} />
          {state === "ready" && boxes.map((b) => (
            <span key={b.key} className="marker pointer-events-none absolute" style={{
              left: `${b.bbox[0] * 100 - 0.25}%`, top: `${b.bbox[1] * 100 - 0.12}%`,
              width: `${(b.bbox[2] - b.bbox[0]) * 100 + 0.5}%`, height: `${(b.bbox[3] - b.bbox[1]) * 100 + 0.24}%`,
            }} />
          ))}
        </div>
        {state !== "ready" && (
          <p className="absolute inset-0 grid place-items-center text-muted">{state === "error" ? "This page could not be shown." : "Loading page…"}</p>
        )}
      </div>
    </div>
  );
}
