// Saeed Voice for OpenCode Desktop — talk to your coding assistant (Skydive-style).
//
//   • hold `right ctrl` (or click the orb)  → speak → release → text goes into the composer
//   • `mod+shift+space`                     → voice conversation: ask, the reply is read aloud
//   • the floating orb shows recording state, voice level and what is happening
//
// Persistence: the model runs in a warm Python worker (worker.py, offline faster-whisper),
// speech is edge-tts (Persian Dilara / English Aria) played by the host's Audio service.

const plugin = require("@opencode/plugin");
const ui = require("@opencode/ui");
const { createBridge } = require("./bridge.js");

const DEFAULT_PYTHON = "C:\\Users\\tunderbash\\AppData\\Local\\Programs\\Python\\Python315\\python.exe";
const DEFAULT_SCRIPT = "C:\\Users\\tunderbash\\Desktop\\SaeedVoice\\plugin\\saeed-voice\\worker.py";
const DEFAULT_SETTINGS = { mode: "talk", reply: true, model: "small", hotkey: "right ctrl" };

const COLORS = {
    idle: "#8E8E93",
    recording: "#FF453A",
    transcribing: "#FF9F0A",
    thinking: "#0A84FF",
    speaking: "#30D158",
    done: "#30D158",
    error: "#FF453A",
};

const LABELS = {
    idle: "آماده — راست‌Ctrl را نگه دار یا روی دکمه بزن",
    recording: "ضبط… حرف بزن",
    transcribing: "در حال تبدیل…",
    thinking: "ایجنت در حال فکر کردن است…",
    speaking: "در حال خواندن پاسخ…",
    done: "انجام شد",
    error: "خطا",
};

const STATE_TEXT = {
    idle: "آماده",
    recording: "ضبط",
    transcribing: "تبدیل",
    thinking: "فکر",
    speaking: "صدا",
    error: "خطا",
};

const ORB = 78;
const HUD_W = 250;
const HUD_H = 132;

