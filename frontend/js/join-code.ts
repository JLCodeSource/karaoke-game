// A join code for one named singer: the room's phone link with their name to fill in (POST .../join-code).

export interface JoinCode {
  joinUrl: string;
  qrSvg: string;
}

/** The room's join link for `singer` and its QR code. It signs nobody in: the person does that on their own phone. */
export async function fetchJoinCode(room: { room: string; playerToken: string }, singer: string, fetchImpl: typeof fetch): Promise<JoinCode> {
  const response = await fetchImpl(`/api/v1/phone/rooms/${encodeURIComponent(room.room)}/join-code`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token: room.playerToken, singer }),
  });
  if (!response.ok) throw new Error(`Could not make a code (${response.status})`);
  const body = (await response.json()) as { join_url: string; qr_svg: string };
  return { joinUrl: body.join_url, qrSvg: body.qr_svg };
}
