# HTTPS for phones

Browsers only let a page use the **microphone or camera on a secure page**: HTTPS, or `localhost` on the same
machine. The player works over plain HTTP on the computer running the game. A phone on your network opening
`http://192.168.1.50:8000` can load the page, but the browser will refuse the microphone. To sing from a phone you
need one of the options below.

The phone page opened from the player's QR code ("Use phone") is the usual reason to need this.

## The phone link and QR code

The "Use phone" link and QR code never point at `localhost` (a phone's own `localhost` is the phone). The host is,
in order:

1. `KARAOKE_HOST`, when set to something other than `localhost`.
2. The address you opened the player by. Open it at `http://192.168.101.101:8000` and phones get that address.
3. When the player is opened on `localhost`, this computer's LAN address (the one its default route uses).

Inside Docker the container only sees its own bridge address, not the laptop's, so step 3 cannot work there. **With
Docker, either open the player by the laptop's LAN address, or set `KARAOKE_HOST` in `.env`** (the one setup step).

The scheme and port are the player page's own (`http://<host>:8000`). With the `https` profile, set
`KARAOKE_HTTPS=1` as well: links are then `https://<host>:<HTTPS_PORT>` (port 443 is left out). A player opened
through Caddy (`https://<host>:8443`) keeps `https` and its port even without `KARAOKE_HTTPS`.

## Option 1: Caddy with its own certificate authority (built in)

```bash
# .env
KARAOKE_HOST=192.168.1.50     # the address phones use (or a name your network resolves)
KARAOKE_HTTPS=1               # phone links use https on HTTPS_PORT
CADDY_TLS=internal
HTTPS_PORT=8443
```

```bash
docker compose --profile https up -d
```

The game is then at `https://192.168.1.50:8443`. Caddy creates a small certificate authority of its own the first
time; each phone has to trust it once:

1. Copy the root certificate out (Caddy's folder belongs to its own user, uid 10001, so ask the container):
   `docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt karaoke-root.crt`
2. Get it onto the phone (AirDrop, email it to yourself, or serve it once on your network).
3. Install it:
   - **iPhone/iPad:** open the file, then *Settings → General → VPN & Device Management* to install the profile, then
     *Settings → General → About → Certificate Trust Settings* to switch on full trust for it.
   - **Android:** *Settings → Security → Encryption & credentials → Install a certificate → CA certificate*.
     Chrome trusts user-installed authorities.

Setting `KARAOKE_HOST` to an IP address works: browsers send no server name (SNI) for an IP, so the Caddyfile's global
`default_sni {$KARAOKE_HOST}` tells Caddy which certificate to serve. Without it, phones get a TLS "internal error".
(`tests/test_caddyfile.py` checks this against the real Caddy image.)

Keep the `caddy` data folder: if it is recreated, the authority changes and every phone has to install it again.
Only install this certificate on your own devices.

## Option 2: a real certificate with Let's Encrypt (for a public or commercial setup)

Set `KARAOKE_HOST` to a real domain name and `CADDY_TLS` to your email address. Caddy then gets a certificate that
every phone already trusts, with nothing to install. Let's Encrypt has to check that you control the name:

- **The name points at this machine and ports 80 and 443 are reachable from the internet:** it works as is (set
  `HTTP_PORT=80` and `HTTPS_PORT=443`).
- **A name that only works on your network** (for example `karaoke.example.org` pointing at `192.168.1.50`): use the
  DNS check instead. That needs a Caddy build with your DNS provider's plugin (`xcaddy build --with
  github.com/caddy-dns/<provider>`) and an API token. It is not set up here.

## Options for developers

- **USB to an Android phone:** `adb reverse tcp:8000 tcp:8000` makes the phone's own `localhost:8000` reach your
  computer. `localhost` counts as secure, so no certificate is needed. This is the quickest way to test.
- **A tunnel:** Cloudflare Tunnel, ngrok or Tailscale Funnel give a public HTTPS address for your local game. It is
  easy, but traffic goes through their servers.
- **Tailscale certificates:** `tailscale cert` issues real certificates for your `*.ts.net` name. Every phone needs
  the Tailscale app and has to be on your tailnet.
- **mkcert:** like option 1, but with a certificate authority you make on your computer.
- **Chrome on Android, for a quick personal test only:** `chrome://flags` → *Insecure origins treated as secure* →
  add `http://192.168.1.50:8000`. iPhones have no such setting.
