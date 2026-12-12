# Running a karaoke night

One screen shows the night, and phones run it. Nobody needs to touch the TV after the first press.

- **The TV** opens `tv.html`: who is singing and the song, the next few turns, the live score while someone sings,
  and the address phones use for the remote. It plays each song with the piano roll and lyrics, and moves on to the
  next turn when the song ends (after a few seconds on the final score) or when a phone skips it.
- **The remote** opens `remote.html` on any phone: search the library and add a song for the names you type
  (on a signed-in phone your own name is filled in; blank means anyone; the fair rotation box puts each singer's turn where nobody gets a second go before everyone
  has had one), skip the turn being sung, move waiting turns earlier or later, and remove them. Every screen sees
  every change at once: the TV and the phones follow the shared queue live, the same one the player's own queue box
  uses ([API](api.md#singing-queue-postgres)).
  For the first half minute of a turn with one singer, other phones show **Join as duet**, which adds the name in
  their *Who sings* box (a signed-in phone joins under its own).
  **Take over** asks for the turn instead: the phone that queued it is asked, and chooses **Allow** or **No**.

## Set up

1. Start the game and add some songs (see the [README](../README.md#quick-start)).
2. On the computer that is plugged into the TV, open `http://<laptop address>:8000/tv.html` and make the tab full
   screen. Open it by the laptop's LAN address, not `localhost`, so the address shown for the remote works for
   phones too (see [phones and HTTPS](https.md#the-phone-link-and-qr-code): `KARAOKE_HOST`
   in `.env` sets it).
3. Sign in on the TV as a host (the account page, with the authenticator code or a passkey; the session lasts 30
   days). Only then do signed-in singers' scores reach their accounts and performance videos get kept. Without a host
   the night still runs and the night's board counts everyone, as guests, and the TV says so.
4. Press **Start the night** once. Browsers will not let a page make sound until someone has pressed something.
   To have no press at all, start Chrome with `--autoplay-policy=no-user-gesture-required` (for example
   `google-chrome --kiosk --autoplay-policy=no-user-gesture-required http://<laptop address>:8000/tv.html`); the
   page then starts by itself.
5. Phones on the same Wi-Fi scan the QR code the TV shows (on its side panel, and on the **Start the night** screen) or
   type the address under it (`http://<laptop address>:8000/remote.html`). The remote
   uses no microphone, so plain HTTP is fine.
6. Add songs. Press the big button on the remote (**Start the first turn**) to begin; after that the TV carries on
   by itself. While a song is playing the big button says **Skip to the next turn** and needs a second tap, so a
   press in a pocket cannot cut a song short.

## Singing

Before starting the microphone, the phone page offers a sign-in (name and password, a passkey, or a new account), so
scores and recordings land on the singer's account; the phone stays signed in. A guest just starts the microphone.
The box offers the last five names used on that phone (names only: the password or passkey is still needed), and
**Forget these names** clears them.

The singer's voice reaches the TV the way it does for the player: the TV's song frame shows the phone QR code
("Use phone"; scan it, tap Start microphone). The microphone needs HTTPS on the phone: see [https.md](https.md).
The score is shown big on the TV while the singer sings, and the final score stays up before the next turn.

Before each turn the TV shows who is next, what they will sing and whether their phone's microphone is connected, and
counts down from 10 (from 3 once it is). The song starts at zero with or without a microphone; **Enter** on the TV's
keyboard starts it at once.

To sing hands-free, plug a clip mic or headset into the phone: the page picks it by itself, and the **Microphone**
list changes it (the phone remembers the choice). A USB-C clip mic sounds best; a Bluetooth headset's mic records
at call quality, with extra delay.

### The remote's address and QR code

The server works the address out (`GET /api/v1/phone/remote`) from what is really served, the way the phone link
does: `KARAOKE_HOST` (else the address the TV was opened by, else the laptop's LAN address), and `https` on
`HTTPS_PORT` only when `KARAOKE_HTTPS` is on, that is, when the Caddy `https` profile runs (see [https.md](https.md)).
Without it the TV shows the plain address, and says that phones need HTTPS to use the microphone and camera; the plain
link still opens the remote. The QR code is an SVG the server makes with segno, so the page has no QR code of its own.
With Caddy running, `http://<laptop address>:8088/` (`HTTP_PORT`, default 8088) redirects to `https://<laptop address>:8443/`
(`HTTPS_PORT`), keeping the port.

## The singer's camera on the TV

The singer can also put their face on the TV. Once the phone is connected its page offers **Turn camera on** and
**Use back camera** (or front). The camera is off until the singer turns it on, and they can turn it off or flip it
at any time without the microphone dropping.

- The video goes from the phone straight to the TV over the same phone link as the voice, on your own network. Nothing
  is sent anywhere else, and nothing is recorded: the player (scoring and the recorded take) only ever gets the audio.
- The TV has a **Singer's video** setting, in the host panel (see below): *in a box at the top of the notes* (the default: top left, over notes
  already sung, never the lyrics), *dimmed behind the song*, or *off*. On a keyboard, press **V** to cycle through them. The choice is
  remembered in that browser.
- If the camera cannot start (the phone says why), or the video cannot play, the TV carries on with the voice only and
  the song is not interrupted. Each new turn starts without the last singer's video.

## The join code and the host panel

The party screen's sidebar always shows one QR code, the remote's, so a guest who arrives late can scan it too.
The controls that need a mouse or keyboard are in a host panel, hidden until someone at the TV moves the pointer or
presses a key other than the song's (**H** opens and closes it, **Escape** closes it): the singer's video, a code for
one singer's phone, and **Leave party mode**. It goes 5 seconds after the last input.

## Options on the TV address

- `?results=N`: seconds the final score stays up before the next turn (default 8).
- `?handover=N`: seconds the screen between turns counts down (default 10; 0 starts each turn at once).
- `?video=box|background|off`: where the singer's video shows (it overrides the remembered choice).
- `?fakemic=1`: a pretend singer instead of a microphone, to try the night out alone.
- `?debug=pitch`: passed on to the player (see [testing.md](testing.md)).
