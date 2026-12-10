// The controls of a playing page (pure: no DOM). The one list the playing page draws from and the phone remote mirrors:
// import it, never redefine it. A phone sends a control as a ControlMessage over the night's phone room.

/** The least a person must be to use a control: anyone, the singer of the turn, or a host. */
export type Role = "anyone" | "singer" | "host";
/** button: no value; toggle: on or off; level: 0 to 1; choice: the id of one option. */
export type ControlKind = "button" | "toggle" | "level" | "choice";
export type ControlValue = boolean | number | string;

export interface Control {
  id: string;
  label: string;
  role: Role;
  kind: ControlKind;
}

export const CONTROLS = [
  { id: "play", label: "Play", role: "singer", kind: "button" },
  { id: "pause", label: "Pause", role: "singer", kind: "button" },
  { id: "back5", label: "Back 5 s", role: "singer", kind: "button" },
  { id: "forward5", label: "Forward 5 s", role: "singer", kind: "button" },
  { id: "vocals", label: "Vocals", role: "singer", kind: "toggle" },
  { id: "vocalsLevel", label: "Vocals level", role: "singer", kind: "level" },
  { id: "voiceLevel", label: "Voice level", role: "singer", kind: "level" },
  { id: "backingLevel", label: "Music level", role: "anyone", kind: "level" },
  { id: "scene", label: "Background", role: "anyone", kind: "choice" },
  { id: "next", label: "Next turn", role: "anyone", kind: "button" },
  { id: "skip", label: "Skip", role: "anyone", kind: "button" },
] as const satisfies readonly Control[];

export type ControlId = (typeof CONTROLS)[number]["id"];

export interface ControlMessage {
  type: "control";
  id: ControlId;
  value?: ControlValue;
}

const RANK: Record<Role, number> = { anyone: 0, singer: 1, host: 2 };

/** The controls a person with this role may use, in the list's order. */
export function controlsFor(role: Role): Control[] {
  return CONTROLS.filter((control) => RANK[control.role] <= RANK[role]);
}

const FITS: Record<ControlKind, (value: unknown) => boolean> = {
  button: (value) => value === undefined,
  toggle: (value) => typeof value === "boolean",
  level: (value) => typeof value === "number" && value >= 0 && value <= 1,
  choice: (value) => typeof value === "string" && value !== "",
};

export function controlMessage(id: ControlId, value?: ControlValue): ControlMessage {
  return value === undefined ? { type: "control", id } : { type: "control", id, value };
}

/** The control a received message asks for, or null for anything else. */
export function parseControl(data: unknown): ControlMessage | null {
  if (typeof data !== "object" || data === null) return null;
  const { type, id, value } = data as Record<string, unknown>;
  const control = CONTROLS.find((c) => c.id === id);
  if (type !== "control" || !control || !FITS[control.kind](value)) return null;
  return controlMessage(control.id, value as ControlValue | undefined);
}
