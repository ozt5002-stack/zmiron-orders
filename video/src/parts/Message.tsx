import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { Scene, VideoSpec } from "../spec";
import { Brand } from "./Cards";

// The customer's message in a chat bubble, whole from the first frame. When the voice reaches the order itself
// ("accent" pieces), those words light up one by one and the small talk around them fades.
export const Message: React.FC<{ scene: Scene; video: VideoSpec }> = ({ scene, video }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const items = scene.items ?? [];
  const firstOrder = items.find((i) => i.style === "accent")?.at ?? 0;
  const fade = interpolate(frame / fps, [firstOrder - 0.3, firstOrder + 0.3], [1, 0.45], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const push = interpolate(frame, [0, durationInFrames], [1, 1.05]);
  return (
    <AbsoluteFill>
      <Brand video={video} />
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", paddingBottom: 90 }}>
        <div style={{ width: 1280, transform: `scale(${push})` }}>
          <div style={{ fontSize: 38, fontWeight: 700, color: video.theme.muted, marginBottom: 18, paddingRight: 12 }}>{scene.label}</div>
          <div style={{ background: "#dcf8c6", color: "#14251c", borderRadius: "36px 6px 36px 36px", padding: "44px 56px 30px", boxShadow: "0 40px 90px rgba(0,0,0,0.4)", fontSize: 68, lineHeight: 1.5, fontWeight: 400 }}>
            {items.map((it, i) => {
              if (it.style !== "accent") return <span key={i} style={{ opacity: fade }}>{it.text} </span>;
              const p = spring({ frame: frame - Math.round((it.at ?? 0) * fps), fps, config: { damping: 200 }, durationInFrames: 12 });
              return (
                <span key={i}>
                  <span style={{ background: `linear-gradient(${video.theme.accent}, ${video.theme.accent}) right / ${p * 100}% 100% no-repeat`, borderRadius: 12, padding: "0 10px", margin: "0 -10px" }}>{it.text}</span>{" "}
                </span>
              );
            })}
            <div style={{ fontSize: 30, opacity: 0.55, textAlign: "left", direction: "ltr" }}>10:32</div>
          </div>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
