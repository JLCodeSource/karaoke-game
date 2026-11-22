// What to show for something a try block caught (a thrown value need not be an Error).

export function describeError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