module.exports = plugin.defineWindow((ctx) => {
    const App = ctx.GetService("App");
    const Audio = ctx.GetService("Audio");
    const Server = ctx.GetService("Server");
    const Sessions = ctx.GetService("Sessions");
    const Composer = ctx.GetService("Composer");
    const Process = ctx.GetService("Process");
    const Store = ctx.GetService("Store");
    const Toast = ctx.GetService("Toast");
    const System = ctx.GetService("System");
    const Windows = ctx.GetService("Windows");
    const Console = ctx.GetService("Console");

    const cfg = Store.Value("settings", { ...DEFAULT_SETTINGS });
    const voice = Store.Value("voice", { sessionId: null, serverId: null, autoListen: false });
    const changed = ctx.CreateSignal();

    const options = App.PluginOptions ? App.PluginOptions() || {} : {};
    const opt = ctx.options || {};
    const pick = (k, fallback) => (opt[k] !== undefined ? opt[k] : options[k] !== undefined ? options[k] : fallback);
    const PYTHON = pick("python", DEFAULT_PYTHON);
    const SCRIPT = pick("script", DEFAULT_SCRIPT);
    const log = (...a) => {
        try {
            Console.Log("[saeed-voice]", ...a);
        } catch (e) {
            /* ignore */
        }
    };

    // ------------------------------------------------------------------ state
    const st = {
        phase: "idle", // idle | recording | transcribing | thinking | speaking | error
        hold: null, // "hotkey" while held
        level: 0,
        levels: [0, 0, 0, 0, 0],
        halo: 0,
        since: Date.now(),
        sessionId: voice.Get()?.sessionId || null,
        serverId: voice.Get()?.serverId || null,
        listening: false, // continuous conversation arms itself again
        lastHeard: "",
        lastReply: "",
        error: "",
        transcriptOpen: false,
        activeDevice: null,
        devices: [],
    };
    let capture = null;
    let speakingToken = 0;
    let hopTimer = null;
    let releaseTimer = null;
    let signalPhase = "";
    let signalLevel = -1;

    const settings = () => ({ ...DEFAULT_SETTINGS, ...(cfg.Get() || {}) });
    const isTalking = () => ["recording", "transcribing", "thinking", "speaking"].includes(st.phase);

    function notify() {
        // Only redraw when something visible changed; level updates are throttled elsewhere.
        const key = `${st.phase}|${st.transcriptOpen}|${st.error}|${st.activeDevice}|${st.lastHeard}|${st.lastReply}`;
        if (key !== signalPhase) {
            signalPhase = key;
            changed.Fire();
        }
    }

    function setPhase(phase, extra) {
        if (st.phase === phase && !extra) return;
        st.phase = phase;
        st.since = Date.now();
        if (phase !== "recording") st.hold = null;
        notify();
    }

    function setError(message) {
        st.error = String(message || "خطای ناشناخته");
        setPhase("error");
        Toast.Error("سعید", st.error);
        task.delay(4, () => {
            if (st.phase === "error") {
                st.error = "";
                setPhase("idle");
            }
        });
    }

    // ----------------------------------------------------------------- worker
    const bridge = createBridge(Process, App, {
        python: PYTHON,
        script: SCRIPT,
        model: settings().model,
        voice: "",
        hotkey: settings().hotkey,
        log,
        onHotkey: (action) => {
            if (action === "down") onHotkeyDown();
            else onHotkeyUp();
        },
        onEvent: (ev) => {
            if (ev.event === "error") setError(ev.msg || "worker error");
        },
    });

    function startWorker() {
        bridge.start().catch((e) => {
            log("worker start failed:", e && e.message);
            if (st.transcriptOpen) setError("موتور تبدیل صدا بالا نیامد. پایتون یا faster-whisper را چک کن.");
        });
    }

    // ------------------------------------------------------------------ audio
    const normLevel = (v) => {
        const x = Math.max(0, Math.min(1, Number(v) || 0));
        return Math.pow(x, 0.6);
    };

    function ensureLevelHooks() {
        if (!capture) return;
        try {
            capture.Level.Connect((v) => {
                const n = normLevel(v);
                st.level = n;
                // shift the equalizer history on each level sample (≈20 Hz)
                st.levels = [st.levels[1], st.levels[2], st.levels[3], st.levels[4], n];
                const rounded = Math.round(n * 12) / 12;
                if (rounded !== signalLevel) {
                    signalLevel = rounded;
                    changed.Fire();
                }
            });
        } catch (e) {
            log("level hook failed", e && e.message);
        }
    }

    async function resolveDevice() {
        const s = settings();
        if (!s.mic || s.mic === "auto") return undefined;
        try {
            if (!st.devices.length) st.devices = (await Audio.ListInputDevicesAsync()) || [];
            const hit = st.devices.find((d) => d.id === s.mic || d.name === s.mic);
            if (hit) return hit.id;
        } catch (e) {
            /* ignore */
        }
        return undefined;
    }

    async function startCapture() {
        if (capture) return true;
        const deviceId = await resolveDevice();
        try {
            capture = await Audio.StartCaptureAsync({
                sampleRate: 16000,
                channels: 1,
                format: "wav",
                maxSeconds: 120,
                deviceId,
            });
        } catch (e) {
            capture = null;
            setError("دسترسی به میکروفن ممکن نشد: " + (e && e.message ? e.message : e));
            return false;
        }
        if (!capture) {
            setError("میکروفنی پیدا نشد.");
            return false;
        }
        st.activeDevice = deviceId || (st.devices.find((d) => d.isDefault)?.name ?? "");
        st.levels = [0, 0, 0, 0, 0];
        st.level = 0;
        ensureLevelHooks();
        return true;
    }

    async function stopCapture() {
        const c = capture;
        capture = null;
        if (!c) return null;
        try {
            if (typeof c.Recording === "function" && !c.Recording()) return null;
            return await c.StopAsync();
        } catch (e) {
            log("stopCapture failed", e && e.message);
            return null;
        }
    }

    function cancelCapture() {
        const c = capture;
        capture = null;
        try {
            c && c.Cancel();
        } catch (e) {
            /* ignore */
        }
    }

    // ------------------------------------------------------------ transcribe
    function pickDeviceList() {
        Audio.ListInputDevicesAsync()
            .then((list) => {
                st.devices = list || [];
                notify();
            })
            .catch(() => {});
    }

    async function beginRecording() {
        if (st.phase === "speaking") {
            speakingToken++;
            try {
                Audio.Stop();
            } catch (e) {}
        }
        if (st.phase === "recording") return;
        if (st.phase === "transcribing") return; // still busy with previous clip
        const ok = await startCapture();
        if (!ok) return;
        st.error = "";
        setPhase("recording");
    }

    async function finishRecording() {
        if (st.phase !== "recording") return;
        const bytes = await stopCapture();
        if (!bytes || bytes.length < 2000) {
            setPhase("idle");
            return;
        }
        st.levels = [0, 0, 0, 0, 0];
        st.level = 0;
        setPhase("transcribing");
        let res;
        try {
            const name = `clip_${Date.now()}.wav`;
            const w = await App.WriteDataFileAsync(name, bytes, { temp: true });
            if (!w || w.ok === false) throw new Error(w?.error || "could not write wav");
            const dir = App.TempDir();
            const path = dir.replace(/\\/g, "/").replace(/\/$/, "") + "/" + name;
            res = await bridge.transcribe(path, "auto");
            App.DeleteDataFileAsync(name, { temp: true }).catch(() => {});
        } catch (e) {
            setError("تبدیل صدا نشد: " + (e && e.message ? e.message : e));
            return;
        }
        const text = (res.text || "").trim();
        if (!text) {
            if (st.listening) {
                setPhase("idle");
                task.delay(0.4, () => {
                    if (st.listening && st.phase === "idle") beginRecording();
                });
                return;
            }
            setPhase("idle");
            return;
        }
        st.lastHeard = text;
        st.since = Date.now();
        await deliver(text);
    }

    // --------------------------------------------------------------- deliver
    async function deliver(text) {
        const s = settings();
        const target = await resolveTarget();
        if (!target) {
            setError("سشن فعالی نیست. اول یک چت باز کن.");
            return;
        }
        st.sessionId = target.sessionId;
        st.serverId = target.serverId;
        voice.Set({ ...voice.Get(), sessionId: target.sessionId, serverId: target.serverId });

        if (s.mode === "conversation") {
            await askAgent(text, target);
            return;
        }
        // talk mode: put the text in the composer; Enter sends it when asked
        if (target.draft) {
            Composer.SetText(text);
            Composer.Focus();
        } else {
            Composer.InsertText((Composer.Text() ? " " : "") + text);
            Composer.Focus();
        }
        setPhase("done");
        task.delay(0.5, () => {
            if (st.phase === "done" && !st.listening) setPhase("idle");
        });
    }

    async function resolveTarget() {
        try {
            const routed = Sessions.Routed();
            if (routed && routed.id) {
                return { sessionId: routed.id, serverId: routed.serverId || "local", draft: false };
            }
        } catch (e) {}
        // fall back to a draft tab
        try {
            const tabs = (await Promise.resolve(Sessions.Open ? Sessions.Open() : [])) || [];
            const draft = tabs.find((t) => t && t.kind !== "session");
        } catch (e) {}
        try {
            if (Composer.Active && Composer.Active()) {
                return { sessionId: null, serverId: "local", draft: true, directory: Composer.Directory() };
            }
        } catch (e) {}
        // last resort: our managed voice session
        const v = voice.Get() || {};
        if (v.sessionId) return { sessionId: v.sessionId, serverId: v.serverId || "local", draft: false };
        return null;
    }

    // ------------------------------------------------------------ conversation
    let pendingTurn = null; // { sessionId, askedAt, cards: Map }

    async function ensureVoiceSession(target) {
        if (target.sessionId) return target;
        const directory = target.directory || (Composer.Directory ? Composer.Directory() : undefined);
        const body = { title: "گفت‌وگو با سعید" };
        if (directory) body.location = { directory };
        // inherit the model the user has picked in the composer (e.g. IranRouter / DeepSeek)
        try {
            const m = Composer.Model ? Composer.Model() : null;
            if (m && m.providerId && m.modelId) {
                const model = { providerID: m.providerId, id: m.modelId };
                if (m.variant) model.variant = m.variant;
                body.model = model;
            }
            const agent = Composer.Agent ? Composer.Agent() : null;
            if (agent) body.agent = agent;
        } catch (e) {}
        const res = await Server.RequestAsync("POST", "/api/session", body, { server: target.serverId || "local" });
        if (!res.ok || !res.json || !res.json.data) throw new Error(res.error || "ساخت سشن نشد");
        const info = res.json.data;
        const sessionId = info.id || info.sessionID;
        voice.Set({ ...voice.Get(), sessionId, serverId: target.serverId || "local" });
        st.sessionId = sessionId;
        return { sessionId, serverId: target.serverId || "local", draft: false, directory };
    }

    async function askAgent(text, target, opts) {
        let tgt = target;
        const wasCreated = !target.sessionId;
        try {
            tgt = await ensureVoiceSession(target);
            if (!tgt.sessionId) throw new Error("سشن ساخته نشد");
        } catch (e) {
            setError(e && e.message ? e.message : "سشن ساخته نشد");
            return;
        }
        const server = tgt.serverId || "local";
        pendingTurn = { sessionId: tgt.sessionId, server, askedAt: Date.now(), wasCreated, showChat: !!(opts && opts.showChat) };
        if (wasCreated && opts && opts.showChat) {
            try {
                const Tabs = ctx.GetService("Tabs");
                Tabs && Tabs.Open({ sessionId: tgt.sessionId, server, focus: false });
            } catch (e) {}
        }
        setPhase("thinking");
        const res = await Server.RequestAsync("POST", `/api/session/${encodeURIComponent(tgt.sessionId)}/prompt`, { text }, { server });
        if (!res.ok) {
            pendingTurn = null;
            setError("ارسال پیام نشد: " + (res.error || res.status));
        }
    }

    function extractAssistantText(message) {
        if (!message) return "";
        const content = message.content || message.parts || [];
        const pieces = [];
        for (const c of content) {
            if (!c) continue;
            if (c.type === "text" && typeof c.text === "string") pieces.push(c.text);
        }
        return pieces.join("\n").trim();
    }

    async function fetchLastAssistant(sessionId, server) {
        try {
            const res = await Server.RequestAsync(
                "GET",
                `/api/session/${encodeURIComponent(sessionId)}/message?type=assistant&limit=1&order=desc`,
                null,
                { server }
            );
            if (!res.ok || !res.json) return { text: "", raw: null };
            const list = res.json.data || res.json.messages || [];
            const msg = list[0];
            return { text: extractAssistantText(msg), raw: msg };
        } catch (e) {
            return { text: "", raw: null };
        }
    }

    async function onTurnFinished(sessionId, server, outcome) {
        const turn = pendingTurn;
        if (!turn || turn.sessionId !== sessionId) return;
        pendingTurn = null;
        if (outcome === "failed") {
            setError("پاسخ ایجنت با خطا تمام شد.");
            return;
        }
        if (outcome === "interrupted") {
            setPhase("idle");
            return;
        }
        // the final assistant message may land a moment after the execution event
        let found = { text: "", raw: null };
        for (let i = 0; i < 8; i++) {
            found = await fetchLastAssistant(sessionId, server);
            if (found.text) break;
            await task.wait(0.25);
        }
        if (!found.text) {
            if (st.listening) {
                setPhase("idle");
                armListening();
            } else setPhase("idle");
            return;
        }
        st.lastReply = found.text.slice(0, 240);
        if (settings().reply) await speakReply(found.text);
        if (st.listening) {
            setPhase("idle");
            armListening(0.35);
        } else {
            setPhase("done");
            task.delay(0.8, () => {
                if (st.phase === "done") setPhase("idle");
            });
        }
    }

    // ------------------------------------------------------------------ speech
    function cleanForSpeech(text) {
        return String(text || "")
            .replace(/```[\s\S]*?```/g, " ")
            .replace(/`([^`]+)`/g, "$1")
            .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
            .replace(/https?:\/\/\S+/g, " ")
            .replace(/[*_#>|~]/g, " ")
            .replace(/\s+/g, " ")
            .trim()
            .slice(0, 1400);
    }

    async function speakReply(text) {
        const clean = cleanForSpeech(text);
        if (!clean) return;
        const token = ++speakingToken;
        setPhase("speaking");
        try {
            const res = await bridge.speak(clean);
            if (token !== speakingToken) return;
            const bytes = res && res.path ? await readFileBytes(res.path) : null;
            if (bytes && bytes.length > 100) {
                await Audio.PlayBytesAsync(bytes, res.mime || "audio/mpeg", { volume: 1 });
            } else {
                await Audio.SpeakAsync(clean, { rate: 1.05 });
            }
        } catch (e) {
            log("speak failed:", e && e.message);
            try {
                await Audio.SpeakAsync(clean, { rate: 1.05 });
            } catch (e2) {
                /* ignore */
            }
        }
        if (token !== speakingToken) return;
    }

    async function readFileBytes(path) {
        // App files are confined to our dirs; the worker writes to the shared temp folder.
        // Read through a tiny PowerShell copy into our TempDir which App can read.
        try {
            const name = `tts_${Date.now()}.mp3`;
            const res = await Process.RunAsync({
                program: "powershell.exe",
                args: [
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    `Copy-Item -LiteralPath '${String(path).replace(/'/g, "''")}' -Destination '${(App.TempDir() + "\\" + name).replace(/'/g, "''")}' -Force`,
                ],
                timeout: 10,
                encoding: "bytes",
            });
            if (!res.ok) return null;
            const bytes = await App.ReadDataBytesAsync(name, { temp: true });
            App.DeleteDataFileAsync(name, { temp: true }).catch(() => {});
            return bytes;
        } catch (e) {
            log("readFileBytes failed:", e && e.message);
            return null;
        }
    }

    function stopSpeaking() {
        speakingToken++;
        try {
            Audio.Stop();
        } catch (e) {}
        try {
            Audio.StopSpeaking();
        } catch (e) {}
    }

    // ------------------------------------------------------------- hotkey
    function onHotkeyDown() {
        if (st.phase === "transcribing" || st.phase === "thinking") return;
        if (st.phase === "speaking") {
            speakingToken++;
            stopSpeaking();
        }
        st.hold = "hotkey";
        if (releaseTimer) {
            task.cancel(releaseTimer);
            releaseTimer = null;
        }
        beginRecording();
    }

    function onHotkeyUp() {
        if (st.hold !== "hotkey" || st.phase !== "recording") return;
        st.hold = null;
        finishRecording();
    }

    // The worker's global hotkey events arrive from a background thread; marshal to the UI loop.
    function armListening(delay = 0.25) {
        if (!st.listening) return;
        if (hopTimer) task.cancel(hopTimer);
        hopTimer = task.delay(delay, () => {
            hopTimer = null;
            if (st.listening && st.phase === "idle") beginRecording();
        });
    }

    function toggleConversation(showChat) {
        st.listening = !st.listening;
        voice.Set({ ...voice.Get(), autoListen: st.listening });
        notify();
        if (st.listening) {
            // like Skydive: the voice session opens in the main view so you can watch the conversation
            const prev = voice.Get() || {};
            if (showChat && prev.sessionId) {
                try {
                    const Tabs = ctx.GetService("Tabs");
                    Tabs && Tabs.Open({ sessionId: prev.sessionId, server: prev.serverId || "local", focus: false });
                } catch (e) {}
            }
            if (st.phase === "speaking") {
                speakingToken++;
                stopSpeaking();
                task.delay(0.15, () => st.phase === "speaking" && setPhase("idle"));
            }
            Toast.Info("گفت‌وگوی صوتی روشن شد", "حرف بزن؛ پاسخ را می‌شنوی و دوباره گوش می‌دهم.");
            if (st.phase === "idle") armListening(0.2);
        } else {
            if (hopTimer) {
                task.cancel(hopTimer);
                hopTimer = null;
            }
            if (st.phase === "speaking") {
                speakingToken++;
                stopSpeaking();
                setPhase("idle");
            }
            if (st.phase === "recording") cancelCapture();
            if (st.phase === "recording" || st.phase === "transcribing") setPhase("idle");
            Toast.Info("گفت‌وگوی صوتی خاموش شد");
        }
    }

    // ------------------------------------------------------------- events
    Server.OnEvent("session.execution.", { server: "*" }).Connect((event) => {
        const data = event.data?.data ?? event.data;
        const sid = data?.sessionID || data?.sessionId;
        if (!sid || !pendingTurn || sid !== pendingTurn.sessionId) return;
        if (event.type === "session.execution.succeeded") onTurnFinished(sid, event.serverId || event.server || "local", "succeeded");
        else if (event.type === "session.execution.failed") onTurnFinished(sid, event.serverId || event.server || "local", "failed");
        else if (event.type === "session.execution.interrupted") onTurnFinished(sid, event.serverId || event.server || "local", "interrupted");
    });

    ctx.Disposing.Connect(() => {
        try {
            if (capture) capture.Cancel();
        } catch (e) {}
        bridge.stop();
    });

    // -------------------------------------------------------------- softkey
    // A window-level fallback for the push-to-talk key. The worker owns `right ctrl`
    // globally; this makes the same key work while the app window has focus even if the
    // global hook could not start.
    let softDown = false;
    function onSoftKeyDown() {
        if (softDown) return;
        softDown = true;
        if (!bridge.isReady()) return; // the worker's hook is the primary path
        if (st.hold !== "hotkey") onHotkeyDown();
    }
    function onSoftKeyUp() {
        if (!softDown) return;
        softDown = false;
        if (st.hold === "hotkey") onHotkeyUp();
    }

    // ---------------------------------------------------------------- orb UI
    function orbShapes(dark) {
        const c = COLORS[st.phase] || COLORS.idle;
        const t = (Date.now() - st.since) / 1000;
        const pulse = 0.5 + 0.5 * Math.sin(t * 2.4);
        const shapes = [];

        // halo: a soft ring/disc behind the sphere, breathing when idle, loud when recording
        if (st.phase === "recording") {
            const r = 33 + 5 * st.level + 2 * pulse;
            shapes.push({ kind: "circle", center: [ORB / 2, ORB / 2], radius: r, fill: ui.hex(c + "26") });
            shapes.push({ kind: "circle", center: [ORB / 2, ORB / 2], radius: 30 + 3 * st.level, fill: ui.hex(c + "40") });
        } else if (st.phase === "speaking") {
            const r = 33 + 6 * (0.4 + 0.6 * Math.abs(Math.sin(t * 5.5)));
            shapes.push({ kind: "circle", center: [ORB / 2, ORB / 2], radius: r, fill: ui.hex(c + "2E") });
        } else if (st.phase === "idle") {
            shapes.push({ kind: "circle", center: [ORB / 2, ORB / 2], radius: 33 + 2.5 * pulse, fill: ui.hex(c + "1F") });
        } else {
            shapes.push({ kind: "circle", center: [ORB / 2, ORB / 2], radius: 34, fill: ui.hex(c + "26") });
        }

        // glass sphere
        const cx = ORB / 2;
        shapes.push({
            kind: "circle",
            center: [cx, cx],
            radius: 29,
            gradient: {
                kind: "radial",
                center: [cx - 8, cx - 10],
                radius: 44,
                stops: [
                    { offset: 0, color: ui.hex(dark ? "#FFFFFF55" : "#FFFFFFCC") },
                    { offset: 0.35, color: ui.hex(c + "E6") },
                    { offset: 1, color: ui.hex(dark ? "#0B0B0FCC" : "#1C1C1EE6") },
                ],
            },
        });
        // glossy top-left highlight
        shapes.push({
            kind: "path",
            d: `M ${cx - 22} ${cx - 6} A 23 23 0 0 1 ${cx - 4} ${cx - 23} A 20 26 0 0 0 ${cx - 22} ${cx - 6} Z`,
            fill: ui.hex("#FFFFFF66"),
        });
        // rim
        shapes.push({ kind: "circle", center: [cx, cx], radius: 29, stroke: ui.hex("#FFFFFF33"), strokeWidth: 1.2 });

        // glyph / bars
        const white = ui.hex("#FFFFFF");
        if (st.phase === "recording") {
            // 5 voice-reactive bars
            const baseY = cx;
            const heights = st.levels.map((v, i) => 5 + Math.round(v * 22));
            for (let i = 0; i < 5; i++) {
                const x = cx - 16 + i * 8;
                const h = heights[i];
                shapes.push({
                    kind: "rect",
                    rect: [x - 1.8, baseY - h / 2, 3.6, h],
                    radius: 1.8,
                    fill: white,
                });
            }
        } else if (st.phase === "transcribing" || st.phase === "thinking") {
            // spinner arc + 3 dots
            const a0 = (t * 6) % (Math.PI * 2);
            shapes.push({ kind: "arc", center: [cx, cx], radius: 14, startAngle: a0, endAngle: a0 + Math.PI * 1.25, stroke: white, strokeWidth: 2.6, cap: "round" });
            for (let i = 0; i < 3; i++) {
                const on = Math.floor(t * 3) % 3 === i ? 1 : 0.35;
                shapes.push({ kind: "circle", center: [cx - 7 + i * 7, cx + 26], radius: 2, fill: ui.hex(on > 0.5 ? "#FFFFFFFF" : "#FFFFFF59") });
            }
        } else if (st.phase === "speaking") {
            // concentric sound rings
            for (let i = 0; i < 3; i++) {
                const ph = (t * 1.6 + i / 3) % 1;
                shapes.push({ kind: "circle", center: [cx, cx], radius: 5 + ph * 17, stroke: ui.hex(`#FFFFFF${Math.round((1 - ph) * 150).toString(16).padStart(2, "0")}`), strokeWidth: 2 });
            }
            shapes.push({ kind: "circle", center: [cx, cx], radius: 4.5, fill: white });
        } else if (st.phase === "done") {
            // check mark
            shapes.push({ kind: "polyline", points: [[cx - 11, cx + 1], [cx - 3, cx + 9], [cx + 12, cx - 8]], color: white, width: 3.4, cap: "round", join: "round" });
        } else if (st.phase === "error") {
            shapes.push({ kind: "rect", rect: [cx - 2, cx - 13, 4, 15], radius: 2, fill: white });
            shapes.push({ kind: "circle", center: [cx, cx + 9], radius: 2.6, fill: white });
        } else {
            // idle microphone glyph
            shapes.push({ kind: "rect", rect: [cx - 5, cx - 14, 10, 17], radius: 5, fill: white });
            shapes.push({ kind: "arc", center: [cx, cx - 1], radius: 11, startAngle: 0.15, endAngle: Math.PI - 0.15, stroke: white, strokeWidth: 2.2, cap: "round" });
            shapes.push({ kind: "line", from: [cx, cx + 10], to: [cx, cx + 15], color: white, width: 2.2, cap: "round" });
            shapes.push({ kind: "line", from: [cx - 6, cx + 15], to: [cx + 6, cx + 15], color: white, width: 2.2, cap: "round" });
        }
        return shapes;
    }

    function statusLine() {
        if (st.phase === "transcribing") return "در حال تبدیل صدا…";
        if (st.phase === "thinking") {
            const s = Math.floor((Date.now() - st.since) / 1000);
            return `فکر می‌کنم… ${s} ثانیه`;
        }
        if (st.phase === "speaking") return "دارم جواب می‌دهم…";
        if (st.phase === "recording") return "حرف بزن…";
        if (st.phase === "error") return st.error || "خطا";
        if (st.listening) return "گفت‌وگو روشن است — حرف بزن";
        return settings().mode === "conversation" ? "گفت‌وگو — کلید را نگه دار" : "نگه دار و حرف بزن";
    }

    ctx.AddTitlebarItem({
        id: "orb",
        show: () => ({
            label: `سعید · ${STATE_TEXT[st.phase] || ""}${st.listening ? " · گفت‌وگو" : ""}`,
            title: "سعید — دستیار صوتی",
            icon: "orb",
            pressed: st.phase === "recording",
            busy: st.phase === "transcribing" || st.phase === "thinking",
        }),
        run: () => {
            if (st.listening) toggleConversation();
            else orbClick();
        },
    });

    ctx.AddComposerPill({
        id: "saeed",
        order: 10,
        show: (props) => {
            const speakingNow = st.phase === "recording" || st.phase === "transcribing" || st.phase === "speaking" || st.phase === "thinking";
            if (!speakingNow && !st.listening) return null;
            const label = st.phase === "recording" ? "در حال ضبط…" : st.phase === "transcribing" ? "تبدیل…" : st.phase === "thinking" ? "فکر کردن…" : st.phase === "speaking" ? "پاسخ صوتی…" : "گفت‌وگوی صوتی";
            return {
                label,
                icon: "orb",
                tone: st.phase === "recording" ? "danger" : st.phase === "speaking" ? "success" : "accent",
                title: "سعید — دستیار صوتی",
                rows: [
                    {
                        id: "toggle",
                        label: st.listening ? "خاموش کردن گفت‌وگوی صوتی" : "روشن کردن گفت‌وگوی صوتی",
                        icon: st.listening ? "stop" : "orb",
                        run: () => toggleConversation(true),
                    },
                    {
                        id: "stop",
                        label: "قطع صحبت / لغو",
                        icon: "close",
                        run: () => cancelAll(),
                    },
                ],
            };
        },
    });

    function orbClick() {
        if (st.phase === "speaking") {
            speakingToken++;
            stopSpeaking();
            setPhase("idle");
            return;
        }
        if (st.phase === "recording") {
            finishRecording();
            return;
        }
        if (st.phase === "transcribing" || st.phase === "thinking") return;
        if (st.phase === "error") {
            st.error = "";
            setPhase("idle");
        }
        beginRecording();
    }

    function cancelAll() {
        speakingToken++;
        stopSpeaking();
        if (hopTimer) {
            task.cancel(hopTimer);
            hopTimer = null;
        }
        if (st.phase === "recording") cancelCapture();
        pendingTurn = null;
        if (st.phase !== "idle") setPhase("idle");
    }

    // Floating orb bottom-right, drawn above the app. Empty area lets clicks through.
    ctx.AddSlot({
        id: "hud",
        at: "window.overlay",
        render: (view, props) => {
            const w = props.width || 1200;
            const h = props.height || 800;
            const left = Math.max(12, w - HUD_W - 22);
            const top = Math.max(12, h - HUD_H - 26);
            const version = `${signalPhase}|${signalLevel}|${Math.floor((Date.now() - st.since) / 500)}|${view.dark ? 1 : 0}`;
            return view.Memo("saeed-hud", version, () => {
                const c = COLORS[st.phase] || COLORS.idle;
                const label = statusLine();
                return ui.box(
                    { key: "saeed-orb-wrap", pin: { left, top }, w: HUD_W, h: HUD_H },
                    [
                        ui.box(
                            {
                                key: "orb",
                                w: ORB,
                                h: ORB,
                                radius: ORB / 2,
                                cursor: "pointer",
                                role: "button",
                                label: "سعید — شروع/توقف ضبط",
                                help: "کلیک: شروع/توقف ضبط · راست‌Ctrl: نگه دار و حرف بزن",
                                onPress: () => orbClick(),
                            },
                            [
                                ui.canvas({
                                    key: "cnv",
                                    w: ORB,
                                    h: ORB,
                                    viewBox: [ORB, ORB],
                                    shapes: orbShapes(view.dark),
                                }),
                            ]
                        ),
                        ui.box(
                            {
                                key: "chip",
                                pin: { left: 0, top: ORB + 2 },
                                w: HUD_W,
                                px: 10,
                                py: 6,
                                radius: 14,
                                fill: ui.hex(view.dark ? "#1C1C1EEB" : "#FFFFFFF2"),
                                border: ui.hex(view.dark ? "#FFFFFF1F" : "#00000014"),
                                shadow: "floating",
                            },
                            [
                                ui.row({ gap: 6, align: "center", w: "full" }, [
                                    ui.box({ w: 8, h: 8, radius: 4, fill: ui.hex(c) }),
                                    ui.text(label, {
                                        size: 11.5,
                                        weight: "medium",
                                        color: view.dark ? "text-base" : "text-strong",
                                        truncate: true,
                                        grow: 1,
                                    }),
                                    st.listening
                                        ? ui.iconButton({
                                              key: "stop",
                                              icon: "close",
                                              size: "small",
                                              label: "قطع گفت‌وگوی صوتی",
                                              onPress: () => toggleConversation(),
                                          })
                                        : null,
                                ]),
                            ].filter(Boolean)
                        ),
                    ]
                );
            });
        },
    });

    // ----------------------------------------------------------------- panels
    ctx.AddPanel({
        id: "voice",
        title: "سعید",
        description: "دستیار صوتی: تاریخچهٔ گفت‌وگو و تنظیمات سریع",
        icon: "orb",
        order: 40,
        render: (view, props) => {
            const s = settings();
            const c = COLORS[st.phase] || COLORS.idle;
            const status = statusLine();
            return ui.col({ w: "full", h: "full", pad: 16, gap: 12, scrollY: true }, [
                ui.row({ gap: 12, align: "center", w: "full" }, [
                    ui.box(
                        { w: 46, h: 46, radius: 23, cursor: "pointer", role: "button", label: "شروع/توقف", onPress: () => orbClick() },
                        [ui.canvas({ w: 46, h: 46, viewBox: [ORB, ORB], shapes: orbShapes(view.dark) })]
                    ),
                    ui.col({ gap: 2, grow: 1 }, [
                        ui.text("سعید", { size: 15, weight: "semibold", color: "text-strong" }),
                        ui.text(status, { size: 12, color: "text-weak" }),
                    ]),
                    ui.button({
                        text: st.listening ? "قطع گفت‌وگو" : "گفت‌وگوی صوتی",
                        icon: st.listening ? "stop" : "orb",
                        variant: st.listening ? "danger" : "primary",
                        size: "small",
                        onPress: () => toggleConversation(),
                    }),
                ]),
                ui.settingsList({ title: "حالت", w: "full" }, [
                    ui.settingsRow(
                        { id: "sv-mode", title: "حالت پیش‌فرض", description: "«تایپ» متن را در کادر پیام می‌گذارد؛ «گفت‌وگو» می‌پرسد و جواب را می‌خواند." },
                        ui.segmented({
                            items: [
                                { id: "talk", label: "تایپ", icon: "outline-text" },
                                { id: "conversation", label: "گفت‌وگو", icon: "orb" },
                            ],
                            value: s.mode,
                            showLabels: true,
                            onChange: (e) => {
                                cfg.Set({ ...settings(), mode: e.value === "conversation" ? "conversation" : "talk" });
                                notify();
                            },
                        })
                    ),
                    ui.settingsRow(
                        { id: "sv-reply", title: "خواندن پاسخ با صدا", description: "پاسخ ایجنت در حالت گفت‌وگو با صدای طبیعی خوانده شود." },
                        ui.switch({
                            checked: s.reply !== false,
                            onChange: (e) => {
                                cfg.Set({ ...settings(), reply: !!e.checked });
                                notify();
                            },
                        })
                    ),
                ]),
                ui.settingsList({ title: "تاریخچه", w: "full" }, [
                    ui.settingsRow(
                        { id: "sv-heard", title: "آخرین چیزی که شنیده شد", description: st.lastHeard || "هنوز چیزی نگفته‌ای." },
                        null
                    ),
                    ui.settingsRow(
                        { id: "sv-reply-last", title: "آخرین پاسخ", description: st.lastReply || "هنوز پاسخی نیست." },
                        null
                    ),
                ]),
                ui.settingsList({ title: "موتور و میکروفن", w: "full" }, [
                    ui.settingsRow(
                        { id: "sv-model", title: "مدل تبدیل صدا", description: "small سریع‌تر است؛ medium دقیق‌تر ولی کندتر (بعد از تغییر برنامه را دوباره باز کن)." },
                        ui.select({
                            value: s.model || "small",
                            options: [
                                { value: "small", label: "small — سریع" },
                                { value: "medium", label: "medium — دقیق‌تر" },
                            ],
                            onChange: (e) => {
                                cfg.Set({ ...settings(), model: e.value });
                                notify();
                            },
                        })
                    ),
                    ui.settingsRow(
                        { id: "sv-refresh", title: "میکروفن‌ها", description: st.activeDevice ? `فعال: ${st.activeDevice}` : "دستگاه پیش‌فرض سیستم" },
                        ui.button({ text: "بروزرسانی", icon: "refresh", size: "small", onPress: () => pickDeviceList() })
                    ),
                ]),
                ui.row({ gap: 8, w: "full" }, [
                    ui.button({ text: "ضبط جدید", icon: "orb", variant: "outline", size: "small", onPress: () => orbClick() }),
                    ui.button({ text: "گفت‌وگوی تازه", icon: "new-session", variant: "outline", size: "small", onPress: () => newVoiceChat() }),
                    ui.button({ text: "لغو همه", icon: "close", variant: "outline", size: "small", onPress: () => cancelAll() }),
                ]),
            ]);
        },
    });

    // --------------------------------------------------------------- commands
    ctx.AddCommand({
        id: "toggle",
        title: "سعید: شروع / توقف ضبط صدا",
        description: "ضبط از میکروفن و تبدیل به متن (تایپ در کادر پیام یا پرسش از ایجنت)",
        keywords: "saeed voice mic record voice سعید صدا میکروفن ضبط",
        group: "سعید",
        section: "prompt",
        bind: "mod+shift+v",
        slash: { name: "saeed" },
        run: () => orbClick(),
    });
    ctx.AddCommand({
        id: "conversation",
        title: "سعید: گفت‌وگوی صوتی (بشنو و جواب بده)",
        description: "گفت‌وگوی پیوسته با ایجنت: حرف بزن، جواب را می‌شنوی و دوباره گوش می‌دهد",
        keywords: "saeed voice conversation skydive سعید گفتگو مکالمه صوتی",
        group: "سعید",
        section: "prompt",
        bind: "mod+shift+space",
        slash: { name: "saeed-talk" },
        run: () => {
            const next = !st.listening;
            toggleConversation(true);
            if (next) {
                task.delay(0.9, () => {
                    if (!st.listening || pendingTurn || st.phase !== "idle") return;
                    const typed = (Composer.Text ? Composer.Text() : "").trim();
                    if (typed) askTyped();
                });
            }
        },
    });
    ctx.AddCommand({
        id: "ask",
        title: "سعید: پرسیدن متن کادر پیام با پاسخ صوتی",
        description: "متنی که در کادر پیام نوشته‌ای را از ایجنت می‌پرسد، پاسخ را می‌خواند و در کادر پیام هم می‌گذارد",
        keywords: "saeed ask speak read aloud سعید بپرس صدا خواندن",
        group: "سعید",
        section: "prompt",
        bind: "mod+shift+alt+v",
        run: () => askTyped(),
    });
    ctx.AddCommand({
        id: "new-chat",
        title: "سعید: گفت‌وگوی صوتی تازه",
        description: "سشن صوتی قبلی را کنار می‌گذارد و گفت‌وگوی تازه‌ای با ایجنت شروع می‌کند",
        keywords: "saeed new chat reset voice سعید گفتگو تازه جدید",
        group: "سعید",
        section: "session",
        run: () => newVoiceChat(),
    });
    ctx.AddCommand({
        id: "panel",
        title: "سعید: باز کردن پنل صوتی",
        group: "سعید",
        section: "session",
        run: () => ctx.GetService("Layout").OpenPanel("voice"),
    });
    ctx.AddCommand({
        id: "stop",
        title: "سعید: قطع صحبت و لغو",
        group: "سعید",
        section: "prompt",
        hidden: true,
        enabled: () => isTalking() || st.listening,
        run: () => cancelAll(),
    });

    function newVoiceChat() {
        if (pendingTurn) return Toast.Info("سعید", "یک پرسش در جریان است؛ اول لغو کن.");
        if (st.phase === "recording") cancelCapture();
        if (st.phase === "speaking") {
            speakingToken++;
            stopSpeaking();
        }
        voice.Set({ ...voice.Get(), sessionId: null, serverId: null });
        st.sessionId = null;
        st.serverId = null;
        st.lastHeard = "";
        st.lastReply = "";
        if (st.phase !== "idle") setPhase("idle");
        Toast.Info("سعید", "گفت‌وگوی تازه آماده است.");
        notify();
    }

    async function askTyped() {
        const typed = (Composer.Text ? Composer.Text() : "").trim();
        if (!typed) {
            Toast.Info("سعید", "اول متن سوالت را در کادر پیام بنویس.");
            return;
        }
        st.lastHeard = typed;
        const target = { sessionId: null, serverId: "local", draft: true, directory: Composer.Directory ? Composer.Directory() : undefined };
        const s = settings();
        if (s.reply === false) {
            // without a spoken reply, ask in the active session and leave the answer in the chat
            const t = await resolveTarget();
            if (!t) return setError("سشن فعالی نیست. اول یک چت باز کن.");
            await deliver(typed);
            return;
        }
        await askAgent(typed, target, { showChat: true });
    }

    // ----------------------------------------------------------- boot / setup
    st.listening = !!(voice.Get() || {}).autoListen;
    if (st.listening) st.phase = "idle";
    signalPhase = `${st.phase}|${st.transcriptOpen}|${st.error}|${st.activeDevice}|${st.lastHeard}|${st.lastReply}`;
    pickDeviceList();
    startWorker();
});
