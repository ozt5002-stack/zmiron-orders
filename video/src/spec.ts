// The video is data: public/video.json. make.mjs fills voiceSeconds and clipTrim; these types describe it.
// A piece of the narration and when it is spoken (filled by `node make.mjs prepare`).
export type Beat = { text: string; from: number; to: number; start: number; end: number };

// A line on a title or number card. It lands when its cue (words from the narration) is spoken.
export type Item = {
  text: string;
  cue?: string; // words copied exactly from the scene's text; the first item has none and is on screen from the start
  style?: "big" | "accent" | "line" | "number"; // number: the first number in the text counts up
  at?: number; // filled by prepare from the cue (seconds after the scene starts)
};

export type Zoom = {
  cue?: string; // words from the narration: the zoom is full when they are spoken (prepare fills at and hold)
  until?: string; // words from the narration: stay zoomed until the phrase before them ends (default: the cue's phrase)
  box?: [number, number]; // width and height (0-1 of the recording) of the thing to light up; the rest is dimmed
  at: number; // seconds after the scene starts
  x: number; // 0-1 from the left: the middle of what to show (it moves to the middle of the window)
  y: number; // 0-1 from the top. Pick it from `node make.mjs pick` frames, never by guess
  scale: number; // e.g. 1.8 shows 1/1.8 of the width
  hold: number; // seconds to stay zoomed in
};

export type Scene = {
  id: string;
  kind: "title" | "number" | "message" | "screen"; // message: the items are pieces of one chat message; "accent" pieces light up on their cue
  text: string; // the narration, exactly as spoken (also the captions)
  voice: string; // public/ path of the narration, e.g. voice/1.mp3
  voiceSeconds: number; // filled by `node make.mjs prepare`
  items?: Item[]; // title, number: the lines that land one by one with the voice
  beats?: Beat[]; // filled by prepare
  label?: string; // screen: a short tag shown over the product
  clip?: string; // screen: public/ path of the recording, e.g. clips/2.webm
  clipTrim?: number; // screen: seconds to skip at the clip's start (page loading), filled by capture
  zoom?: Zoom[];
};

export type VideoSpec = {
  fps: number;
  width: number;
  height: number;
  lang: string; // "he" makes everything right to left
  brand: string; // small line on title cards, e.g. the client and "all names are invented"
  credit?: string; // e.g. "קריינות: elevenlabs.io" (required on the ElevenLabs free plan)
  theme: { bg: string; bg2: string; accent: string; text: string; muted: string };
  music?: string | null; // public/ path, or null for none
  musicBelowVoice?: number; // dB the music sits under the voice while someone speaks (default 12)
  musicVolume: number; // filled by `node make.mjs prepare` from musicBelowVoice; doubled where nobody speaks
  captions: boolean;
  sfx?: { whoosh?: string; pop?: string; volume: number }; // a whoosh on every scene change, a pop when a card line lands
  lead: number; // seconds of picture before the voice starts in each scene
  tail: number; // seconds after the voice ends
  transition: number; // frames of cross-fade between scenes
  scenes: Scene[];
};

export const sceneFrames = (s: Scene, v: VideoSpec) =>
  Math.ceil((v.lead + s.voiceSeconds + v.tail) * v.fps);

// The frame each scene starts at in the whole video (transitions overlap).
export const sceneStarts = (v: VideoSpec) => {
  const starts: number[] = [];
  let at = 0;
  for (const s of v.scenes) {
    starts.push(at);
    at += sceneFrames(s, v) - v.transition;
  }
  return starts;
};

export const totalFrames = (v: VideoSpec) =>
  v.scenes.reduce((sum, s) => sum + sceneFrames(s, v), 0) - v.transition * Math.max(0, v.scenes.length - 1);
