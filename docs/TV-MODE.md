# TV mode

`/tv` is RVCC for a television: large text, focus you can see from the sofa, and a remote with arrows, OK and Back as the only input. It uses the same account, permissions, data and commands as the rest of RVCC. The dashboard, the phone layout and `/kiosk` are not changed by it.

| Address | For |
| --- | --- |
| `http://control.home/tv` | any TV |
| `http://control.home/tv/living-room` | living room TV |
| `http://control.home/tv/bedroom` | bedroom TV |
| `http://control.home/tv/bunkroom` | bunkroom TV |

The last part is the TV's **profile**. It picks that TV's own settings and its room (that room's lights come first, and Climate shows that room's temperature when a sensor there has the matching room name). It grants nothing: what a TV may do depends on the account signed in on it.

A page can be opened directly too, for example `/tv/bedroom/lights` or `/tv/floorplan`. Back then goes to Home.

## Setting up a TV

1. **Make an account for the TV** under **Users**, for example `tv-bedroom`. *Member* can switch lights and use the speakers, *adult* can also use the pump and heater, *viewer* can only look. Don't use an admin account on a TV.
2. **Open the address** (below) and sign in once. The remote's arrows move between the fields; OK opens the on-screen keyboard. The session extends itself while the TV is used.
3. Open **Settings** on the TV. If the picture is cut off at the edges, first turn off overscan in the TV's own picture settings ("Screen fit", "Just scan"), then use **Edge margin** if needed.

### With the RVCC Android app

Set the app's address on each TCL to the one for its room. The app is a WebView and is maintained separately; this is what it must do for TV mode:

- Enable JavaScript and DOM storage, and keep cookies between starts (`CookieManager.flush()` in `onPause`). Without DOM storage the TV's settings are lost; without cookies it asks for the password at every start.
- Leave the D-pad and OK (`DPAD_UP/DOWN/LEFT/RIGHT/CENTER`, `ENTER`) to the WebView, which turns them into arrow keys and Enter. Both the press and the release must arrive. The WebView must have the focus (`webView.requestFocus()`).
- For Back, call `webView.goBack()` while `webView.canGoBack()` is true, and close the app otherwise. Every tab, dialog and the ambient screen is an entry in the browser history, with Home at the bottom. Passing Back to the page as an `Escape` key works as well. Do one of the two, not both.
- Use `useWideViewPort = true` and `loadWithOverviewMode = true`, hide the system bars, and don't apply the system font scale (`textZoom = 100`).
- Call `webView.onPause()` / `onResume()` with the activity, so the page notices that the TV was asleep and reconnects at once.
- Allow plain HTTP for `control.home` in the network security config if the app uses `http://`.

### With TV Bro

1. Install TV Bro, open `http://control.home/tv/<room>`, and sign in.
2. Make it the home page in TV Bro's settings, or add it to the favourites.
3. TV Bro can move a mouse pointer with the D-pad. TV mode works with a pointer, but it is meant for the arrow keys: if a pointer shows, switch the page to D-pad navigation in TV Bro's menu. Names differ between versions.

## Using it

- **Arrows** move the gold frame. **OK** does what the framed tile says. **Back** closes a dialog, then the page, then returns to Home.
- **Down** from the last row reaches the bar with Home, Floorplan, Lights, Climate, Utilities, Media and Settings. **Up** returns to where you were.
- **Right** at the edge of a page of tiles turns to the next page (dots show how many there are).
- **Lights:** OK switches the whole room. Right moves to the small arrow, and OK there opens the lights one by one. Lights that dim or have colors open a panel; Left and Right change a slider, and the value is sent once, a moment after the last press.
- **Floorplan:** arrows go to the nearest marker in that direction; the bar below says what it is and what OK does. **List** shows the same devices as tiles. It uses the picture and the positions set in RVCC under Compass (Place icons). The picture is stretched to fill the screen (by 1.7 times at most), including any names drawn in it. A picture about 2.8 times as wide as it is high fits without stretching.
- **Ambient:** appears after the time set for that TV. The first press only wakes the screen and never switches anything. Holding OK sends one command.
- **Alerts:** a critical alert appears on top of everything, the ambient screen included. *Acknowledge* takes the focus, and OK is ignored for the first 1.2 seconds so that a press meant for something else can't dismiss it.

When RVCC can't be reached, the header says **Offline**, old readings stay on screen and commands are refused with a message. Nothing is kept to be sent later.

