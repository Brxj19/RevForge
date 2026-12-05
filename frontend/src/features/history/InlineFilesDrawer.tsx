import {
  batch,
  createEffect,
  createSignal,
  For,
  Match,
  on,
  onCleanup,
  Show,
  Switch,
} from "solid-js";
import type { ChangesetSummary } from "~/lib/api";
import { ChangeBadge, changeKindOf } from "~/ui/DiffStat";
import { Hash } from "~/ui/Hash";
import { IconButton } from "~/ui/IconButton";
import { FileIcon } from "~/ui/icons";
import { Skeleton } from "~/ui/Skeleton";
import {
  browsePath,
  changesetPath,
  detailErrorText,
  isMerge,
  messageBody,
  withDetail,
} from "./format";
import { FileStat } from "./FileStat";
import { createChangesetDetailQuery } from "./queries";
import styles from "./history.module.css";

const ANIM_MS = 200;
const MAX_SKELETON_ROWS = 8;
const SCROLL_MARGIN = 16;

function splitFilePath(path: string): { name: string; dir: string } {
  const slash = path.lastIndexOf("/");
  if (slash < 0) return { name: path, dir: "" };
  return { name: path.slice(slash + 1), dir: path.slice(0, slash) };
}

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function easeOutCubic(t: number): number {
  return 1 - (1 - t) ** 3;
}

/**
 * Inline changed-files drawer expanded directly underneath a clicked history row (VS Code Git Graph
 * style). Animates its height in lockstep with `onHeightChange` (same animation frame) so the
 * branch graph SVG stretches smoothly with zero dot jitter, pre-sizes skeleton rows to match the
 * known file count, and smoothly scrolls the pane when expanding a row near the bottom.
 */
