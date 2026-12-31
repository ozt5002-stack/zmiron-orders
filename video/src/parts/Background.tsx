import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { VideoSpec } from "../spec";

// Two soft lights that drift slowly, so the background is never a dead flat colour.
export const Background: React.FC<{ theme: VideoSpec["theme"] }> = ({ theme }) => {
  const f = useCurrentFrame();
  const a = interpolate(Math.sin(f / 140), [-1, 1], [15, 45]);
  const b = interpolate(Math.cos(f / 180), [-1, 1], [55, 85]);
  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at ${a}% 30%, ${theme.bg2} 0%, transparent 55%),
                     radial-gradient(circle at ${b}% 80%, ${theme.accent}22 0%, transparent 45%), ${theme.bg}`,
      }}
    />
  );
};
