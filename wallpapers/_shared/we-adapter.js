/*
 * AsciiLive – bridge to Wallpaper Engine (and to linux-wallpaperengine).
 * License: CC BY-NC-SA 4.0
 *
 * Included by the export tool (tools/we_export.py) directly after ascii.js,
 * and present only in exported copies – the gallery and the Windows app never
 * load this file.
 *
 * The engine itself only talks to the Windows host via window.chrome.webview.
 * This adapter translates the Wallpaper Engine web API into engine calls:
 *
 *   applyUserProperties     write values into s.props, then rebuild the wallpaper
 *   applyGeneralProperties  fps (takes effect at the next start) and language
 *   setPaused               AsciiLive.setPaused
 *   Audio                   128 WE bands -> 48 bands for AsciiLive.audio
 *
 * linux-wallpaperengine does not provide this JavaScript API (yet): there the
 * adapter stays a no-op, and the wallpapers run with the default values from
 * their wallpaper.json – which the export copies unchanged.
 */
(function () {
  "use strict";
  const AW = window.AsciiLive;
  if (!AW) return; // without the engine there is nothing to translate

  let S = null; // state object (s) of the running wallpaper, arrives at the first init
  let earlyProps = null; // properties arriving before the first init (WE fires them immediately on load)
  let earlyFps = null;

  // ---------------------------------------------------------------- Values

  // WE sends colors as "r g b" (float 0..1, e.g. "0.31 0.7 0.78"); AsciiLive wants "#rrggbb".
  function toHex(value) {
    const parts = String(value).trim().split(/\s+/).map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
    const scale = parts.every((n) => n > 1) ? 255 : 1; // defensive: also accepts integers 0..255
    const byte = (n) => Math.max(0, Math.min(255, Math.round((n / scale) * 255)));
    return "#" + parts.map((n) => byte(n).toString(16).padStart(2, "0")).join("");
  }

  // true if the value looks like a WE color sequence ("1 0 0")
  function isColorValue(value) {
    if (typeof value !== "string") return false;
    const parts = value.trim().split(/\s+/);
    return parts.length === 3 && parts.every((p) => p !== "" && !Number.isNaN(Number(p)));
  }

  // WE keys are lowercase ("a-z0-9_"), AsciiLive uses camelCase ("fontSize"):
  // match exactly first, then ignoring case.
  function keyOf(name) {
    if (Object.prototype.hasOwnProperty.call(S.props, name)) return name;
    const low = String(name).toLowerCase();
    for (const k in S.props) if (k.toLowerCase() === low) return k;
    return null;
  }

  // props: {name: {value}} from applyUserProperties -> write into s.props.
  // Returns true if something was written (then the wallpaper must be rebuilt).
  function writeProps(props) {
    let hit = false;
    for (const name in props) {
      const entry = props[name];
      const value = entry && typeof entry === "object" && "value" in entry ? entry.value : entry;
      if (value === undefined) continue;
      const key = keyOf(name);
      if (!key) continue; // skip unknown property (e.g. an editor kit)
      S.props[key] = isColorValue(value) ? (toHex(value) || value) : value;
      hit = true;
    }
    return hit;
  }

  function applyUserProperties(properties) {
    if (!properties) return;
    if (!S) { // AW.run is async: properties can arrive before the first init
      earlyProps = Object.assign(earlyProps || {}, properties);
      return;
    }
    if (writeProps(properties)) {
      // The engine reads many properties only in def.init (e.g. the palette):
      // a "resize" makes layout() -> def.init(s) run with the new values.
      window.dispatchEvent(new Event("resize"));
    }
  }

  // ---------------------------------------------------------------- Intercept run()

  // s (and thus s.props) is only created inside AW.run, after the wallpaper.json
  // fetch. Anything arriving earlier is collected and applied before the first
  // init – so the first frames already see the saved WE settings.
  const origRun = AW.run;
  AW.run = function (def) {
    const init = def.init;
    def.init = function (s) {
      S = s;
      if (earlyProps) { const props = earlyProps; earlyProps = null; writeProps(props); }
      if (earlyFps !== null) { s.props.fps = earlyFps; earlyFps = null; }
      if (init) init(s);
    };
    return origRun.call(AW, def);
  };

  // ---------------------------------------------------------------- General

  // WE reports full names ("english"); the engine expects two-letter codes.
  const LANG = { english: "en", german: "de", russian: "ru", french: "fr", spanish: "es",
    italian: "it", japanese: "ja", korean: "ko", chinese: "zh", turkish: "tr", dutch: "nl",
    polish: "pl", portuguese: "pt", arabic: "ar", czech: "cs", swedish: "sv", ukrainian: "uk" };

  function applyGeneralProperties(properties) {
    if (!properties) return;
    if (properties.fps !== undefined) {
      const fps = Math.round(+properties.fps);
      if (fps > 0) {
        // Limitation: frameMs is computed only once in run() –
        // a change takes effect only at the next start of the wallpaper.
        if (S) S.props.fps = fps;
        else earlyFps = fps;
      }
    }
    if (properties.language) {
      const named = LANG[String(properties.language).toLowerCase()];
      AW.lang = named || String(properties.language).toLowerCase().slice(0, 2);
      if (/^(ja|ko|zh)/.test(AW.lang)) AW.lang = "en"; // like the engine itself
      // Limitation: AW.texts was already selected by AW.lang at load time.
    }
  }

  function setPaused(isPaused) {
    AW.setPaused(!!isPaused); // just a flag on AW – no s needed
  }

  // ---------------------------------------------------------------- Audio

  // The engine expects 48 bands (that is what the Windows host sends); WE provides
  // 128 (0–63 left channel, 64–127 right). Mix and distribute; WE allows values
  // above 1.0.
  if (typeof window.wallpaperRegisterAudioListener === "function") {
    const bands = new Array(48).fill(0); // reuse instead of allocating 30 times per second
    window.wallpaperRegisterAudioListener(function (audio) {
      if (!audio || audio.length < 128) return;
      for (let i = 0; i < 48; i++) {
        const a = Math.floor((i * 64) / 48);
        const b = Math.max(a + 1, Math.floor(((i + 1) * 64) / 48));
        let sum = 0;
        for (let j = a; j < b; j++) sum += (audio[j] + audio[j + 64]) * 0.5; // stereo to mono
        const v = sum / (b - a);
        bands[i] = v > 1 ? 1 : v > 0 ? v : 0;
      }
      AW.audio = bands;
      AW.audioAt = performance.now();
    });
  }

  // Assign immediately and not in onload: WE fires the property events already during load.
  window.wallpaperPropertyListener = {
    applyUserProperties: applyUserProperties,
    applyGeneralProperties: applyGeneralProperties,
    setPaused: setPaused,
  };
})();