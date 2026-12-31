import { Video } from "@remotion/media";
import { AbsoluteFill, Easing, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Scene, VideoSpec } from "../spec";

// The product, recorded, inside a browser-like window: a slow push-in, zooms to the point that matters, and a label.
export const Screen: React.FC<{ scene: Scene; video: VideoSpec }> = ({ scene, video }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const t = frame / fps;
  // Zoom: (x, y) is the point that moves to the middle of the window; the view never leaves the recording.
  let scale = interpolate(frame, [0, durationInFrames], [1, 1.035]);
  let cx = 0.5;
  let cy = 0.5;
  let light: { x: number; y: number; w: number; h: number; o: number } | null = null;
  for (const z of scene.zoom ?? []) {
    const up = interpolate(t, [z.at, z.at + 0.7, z.at + 0.7 + z.hold, z.at + 1.4 + z.hold], [0, 1, 1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.inOut(Easing.cubic),
    });
    if (up > 0) {
      scale *= interpolate(up, [0, 1], [1, z.scale]);
      cx = interpolate(up, [0, 1], [0.5, z.x]);
      cy = interpolate(up, [0, 1], [0.5, z.y]);
      if (z.box) light = { x: z.x, y: z.y, w: z.box[0], h: z.box[1], o: up };
    }
  }
  const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
  const left = clamp(cx - 0.5 / scale, 0, 1 - 1 / scale);
  const top = clamp(cy - 0.5 / scale, 0, 1 - 1 / scale);
  const tag = spring({ frame: frame - 10, fps, config: { damping: 200 } });
  const W = 1440;
  const H = (W * 9) / 16;
  return (
    <AbsoluteFill style={{ alignItems: "center", paddingTop: 104 }}>
      <div style={{ width: W, borderRadius: 22, overflow: "hidden", boxShadow: "0 40px 90px rgba(0,0,0,0.45)", background: "#fff" }}>
        <div style={{ height: 44, background: "#e9e9ee", display: "flex", alignItems: "center", gap: 10, padding: "0 18px", direction: "ltr" }}>
          {["#ff5f57", "#febc2e", "#28c840"].map((c) => (
            <div key={c} style={{ width: 14, height: 14, borderRadius: 7, background: c }} />
          ))}
        </div>
        <div style={{ width: W, height: H, overflow: "hidden" }}>
          <div style={{ position: "relative", width: "100%", height: "100%", transformOrigin: "0 0", transform: `translate(${-left * W * scale}px, ${-top * H * scale}px) scale(${scale})` }}>
            <Video src={staticFile(scene.clip!)} trimBefore={Math.round((scene.clipTrim ?? 0) * fps)} muted style={{ width: "100%", height: "100%" }} />
            {light ? (
              // the thing the voice talks about stays lit, with an accent frame; everything around it dims
              <div
                style={{
                  position: "absolute", left: `${(light.x - light.w / 2) * 100}%`, top: `${(light.y - light.h / 2) * 100}%`,
                  width: `${light.w * 100}%`, height: `${light.h * 100}%`, borderRadius: 14,
                  border: `4px solid ${video.theme.accent}`, opacity: light.o,
                  boxShadow: `0 0 0 4000px rgba(10,20,15,${0.42 * light.o})`,
                }}
              />
            ) : null}
          </div>
        </div>
      </div>
      {scene.label ? (
        <div
          style={{
            position: "absolute", top: 26, right: 220, background: video.theme.accent, color: video.theme.bg,
            fontSize: 36, fontWeight: 700, padding: "10px 28px", borderRadius: 40,
            opacity: tag, transform: `translateX(${interpolate(tag, [0, 1], [-30, 0])}px)`,
            boxShadow: "0 12px 30px rgba(0,0,0,0.3)",
          }}
        >
          {scene.label}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
