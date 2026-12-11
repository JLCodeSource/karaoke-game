// A join code for one named singer: the room's phone link with their name to fill in (POST .../join-code).

export interface JoinCode {
  joinUrl: string;
  qrSvg: string;
}

export async function fetchJoinCode(_room: { room: string; playerToken: string }, _singer: string, _fetchImpl: typeof fetch): Promise<JoinCode> {
  return { joinUrl: "", qrSvg: "" };
}
