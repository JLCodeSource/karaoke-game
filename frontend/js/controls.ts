// The controls of a playing page, shared with the phone remote (stub).

export type Role = "anyone" | "singer" | "host";
export type ControlKind = "button" | "toggle" | "level" | "choice";
export type ControlValue = boolean | number | string;

export interface Control {
  id: string;
  label: string;
  role: Role;
  kind: ControlKind;
}

export type ControlId = string;

export interface ControlMessage {
  type: "control";
  id: ControlId;
  value?: ControlValue;
}

export const CONTROLS: readonly Control[] = [];

export function controlsFor(_role: Role): Control[] {
  return [];
}

export function controlMessage(_id: ControlId, _value?: ControlValue): ControlMessage | null {
  return null;
}

export function parseControl(_data: unknown): ControlMessage | null {
  return null;
}