export function InlineFilesDrawer(props: {
  org: string;
  repo: string;
  base: string;
  node: string;
  summary?: ChangesetSummary;
  settleMs?: number;
  closing?: boolean;
  getScrollContainer?: () => HTMLElement | undefined;
  getAnchorRow?: () => HTMLElement | undefined;
  onSelect: (node: string) => void;
  onClose: () => void;
  onClosed?: () => void;
  onHeightChange: (height: number) => void;
}) {
  const [fetchNode, setFetchNode] = createSignal("");
  createEffect(
    on(
      () => [props.node, props.settleMs ?? 0] as const,
      ([n, ms]) => {
        if (!ms) return setFetchNode(n);
        const t = setTimeout(() => setFetchNode(n), ms);
        onCleanup(() => clearTimeout(t));
      },
    ),
  );
  const settled = () => fetchNode() === props.node;
  const detail = createChangesetDetailQuery(
    () => props.org,
    () => props.repo,
    fetchNode,
  );
  const loaded = () =>
    settled() && detail.isSuccess ? detail.data : undefined;
  const pending = () => !settled() || detail.isPending;
  const failed = () => settled() && detail.isError;
  const cs = () => withDetail(props.summary, loaded());
  const body = () => {
    const item = cs();
    return item ? messageBody(item.message) : "";
  };
  const isMergeCommit = () => {
    const item = cs();
    return Boolean(item && isMerge(item));
  };
  const skeletonRows = () => {
    const count = props.summary?.files_changed_count_when_available ?? 2;
    const n = Math.max(1, Math.min(count, MAX_SKELETON_ROWS));
    return Array.from({ length: n }, (_, i) => `${58 - (i % 3) * 10}%`);
  };

  const [height, setHeight] = createSignal<number | null>(0);
  const [progress, setProgress] = createSignal(0);

  let rootEl: HTMLDivElement | undefined;
  let innerEl: HTMLDivElement | undefined;
  let currentH = 0;
  let currentOpacity = 0;
  let targetH = 0;
  let hasAnimatedOnce = false;
  let rafId = 0;

  const ensureVisible = () => {
    const el = rootEl;
    const container = props.getScrollContainer?.();
    if (
      !el ||
      !container ||
      typeof container.getBoundingClientRect !== "function"
    )
      return;
    const cRect = container.getBoundingClientRect();
    const dRect = el.getBoundingClientRect();
    if (cRect.height <= 0) return;
    const overflowBottom = dRect.bottom + SCROLL_MARGIN - cRect.bottom;
    if (overflowBottom <= 0) return;
    const anchor = props.getAnchorRow?.();
    const maxDelta = anchor
      ? Math.max(0, anchor.getBoundingClientRect().top - cRect.top - 8)
      : overflowBottom;
    const delta = Math.min(overflowBottom, maxDelta);
    if (delta > 0.5) {
      container.scrollTop += delta;
    }
  };

  const commitHeight = (
    h: number,
    opacityProgress: number,
    scrollIntoView: boolean,
  ) => {
    currentH = h;
    currentOpacity = opacityProgress;
    batch(() => {
      setHeight(h);
      setProgress(opacityProgress);
      props.onHeightChange(h);
    });
    if (scrollIntoView) ensureVisible();
  };

  const animateTo = (nextTarget: number) => {
    const roundedTarget = Math.round(nextTarget);
    if (roundedTarget <= 0) {
      // Non-layout environment (e.g. jsdom): let content render naturally at height: auto.
      if (rafId) cancelAnimationFrame(rafId);
      rafId = 0;
      currentH = 0;
      currentOpacity = 1;
      targetH = 0;
      batch(() => {
        setHeight(null);
        setProgress(1);
        props.onHeightChange(0);
      });
      return;
    }
    if (roundedTarget === targetH && (rafId !== 0 || currentH === targetH)) {
      return;
    }
    targetH = roundedTarget;

    if (prefersReducedMotion() || typeof requestAnimationFrame !== "function") {
      if (rafId) cancelAnimationFrame(rafId);
      rafId = 0;
      hasAnimatedOnce = true;
      commitHeight(targetH, 1, true);
      return;
    }

    if (rafId) cancelAnimationFrame(rafId);
    const startH = currentH;
    const deltaH = targetH - startH;
    const initialOpacity = currentOpacity;
    const duration = hasAnimatedOnce ? 140 : ANIM_MS;
    const startTime = performance.now();
    const isInitialOpen = !hasAnimatedOnce;
    hasAnimatedOnce = true;

    if (isInitialOpen && startH === 0) {
      commitHeight(0, 0, false);
    }

    const tick = (now: number) => {
      const raw = Math.min(1, (now - startTime) / duration);
      const eased = easeOutCubic(raw);
      const next = raw >= 1 ? targetH : startH + deltaH * eased;
      const nextOpacity =
        raw >= 1 ? 1 : initialOpacity + (1 - initialOpacity) * eased;
      commitHeight(next, nextOpacity, true);
      if (raw < 1) {
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    };
    rafId = requestAnimationFrame(tick);
  };

  const animateClose = () => {
    if (rafId) cancelAnimationFrame(rafId);
    rafId = 0;
    targetH = 0;

    if (
      currentH <= 0 ||
      prefersReducedMotion() ||
      typeof requestAnimationFrame !== "function"
    ) {
      commitHeight(0, 0, false);
      props.onClosed?.();
      return;
    }

    const startH = currentH;
    const initialOpacity = currentOpacity;
    const startTime = performance.now();

    const tick = (now: number) => {
      const raw = Math.min(1, (now - startTime) / ANIM_MS);
      const eased = easeOutCubic(raw);
      const next = raw >= 1 ? 0 : startH * (1 - eased);
      const nextOpacity = raw >= 1 ? 0 : initialOpacity * (1 - eased);
      commitHeight(next, nextOpacity, false);
      if (raw < 1) {
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = 0;
        props.onClosed?.();
      }
    };
    rafId = requestAnimationFrame(tick);
  };

  createEffect(() => {
    const inner = innerEl;
    if (!inner) return;

    const measure = () => {
      if (props.closing) return;
      // Include the drawer's 1px bottom border so the SVG shift matches exact DOM layout.
      const h = inner.offsetHeight + 1;
      animateTo(inner.offsetHeight > 0 ? h : 0);
    };

    measure();

    if (typeof ResizeObserver === "undefined") {
      onCleanup(() => {
        if (rafId) cancelAnimationFrame(rafId);
        props.onHeightChange(0);
      });
      return;
    }

    const ro = new ResizeObserver(() => {
      measure();
    });
    ro.observe(inner);

    onCleanup(() => {
      ro.disconnect();
      if (rafId) cancelAnimationFrame(rafId);
      props.onHeightChange(0);
    });
  });

  createEffect(
    on(
      () => Boolean(props.closing),
      (isClosing) => {
        if (isClosing) {
          animateClose();
        } else if (innerEl && innerEl.offsetHeight > 0) {
          animateTo(innerEl.offsetHeight + 1);
        }
      },
      { defer: true },
    ),
  );

  return (
    <div
      ref={(el) => (rootEl = el)}
      class={styles.expanded}
      style={{
        height: height() === null ? undefined : `${height()}px`,
      }}
      role="region"
      aria-label="Changeset details"
      data-testid="inline-files-drawer"
    >
      <div
        ref={(el) => (innerEl = el)}
        class={styles.expandedInner}
        style={{ opacity: progress() }}
      >
        <span class={styles.gutter} aria-hidden="true" />
        <div class={styles.expandedBody}>
          <Show when={body()}>
            {(b) => <p class={styles.expandedMsg}>{b()}</p>}
          </Show>

          <Switch>
            <Match when={pending()}>
              <ul
                class={styles.inlineFiles}
                aria-label="Loading files"
                aria-busy="true"
              >
                <For each={skeletonRows()}>
                  {(w) => (
                    <li class={styles.inlineFileSkeleton}>
                      <Skeleton width="16px" height={14} radius={3} />
                      <Skeleton width={w} height={12} radius={3} />
                    </li>
                  )}
                </For>
              </ul>
            </Match>
            <Match when={failed()}>
              <p class={styles.expandedStatus} role="status">
                Couldn't load the changed files. {detailErrorText(detail.error)}
              </p>
            </Match>
            <Match when={(loaded()?.changed_files.length ?? 0) === 0}>
              <p class={styles.expandedStatus}>
                {isMergeCommit()
                  ? "Clean merge — no files differ from the first parent."
                  : "This changeset doesn't change any files."}
              </p>
            </Match>
            <Match when={loaded()}>
              {(d) => (
                <ul class={styles.inlineFiles} aria-label="Changed files">
                  <For each={d().changed_files}>
                    {(f) => {
                      const parts = () => splitFilePath(f.path);
                      return (
                        <li>
                          <a
                            href={changesetPath(props.base, props.node)}
                            class={styles.inlineFileLink}
                          >
                            <ChangeBadge kind={changeKindOf(f.status)} />
                            <FileIcon name={parts().name} />
                            <span class={styles.filePath} title={f.path}>
                              <span class={styles.fileName}>
                                {parts().name}
                              </span>
                              <Show when={parts().dir}>
                                <span class={styles.fileDir}>
                                  {parts().dir}
                                </span>
                              </Show>
                            </span>
                            <FileStat
                              binary={f.binary}
                              insertions={f.insertions}
                              deletions={f.deletions}
                            />
                          </a>
                        </li>
                      );
                    }}
                  </For>
                </ul>
              )}
            </Match>
          </Switch>

          <div class={styles.expandedFooter}>
            <div class={styles.expandedLinks}>
              <a
                class={styles.expandedAction}
                href={changesetPath(props.base, props.node)}
              >
                Open changeset
              </a>
              <span class={styles.sep} aria-hidden="true">
                ·
              </span>
              <a
                class={styles.expandedAction}
                href={browsePath(props.base, props.node)}
              >
                Browse files at this revision
              </a>
              <Show when={(cs()?.parents.length ?? 0) > 0}>
                <span class={styles.sep} aria-hidden="true">
                  ·
                </span>
                <span class={styles.expandedParents}>
                  <span class="muted">
                    {(cs()?.parents.length ?? 0) > 1 ? "Parents" : "Parent"}
                  </span>
                  <For each={cs()?.parents ?? []}>
                    {(p) => (
                      <button
                        type="button"
                        class={styles.parent}
                        onClick={() => props.onSelect(p)}
                        aria-label={`Select parent ${p.slice(0, 12)}`}
                      >
                        <Hash node={p} />
                      </button>
                    )}
                  </For>
                </span>
              </Show>
            </div>
            <IconButton
              icon="x"
              label="Close details"
              size="xs"
              onClick={() => props.onClose()}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
