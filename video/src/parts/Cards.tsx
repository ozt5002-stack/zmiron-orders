import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { Item, Scene, VideoSpec } from "../spec";

export const Brand: React.FC<{ video: VideoSpec }> = ({ video }) => (
  <div style={{ position: "absolute", top: 60, right: 110, left: 110, display: "flex", justifyContent: "space-between", fontSize: 28, color: video.theme.muted }}>
    <span>{video.brand}</span>
    {video.credit ? <span style={{ fontSize: 22 }}>{video.credit}</span> : null}
  </div>
);

const SIZE = { big: 124, accent: 108, line: 84, number: 210 } as const;

// One idea at a time: the newest line lands big in the middle, word by word, when it is spoken.
// When the next one lands, the older lines rise and shrink into a small stack above it (at most three).
const Line: React.FC<{ item: Item; later: number[]; still: boolean; video: VideoSpec }> = ({ item, later, still, video }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const start = Math.round((item.at ?? 0) * fps);
  const style = item.style ?? "line";
  // how far it has stepped back: 0 = in focus, 1 = first in the stack, 2 = second, ...
  const back = later.reduce((sum, at) => sum + spring({ frame: frame - Math.round(at * fps), fps, config: { damping: 200 }, durationInFrames: 14 }), 0);
  const y = back <= 1 ? interpolate(back, [0, 1], [0, -250]) : -250 - (back - 1) * 82;
  const scale = interpolate(back, [0, 1], [1, 0.5], { extrapolateRight: "clamp" });
  const opacity = back <= 1 ? interpolate(back, [0, 1], [1, 0.7]) : Math.max(0, 0.7 - (back - 1) * 0.4);
  let text = item.text;
  if (style === "number") {
    const m = item.text.match(/\d[\d,]*/);
    if (m) {
      const p = still ? 1 : spring({ frame: frame - start, fps, config: { damping: 200 }, durationInFrames: Math.round(fps * 1.2) });
      text = item.text.replace(m[0], Math.round(Number(m[0].replace(/,/g, "")) * p).toLocaleString("en-US"));
    }
  }
  const color = style === "accent" || style === "number" ? video.theme.accent : video.theme.text;
  const parts = style === "number" ? [text] : item.text.split(" ");
  if (opacity <= 0) return null;
  return (
    <div style={{ position: "absolute", left: 120, right: 120, top: "44%", display: "flex", justifyContent: "center", transform: `translateY(calc(-50% + ${y}px)) scale(${scale})`, opacity }}>
      <div style={{ fontSize: SIZE[style], fontWeight: style === "line" ? 700 : 800, color, lineHeight: 1.12, textAlign: "center", display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "0 0.28em" }}>
        {parts.map((w, i) => {
          const p = still ? 1 : spring({ frame: frame - start - i * 3, fps, config: { damping: 13, stiffness: 190 } });
          return (
            <span key={i} style={{ display: "inline-block", opacity: Math.min(1, p * 1.5), transform: `translateY(${interpolate(p, [0, 1], [60, 0])}px) scale(${interpolate(p, [0, 1], [0.6, 1])})` }}>
              {w}
            </span>
          );
        })}
      </div>
    </div>
  );
};

// Title and number cards. The very first frame of the video already shows the first line (it is the link preview).
export const Card: React.FC<{ scene: Scene; video: VideoSpec; first: boolean }> = ({ scene, video, first }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const items = scene.items ?? [];
  return (
    <AbsoluteFill>
      <Brand video={video} />
      {items.map((it, i) =>
        frame >= Math.round((it.at ?? 0) * fps) ? (
          <Line key={i} item={it} later={items.slice(i + 1).map((l) => l.at ?? 0).filter((at) => frame >= Math.round(at * fps))} still={first && i === 0} video={video} />
        ) : null,
      )}
    </AbsoluteFill>
  );
};
