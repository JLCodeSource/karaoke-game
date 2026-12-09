export interface FreshCodeOptions {
  /** Milliseconds since the epoch (default `Date.now`). */
  now?: () => number;
  /** Waits that many milliseconds (default a timer). */
  sleep?: (ms: number) => Promise<void>;
  /** The file holding the last step used, shared by every worker (default under the OS temp folder). */
  stateFile?: string;
}
export function totp(secret: string, step: number): string;
export function freshCode(secret: string, options?: FreshCodeOptions): Promise<string>;
