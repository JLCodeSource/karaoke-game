// What to show for something a try block caught (a thrown value need not be an Error).

export function describeError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/** The `detail` text of a failed API response, or null when the body is not JSON or the detail is not text. */
export async function responseDetail(res: Response): Promise<string | null> {
  const detail: unknown = await res.json().then((j: { detail?: unknown }) => j.detail, () => null);
  return typeof detail === "string" ? detail : null;
}

/** Throw the error a page shows when the server refused: "Could not save the recording (413)". */
export function ensureOk(res: Response, doing: string): void {
  if (!res.ok) throw new Error(`Could not ${doing} (${res.status})`);
}
