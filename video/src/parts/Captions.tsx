import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { Beat, VideoSpec } from "../spec";

// Captions timed to the voice: one phrase at a time (long ones in two halves), the word being said in the accent colour.
const chunks = (beats: Beat[], max = 44) =>
  beats.flatMap((b) => {
    if (b.text.length <= max) return [b];
    const mid = b.text.lastIndexOf(" ", Math.floor(b.text.length / 2) + 4);
    const cut = mid > 0 ? mid : Math.floor(b.text.length / 2);
    const t = b.start + ((b.end - b.start) * cut) / b.text.length;
    return [
      { ...b, text: b.text.slice(0, cut).trim(), end: t },
      { ...b, text: b.text.slice(cut).trim(), start: t },
    ];
  });

export const Captions: React.FC<{ beats: Beat[]; theme: VideoSpec["theme"] }> = ({ beats, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const now = frame / fps;
  const all = chunks(beats);
  let i = 0;
  all.forEach((x, k) => { if (x.start <= now) i = k; });
  const c = all[i];
  if (!c) return null;
  const pop = spring({ frame: frame - Math.round(c.start * fps), fps, config: { damping: 16, stiffness: 220 } });
  const words = c.text.split(" ");
  const total = c.text.length;
  let acc = 0;
  return (
    <div style={{ position: "absolute", bottom: 26, left: 0, right: 0, display: "flex", justifyContent: "center" }}>
      <div
        style={{
          background: "rgba(0,0,0,0.66)", fontSize: 44, fontWeight: 700, padding: "10px 30px", borderRadius: 16, maxWidth: 1500, textAlign: "center",
          transform: `scale(${interpolate(pop, [0, 1], [0.92, 1])})`, opacity: Math.min(1, pop * 2),
        }}
      >
        {words.map((w, k) => {
          const at = c.start + ((c.end - c.start) * acc) / total;
          acc += w.length + 1;
          const said = now >= at;
          const current = said && now < c.start + ((c.end - c.start) * acc) / total;
          return (
            <span key={k} style={{ color: current ? theme.accent : theme.text, opacity: said ? 1 : 0.5 }}>
              {w}{k < words.length - 1 ? " " : ""}
            </span>
          );
        })}
      </div>
    </div>
  );
};
