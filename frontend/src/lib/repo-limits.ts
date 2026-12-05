/** Canonical repository field limits — kept in sync with backend/app/schemas/repositories.py. */
export const REPO_SLUG_MIN = 2;
export const REPO_SLUG_MAX = 39;
export const REPO_DISPLAY_NAME_MIN = 1;
export const REPO_DISPLAY_NAME_MAX = 64;
export const REPO_DESCRIPTION_MAX = 280;

/** Lowercase letters, digits, and single internal hyphens (mirrors backend validate_slug). */
export const REPO_SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export function charCountState(
  length: number,
  max: number,
): "over" | "near" | undefined {
  if (length > max) return "over";
  if (length >= Math.floor(max * 0.9)) return "near";
  return undefined;
}
