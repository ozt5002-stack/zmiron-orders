import { CalculateMetadataFunction, Composition, staticFile } from "remotion";
import { Demo, DemoProps } from "./Demo";
import { totalFrames, VideoSpec } from "./spec";

const calculateMetadata: CalculateMetadataFunction<DemoProps> = async () => {
  const video: VideoSpec = await (await fetch(staticFile("video.json"))).json();
  const missing = video.scenes.filter((s) => !s.voiceSeconds || (s.kind === "screen" && s.clipTrim === undefined));
  if (missing.length) throw new Error(`run "node make.mjs prepare" and "capture" first: ${missing.map((s) => s.id).join(", ")}`);
  return { durationInFrames: totalFrames(video), fps: video.fps, width: video.width, height: video.height, props: { video } };
};

export const RemotionRoot: React.FC = () => (
  <Composition
    id="Demo"
    component={Demo}
    durationInFrames={300}
    fps={30}
    width={1920}
    height={1080}
    defaultProps={{ video: null }}
    calculateMetadata={calculateMetadata}
  />
);
