import { useEffect, useState } from "react";
import { clock, groupLabel, hasMedia, isPlaying, nextRepeat, pickPlayer, positionAt, stateText, useSonos, useSonosCommand } from "../../modules/sonos/data";
import type { SonosAction, SonosPlayer } from "../../modules/sonos/types";
import { useAct, useOn, useTick, useTv } from "../context";
import { Small, Wave } from "../icons";
import { Bar, Empty, PagedGrid, Press, Slider, Tile } from "../ui";

function Art({ p }: { p: SonosPlayer }) {
  const [failed, setFailed] = useState<string | null>(null);
  const url = p.artwork_url;
  return <div className="tv-cover">{url && failed !== url ? <img key={url} src={url} alt="" onError={() => setFailed(url)} /> : <Small name="music" />}</div>;
}

function Progress({ p, skew }: { p: SonosPlayer; skew: number }) {
  const now = useTick(1000);
  const pos = positionAt(p, now, skew);
  if (!p.duration || pos === null) return null;
  return <div className="tv-progress"><span>{clock(pos)}</span><Bar value={(pos / p.duration) * 100} /><span>{clock(p.duration)}</span></div>;
}

export function MediaView() {
  const on = useOn()("sonos");
  const q = useSonos(on);
  const { param, toast, prefs } = useTv();
  const [chosen, setChosen] = useState<string | null>(param);
  useEffect(() => { if (param) setChosen(param); }, [param]);
  const cmd = useSonosCommand((m) => toast(m, "bad"));
  const act = useAct();
  if (!on) return <Empty>Sonos is turned off in RVCC.</Empty>;
  if (!q.data) return <Empty>{q.isError ? "The speakers can't be read right now." : "Loading…"}</Empty>;
  const players = q.data.players;
  const p = pickPlayer(players, chosen);
  if (!p) return <Empty>No speakers are set up. An admin can choose them in RVCC under Modules › Sonos.</Empty>;
  const skew = Date.parse(q.data.server_time) - q.dataUpdatedAt;
  const can = q.data.can_control && p.available;
  const why = !p.available ? `${p.name} is unavailable.` : "Your account may not control the speakers.";
  const send = (action: SonosAction, value?: boolean | number | string) =>
    act(can, why, () => { setChosen(p.entity_id); cmd.mutate({ entity_id: p.entity_id, action, value }); });
  const s = p.supports;
  const button = (fid: string, icon: string, label: string, ok: boolean, run: () => void, o: { first?: boolean; active?: boolean; className?: string } = {}) => (
    <Press fid={`media:${fid}`} first={o.first} off={!can || !ok} pressed={o.active} label={label} className={`tv-round ${o.className ?? ""} ${o.active ? "active" : ""}`}
      onPress={() => (ok ? run() : toast(`${label} isn't available for what is playing.`, "bad"))}><Small name={icon} /></Press>
  );
  const playing = isPlaying(p), media = hasMedia(p);
  return (
    <div className="tv-media">
      <Art p={p} />
      <div className="tv-media-main">
        <span className="tv-media-where">{groupLabel(p)} · {media ? (playing ? "Playing" : "Paused") : stateText(p)}{p.source ? ` · ${p.source}` : ""}</span>
        <h1>{media ? p.title ?? "Unknown track" : "Nothing playing"}</h1>
        {media && <p>{[p.artist, p.playlist ?? p.album].filter(Boolean).join(" · ")}</p>}
        {media ? <Progress p={p} skew={skew} /> : <div className="tv-media-idle"><Wave hue="dim" /></div>}
        {!prefs.viewOnly && (
          <>
            <div className="tv-transport" data-group="transport">
              {button("shuffle", "shuffle", "Shuffle", s.shuffle, () => send("shuffle", !p.shuffle), { active: !!p.shuffle })}
              {button("previous", "previous", "Previous track", s.previous, () => send("previous"))}
              {button("play", playing ? "pause" : "play", playing ? "Pause" : "Play", s.play_pause, () => send("play_pause"), { first: true, className: "tv-play" })}
              {button("next", "next", "Next track", s.next, () => send("next"))}
              {button("repeat", "repeat", `Repeat ${p.repeat ?? "off"}`, s.repeat, () => send("repeat", nextRepeat(p.repeat)), { active: !!p.repeat && p.repeat !== "off" })}
              {button("mute", p.muted ? "muted" : "volume", p.muted ? "Unmute" : "Mute", s.volume_mute, () => send("mute", !p.muted), { active: !!p.muted })}
            </div>
            <Slider key={p.entity_id} fid="media:volume" label="Volume" min={0} max={100} step={5} value={p.volume} off={!can || !s.volume_set} text={(v) => `${Math.round(v)}%`}
              onOff={() => act(can, why, () => toast("Volume isn't available for this speaker.", "bad"))} onCommit={(v) => send("volume", Math.round(v))} />
          </>
        )}
      </div>
      {players.length > 1 && (
        <PagedGrid id="speakers" items={players} cols={4} rows={1} keyOf={(x) => x.entity_id} className="tv-speakers" render={(x) => (
          <Tile fid={`speaker:${x.entity_id}`} pressed={x.entity_id === p.entity_id} className={`tv-speaker ${x.entity_id === p.entity_id ? "chosen" : ""}`} onPress={() => setChosen(x.entity_id)}>
            <Wave hue={isPlaying(x) ? "copper" : "dim"} /><span><strong>{x.name}</strong><small>{hasMedia(x) && !isPlaying(x) ? "Paused" : stateText(x)}</small></span>
          </Tile>
        )} />
      )}
    </div>
  );
}
