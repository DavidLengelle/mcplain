"use client";

import { useTranslations } from "next-intl";
import { type ReactNode, useEffect, useRef, useState } from "react";

import type { Coverage, CoverageItem, VerdictColor } from "@/lib/analysis";

import { EngineText } from "../engine-text";
import { RawText } from "../raw-text";

export const COVERAGE_HEADING_ID = "coverage-heading";
export const COVERAGE_LIST_ID = "coverage-not-checked";
export const COVERAGE_SHOWN = 3;

function conclusionCode(color: VerdictColor): string {
  if (color === "gray") {
    return "coverage.nothing_found";
  }
  return "coverage.partial_verdict";
}

function hasCode(item: CoverageItem): boolean {
  return item.snippet !== null && item.snippet !== "";
}

function placeOf(item: CoverageItem): string | null {
  if (item.file === null) {
    return null;
  }
  if (item.line === null) {
    return item.file;
  }
  return `${item.file}:${item.line}`;
}

function Panel({ label, testId, children }: { label: string; testId: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-2xl bg-panel px-[22px] py-5" data-coverage-part={testId}>
      <p className="font-condensed text-sm font-semibold tracking-[0.1em] text-accent">{label}</p>
      {children}
    </div>
  );
}

function reasonParams(item: CoverageItem): Record<string, string> {
  if (item.count === null) {
    return {};
  }
  return { count: String(item.count) };
}

function NotCheckedItem({ item, first }: { item: CoverageItem; first: boolean }) {
  const place = placeOf(item);

  return (
    <li
      className="border-t border-line py-3 first:border-t-0 first:pt-0 last:pb-0"
      data-coverage-item={item.kind}
      data-first-revealed={first || undefined}
      tabIndex={-1}
    >
      <p className="text-base leading-normal">
        <strong className="font-semibold">
          <EngineText code={`coverage.kind.${item.kind}`} />
        </strong>
        {item.name !== null && (
          <>
            {" "}
            <span className="font-mono text-[15px] [overflow-wrap:anywhere]">
              <RawText value={item.name} limit={120} />
            </span>
          </>
        )}
      </p>
      <p className="mt-0.5 text-base leading-normal text-ink2">
        <EngineText code={`coverage.reason.${item.reason}`} params={reasonParams(item)} />
      </p>
      {place !== null && (
        <code className="mt-1.5 inline-block max-w-full rounded-md bg-code-bg px-2 py-0.5 text-[13px] text-ink [overflow-wrap:anywhere]">
          <RawText value={place} limit={200} />
        </code>
      )}
    </li>
  );
}

function NotCheckedList({ coverage }: { coverage: Coverage }) {
  const t = useTranslations("coverage");
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  const items = coverage.not_checked;
  const folded = Math.max(items.length - COVERAGE_SHOWN, 0);
  const more = coverage.not_checked_count - items.length;
  const withCode = items.some((item) => hasCode(item));
  let shown = items;
  let label = t("showLess");
  if (!open) {
    shown = items.slice(0, COVERAGE_SHOWN);
    label = t("showMore", { count: folded });
  }

  useEffect(() => {
    if (open) {
      list.current?.querySelector<HTMLElement>("[data-first-revealed]")?.focus();
    }
  }, [open]);

  return (
    <>
      <p className="mt-2 text-lg leading-[1.45]" data-coverage-total="">
        {t("total", { count: coverage.not_checked_count })}
      </p>
      <ul id={COVERAGE_LIST_ID} ref={list} className="mt-3">
        {shown.map((item, index) => (
          <NotCheckedItem key={`${item.kind}-${index}`} item={item} first={index === COVERAGE_SHOWN} />
        ))}
      </ul>
      {more > 0 && (open || folded === 0) && (
        <p className="mt-3 text-sm text-ink2">
          <EngineText code="coverage.more" params={{ count: String(more) }} />
        </p>
      )}
      {folded > 0 && (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={COVERAGE_LIST_ID}
          onClick={() => setOpen(!open)}
          className="mt-3 inline-flex min-h-11 cursor-pointer items-center rounded-[10px] border-[1.5px] border-btn-border px-3.5 py-2 text-sm font-medium"
        >
          {label}
        </button>
      )}
      {withCode && <p className="mt-3 text-sm text-ink2">{t("codeInDetails", { count: coverage.not_checked_count })}</p>}
    </>
  );
}

export function CoverageBlock({ coverage, color }: { coverage: Coverage; color: VerdictColor }) {
  const t = useTranslations("coverage");
  const counts = {
    followed: String(coverage.tools_followed),
    total: String(coverage.tools_total),
    read: String(coverage.files_read),
    files: String(coverage.files_total),
  };

  return (
    <section aria-labelledby={COVERAGE_HEADING_ID} data-coverage="">
      <h2 id={COVERAGE_HEADING_ID} className="mb-3.5 font-condensed text-2xl font-bold tracking-[0.08em]">
        {t("heading")}
      </h2>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,320px),1fr))] items-start gap-3.5">
        <Panel label={t("checkedLabel")} testId="checked">
          <p className="mt-2 text-lg leading-[1.45]">
            <EngineText code="coverage.checked" params={counts} />
          </p>
          <p className="mt-2 text-lg leading-[1.45]">
            <EngineText code={conclusionCode(color)} />
          </p>
        </Panel>
        <Panel label={t("notCheckedLabel")} testId="not-checked">
          <NotCheckedList coverage={coverage} />
        </Panel>
      </div>
    </section>
  );
}