## Settings of each TV

Kept in that TV's browser, separately for each profile and account: start screen, ambient delay and look, page rotation, room, edge margin, text size, up to four light buttons (All Off and scenes), view only, and pictures by location. Clearing the app's data resets them. *View only* hides the switches on that TV; it is a convenience, not a lock. Use a *viewer* account for that.

Text size applies less on pages that already fill the screen (Home, Lights, Power, Internet, Propane, Weather).

## Pictures on the ambient screen

One picture is built in and always works. Optionally RVCC can show pictures for the state the RV is in and the time of day. They come from a folder on any web server in the RV; nothing is generated and no internet is needed.

1. Put this in a folder on the web server, for example `backgrounds/` on `apps.home`:

   ```
   backgrounds/
     manifest.json
     default/any.png
     TX/sunset.webp
   ```

2. Write `manifest.json` ([starting point](tv-backgrounds.manifest.example.json)). List only files that exist:

   ```json
   {
     "version": 1,
     "default": { "any": "default/any.png" },
     "states": { "TX": { "sunset": "TX/sunset.webp" } }
   }
   ```

   States are two-letter codes. Times are `sunrise`, `day`, `sunset`, `night` and `any`. Paths are relative to the manifest and may use letters, digits, `.`, `_`, `-` and `/`, ending in png, jpg, webp or avif. 1920 × 1080 WebP is a good size; keep the left side dark, because the clock is there.

3. In RVCC open **Modules > Control Center** and set **TV ambient pictures: folder address** to `http://apps.home/backgrounds/`.

RVCC takes the first of these that loads: the state's picture for this time, the state's `any`, the default for this time, the default `any`, the built-in one. Sunrise and sunset last 45 minutes either side of the actual time, which comes from Weather or Location. The state comes from the last known position. The manifest is read again every 15 minutes. To replace a picture, use a new file name: a TV may keep the old file under the same name until it is reloaded.

**The web server must allow RVCC to read the manifest.** It is another address, so the browser asks for a CORS header on that folder only:

```nginx
location /backgrounds/ {
    add_header Access-Control-Allow-Origin "http://control.home" always;
    add_header Cache-Control "no-cache" always;
}
```

Use the exact address the TVs open. If RVCC is opened over HTTPS, the pictures must be on HTTPS too.

**Without CORS:** add a custom location `/backgrounds/` to the `control.home` host in Nginx Proxy Manager that forwards to the web server with the pictures, and set the address in RVCC to `/backgrounds/`.

If something is wrong, the TV shows the built-in picture, and **Settings > Pictures by location** on the TV says why.

## Deploying and going back

TV mode is part of the web and API images, so it arrives with the normal update: **Pull and redeploy** in Portainer (see [DEPLOYMENT.md](DEPLOYMENT.md)). There is no database migration, no new container and no new environment variable. Nginx Proxy Manager and the router need no change.

To go back, redeploy the commit before 0.31.0. No data has to be converted. The one new setting is ignored by older versions, and the TV settings stay unused in the TV's browser.

## Limits

- Climate shows temperatures and humidity. RVCC has no thermostat or HVAC integration, so there is nothing to switch.
- The battery shows a percentage only if a battery monitor reports one; otherwise it shows the voltage. RVCC never estimates one from the other.
- Lights without a room can't be switched together; open the group to switch them one by one.
- Media controls depend on what the speaker's current source supports.
- The TV's screen saver and sleep timer belong to the TV. RVCC can't turn a TV on or keep it on.

## Checks on the real TVs

Browser tests can't cover these. Go through them once on each TCL, in the app and in TV Bro if you use it:

- [ ] Every arrow, OK and Back arrives. Back at Home leaves the app; Back elsewhere does not.
- [ ] Holding OK on a light switches it once.
- [ ] The first press on the ambient screen only wakes it.
- [ ] The gold frame moves without lag on Home, Lights and Floorplan.
- [ ] Nothing is cut off at the edges; text is readable from where you sit.
- [ ] The on-screen keyboard can fill in the sign-in form, and the TV stays signed in after being unplugged.
- [ ] After the TV has slept for an hour, readings are current within a few seconds.
- [ ] One light of each kind (Compass, SONOFF relay, color) and one scene do what the screen says.
- [ ] The TV's own screen saver doesn't cover the ambient screen before you want it to.
