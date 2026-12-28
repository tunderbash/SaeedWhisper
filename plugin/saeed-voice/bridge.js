// Persistent bridge to worker.py (offline faster-whisper + edge-tts), driven over JSON lines.
// The worker is spawned once per window and stays warm; requests are correlated by id.

function createBridge(Process, App, opts) {
    const { python, script, model, voice, hotkey, onHotkey, onReady, onEvent, log } = opts;
    let proc = null;
    let ready = false;
    let nextId = 1;
    const pending = new Map();
    let buffer = "";
    let starting = null;

    function handleLine(line) {
        line = String(line || "").trim();
        if (!line) return;
        let msg;
        try {
            msg = JSON.parse(line);
        } catch (e) {
            return;
        }
        if (msg.id != null && pending.has(msg.id)) {
            const p = pending.get(msg.id);
            pending.delete(msg.id);
            if (msg.ok === false) p.reject(new Error(msg.error || "worker error"));
            else p.resolve(msg);
            return;
        }
        if (msg.event === "ready") {
            ready = true;
            log && log(`worker ready in ${msg.secs}s (model ${msg.model})`);
            onReady && onReady(msg);
        } else if (msg.event === "hotkey") {
            onHotkey && onHotkey(msg.action);
        } else if (msg.event === "error") {
            log && log(`worker error: ${msg.msg}`);
            onEvent && onEvent(msg);
        } else if (msg.event === "log") {
            log && log(msg.msg);
        }
    }

    function attach(p) {
        p.Output.Connect((stream, text) => {
            buffer += text;
            let idx;
            while ((idx = buffer.indexOf("\n")) >= 0) {
                const line = buffer.slice(0, idx);
                buffer = buffer.slice(idx + 1);
                handleLine(line);
            }
        });
        p.Exited.Connect((exit) => {
            if (proc === p) {
                proc = null;
                ready = false;
            }
            for (const [, pend] of pending) pend.reject(new Error("worker exited"));
            pending.clear();
            log && log(`worker exited (code ${exit.code}${exit.error ? ", " + exit.error : ""})`);
        });
    }

    function start() {
        if (proc && proc.Running()) return Promise.resolve(ready);
        if (starting) return starting;
        starting = new Promise((resolve, reject) => {
            try {
                const args = ["-u", script, "--model", model || "small"];
                if (voice) args.push("--voice", voice);
                if (hotkey) args.push("--hotkey", hotkey);
                const env = { PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" };
                const p = Process.Spawn({
                    program: python,
                    args,
                    env,
                    keepStdin: true,
                    stderrFile: true,
                });
                proc = p;
                attach(p);
                const timer = task.delay(45, () => {
                    if (!ready) {
                        reject(new Error("worker did not become ready in time"));
                    } else {
                        resolve(true);
                    }
                });
                const check = () => {
                    if (ready) {
                        task.cancel(timer);
                        resolve(true);
                    } else if (!p.Running()) {
                        reject(new Error("worker exited before ready (is faster-whisper installed?)"));
                    } else {
                        task.delay(0.2, check);
                    }
                };
                task.delay(0.3, check);
            } catch (e) {
                reject(e);
            }
        }).finally(() => {
            starting = null;
        });
        return starting;
    }

    function request(payload, timeoutSec) {
        return new Promise((resolve, reject) => {
            if (!proc || !proc.Running()) return reject(new Error("worker not running"));
            const id = nextId++;
            let timer = null;
            if (timeoutSec) {
                timer = task.delay(timeoutSec, () => {
                    if (pending.has(id)) {
                        pending.delete(id);
                        reject(new Error("worker request timed out"));
                    }
                });
            }
            pending.set(id, {
                resolve: (v) => {
                    if (timer) task.cancel(timer);
                    resolve(v);
                },
                reject: (e) => {
                    if (timer) task.cancel(timer);
                    reject(e);
                },
            });
            const ok = proc.Write(JSON.stringify({ id, ...payload }) + "\n", false);
            if (!ok) {
                pending.delete(id);
                reject(new Error("could not write to worker"));
            }
        });
    }

    async function transcribe(wavPath, language) {
        await start();
        const res = await request({ cmd: "transcribe", path: wavPath, language: language || "auto" }, 120);
        return { text: res.text || "", lang: res.lang || "", secs: res.secs };
    }

    async function speak(text, voiceOverride) {
        await start();
        return await request({ cmd: "speak", text, voice: voiceOverride || "" }, 45);
    }

    function stop() {
        try {
            if (proc && proc.Running()) {
                proc.Write(JSON.stringify({ cmd: "quit" }) + "\n", true);
            }
        } catch (e) {
            /* ignore */
        }
        pending.clear();
        ready = false;
        proc = null;
    }

    function isReady() {
        return ready;
    }

    function running() {
        return !!(proc && proc.Running());
    }

    return { start, stop, transcribe, speak, isReady, running, request };
}

module.exports = { createBridge };
