import { Audio } from "@remotion/media";
import { loadFont } from "@remotion/google-fonts/Heebo";
import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { slide } from "@remotion/transitions/slide";
import { AbsoluteFill, interpolate, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Background } from "./parts/Background";
import { Captions } from "./parts/Captions";
import { Card } from "./parts/Cards";
import { Message } from "./parts/Message";
import { Screen } from "./parts/Screen";
import { sceneFrames, sceneStarts, VideoSpec } from "./spec";

const { fontFamily } = loadFont("normal", { weights: ["300", "400", "700", "800"], subsets: ["hebrew", "latin"] });

export type DemoProps = { video: VideoSpec | null };

export const Demo: React.FC<DemoProps> = ({ video }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  if (!video) return null;
  const starts = sceneStarts(video);
  const speaking = (f: number) =>
    video.scenes.some((s, i) => {
      const from = starts[i] + video.lead * fps;
      return f >= from - fps * 0.3 && f <= from + (s.voiceSeconds + 0.3) * fps;
    });
  const musicVolume = (f: number) => {
    const edge = interpolate(f, [0, fps * 2, durationInFrames - fps * 3, durationInFrames], [0, 1, 1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
    return video.musicVolume * (speaking(f) ? 1 : 2) * edge;
  };

  return (
    <AbsoluteFill style={{ fontFamily, color: video.theme.text, direction: video.lang === "he" ? "rtl" : "ltr" }}>
      <Background theme={video.theme} />
      <TransitionSeries>
        {video.scenes.flatMap((s, i) => [
          ...(i > 0
            ? [<TransitionSeries.Transition key={`t${s.id}`} presentation={slide({ direction: "from-left" })} timing={linearTiming({ durationInFrames: video.transition })} />]
            : []),
          <TransitionSeries.Sequence key={s.id} name={`${s.id} ${s.kind}`} durationInFrames={sceneFrames(s, video)} premountFor={fps}>
            {s.kind === "screen" ? <Screen scene={s} video={video} /> : s.kind === "message" ? <Message scene={s} video={video} /> : <Card scene={s} video={video} first={i === 0} />}
          </TransitionSeries.Sequence>,
        ])}
      </TransitionSeries>
      {video.scenes.map((s, i) => (
        <Sequence key={`v${s.id}`} name={`voice ${s.id}`} from={Math.round(starts[i] + video.lead * fps)} durationInFrames={Math.ceil(s.voiceSeconds * fps) + 2}>
          <Audio src={staticFile(s.voice)} />
          {video.captions && s.beats ? <Captions beats={s.beats} theme={video.theme} /> : null}
        </Sequence>
      ))}
      {video.sfx?.whoosh
        ? starts.slice(1).map((at, i) => (
            <Sequence key={`w${i}`} name="whoosh" from={Math.max(0, at - 4)} durationInFrames={fps}>
              <Audio src={staticFile(video.sfx!.whoosh!)} volume={video.sfx!.volume} />
            </Sequence>
          ))
        : null}
      {video.sfx?.pop
        ? video.scenes.flatMap((s, i) =>
            (s.items ?? [])
              .filter((it, k) => !(i === 0 && k === 0))
              .map((it, k) => (
                <Sequence key={`p${s.id}-${k}`} name="pop" from={Math.round(starts[i] + (it.at ?? 0) * fps)} durationInFrames={fps}>
                  <Audio src={staticFile(video.sfx!.pop!)} volume={video.sfx!.volume * 0.7} />
                </Sequence>
              )),
          )
        : null}
      {video.music ? <Audio src={staticFile(video.music)} loop volume={musicVolume} /> : null}
      <AbsoluteFill style={{ pointerEvents: "none" }}>
        <div style={{ position: "absolute", top: 0, right: 0, height: 6, background: video.theme.accent, width: `${(frame / durationInFrames) * 100}%` }} />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
