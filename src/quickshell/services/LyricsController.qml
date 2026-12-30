pragma Singleton
import Quickshell
import Quickshell.Io
import QtQuick

QtObject {
    id: root
    readonly property var player: DesktopMedia.player
    readonly property string title: player && player.trackTitle ? String(player.trackTitle) : ""
    readonly property string artist: player && player.trackArtist ? String(player.trackArtist) : ""
    readonly property string album: player && player.trackAlbum ? String(player.trackAlbum) : ""
    readonly property real duration: player && player.lengthSupported ? Number(player.length) : 0
    readonly property string trackKey: title && artist ? [title, artist, Math.round(duration)].join("\u241f") : ""

    property string state: trackKey ? "loading" : "idle"
    property var lines: []
    property string plainText: ""
    property bool instrumental: false
    property string source: ""
    property bool cached: false
    property string message: ""
    readonly property int schemaVersion: 2
    property int revision: 0
    property int requestRevision: -1
    property string requestTrackKey: ""
    property string requestId: ""
    property bool outputHandled: false
    property int generation: 0
    property int retryCount: 0
    property int lastRetryAfterMs: 0
    readonly property int maxRetries: 2
    readonly property int activeIndex: activeLineAt(DesktopMedia.position)

    function activeLineAt(positionSeconds) {
        if (!lines || lines.length === 0)
            return -1;
        const raw = Number(positionSeconds);
        if (!Number.isFinite(raw) || raw < 0)
            return -1;
        let low = 0;
        let high = lines.length - 1;
        let result = -1;
        const positionMs = raw * 1000;
        while (low <= high) {
            const middle = Math.floor((low + high) / 2);
            const line = lines[middle];
            const timestamp = line ? Number(line.timestampMs) : NaN;
            if (!Number.isFinite(timestamp)) {
                high = middle - 1;
                continue;
            }
            if (timestamp <= positionMs) {
                result = middle;
                low = middle + 1;
            } else {
                high = middle - 1;
            }
        }
        return result;
    }

    function resetForTrack() {
        revision++;
        lines = [];
        plainText = "";
        instrumental = false;
        source = "";
        cached = false;
        message = "";
        retryCount = 0;
        lastRetryAfterMs = 0;
        retryTimer.stop();
        lookupDebounce.stop();
        requestTimeout.stop();
        requestId = "";
        state = trackKey ? "loading" : "idle";
        if (lookupWorker.running)
            lookupWorker.running = false;
        if (trackKey)
            lookupDebounce.restart();
    }

    function startLookup() {
        if (!trackKey)
            return;
        if (lookupWorker.running) {
            lookupDebounce.restart();
            return;
        }
        requestRevision = revision;
        requestTrackKey = trackKey;
        outputHandled = false;
        lookupWorker.requestRevision = revision;
        lookupWorker.requestTrackKey = trackKey;
        lookupWorker.requestGeneration = ++generation;
        requestId = String(revision) + ":" + String(generation);
        lookupWorker.requestId = requestId;
        state = "loading";
        message = "";
        const command = [Quickshell.env("HOME") + "/.local/bin/quattro-lyrics", "lookup", "--title", title, "--artist", artist];
        if (album)
            command.push("--album", album);
        if (duration > 0)
            command.push("--duration", String(duration));
        command.push("--request-id", requestId);
        lookupWorker.command = command;
        lookupWorker.running = true;
        requestTimeout.restart();
    }

    function scheduleRetry() {
        if (!trackKey || retryTimer.running || retryCount >= maxRetries)
            return;
        retryCount++;
        let delay = retryCount === 1 ? 1000 : 3000;
        if (lastRetryAfterMs > 0)
            delay = Math.min(Math.max(lastRetryAfterMs, 500), 30000);
        retryTimer.interval = delay;
        retryTimer.restart();
    }

    function applyResult(text, requestRevision, requestTrackKey, expectedRequestId) {
        if (requestRevision !== revision || requestTrackKey !== trackKey)
            return false;
        let result;
        try {
            result = JSON.parse(text.trim());
        } catch (error) {
            state = "error";
            message = "Lyrics are unavailable right now";
            lastRetryAfterMs = 0;
            scheduleRetry();
            return true;
        }
        if (!result || typeof result !== "object") {
            state = "error";
            message = "Lyrics are unavailable right now";
            lastRetryAfterMs = 0;
            scheduleRetry();
            return true;
        }
        if (expectedRequestId && result.requestId !== expectedRequestId)
            return false;
        if (result.schemaVersion !== schemaVersion || result.trackKey === undefined) {
            state = "error";
            message = "Lyrics are unavailable right now";
            lastRetryAfterMs = 0;
            scheduleRetry();
            return true;
        }
        state = ["synced", "plain", "instrumental", "unavailable", "error"].indexOf(result.state) >= 0 ? result.state : "error";
        lines = Array.isArray(result.lines) ? result.lines : [];
        plainText = typeof result.plainText === "string" ? result.plainText : "";
        instrumental = !!result.instrumental;
        source = typeof result.source === "string" ? result.source : "";
        cached = !!result.cached;
        message = typeof result.message === "string" ? result.message : "";
        lastRetryAfterMs = typeof result.retryAfter === "number" && Number.isFinite(result.retryAfter)
            ? Math.max(0, Math.round(result.retryAfter * 1000)) : 0;
        if (state === "error")
            scheduleRetry();
        return true;
    }

    function handleOutput(text) {
        if (lookupWorker.requestRevision !== revision
                || lookupWorker.requestTrackKey !== trackKey
                || lookupWorker.requestId !== requestId)
            return;
        const value = String(text || "");
        if (!value.trim().length)
            return;
        outputHandled = applyResult(value, lookupWorker.requestRevision,
            lookupWorker.requestTrackKey, lookupWorker.requestId);
    }

    onTrackKeyChanged: resetForTrack()
    Component.onCompleted: resetForTrack()

    property IpcHandler ipc: IpcHandler {
        target: "lyrics"
        function status(): string {
            return JSON.stringify({
                state: root.state,
                title: root.title,
                artist: root.artist,
                activeIndex: root.activeIndex,
                lineCount: root.lines.length,
                cached: root.cached,
                source: root.source
            });
        }
    }

    property Timer lookupDebounce: Timer {
        interval: 220
        repeat: false
        onTriggered: root.startLookup()
    }

    property Timer retryTimer: Timer {
        interval: 1000
        repeat: false
        onTriggered: {
            if (root.trackKey && (root.state === "error" || root.state === "loading") && !root.lookupWorker.running)
                root.startLookup();
        }
    }

    property Timer requestTimeout: Timer {
        interval: 20000
        repeat: false
        onTriggered: {
            if (!root.lookupWorker.running)
                return;
            const currentRequest = root.lookupWorker.requestRevision === root.revision
                && root.lookupWorker.requestTrackKey === root.trackKey
                && root.lookupWorker.requestId === root.requestId;
            root.lookupWorker.running = false;
            if (currentRequest) {
                root.state = "error";
                root.message = "Lyrics request timed out";
                root.lastRetryAfterMs = 0;
                root.scheduleRetry();
            }
        }
    }

    property Process lookupWorker: Process {
        property int requestRevision: -1
        property string requestTrackKey: ""
        property string requestId: ""
        property int requestGeneration: 0
        stdout: StdioCollector {
            onStreamFinished: {
                root.handleOutput(text);
            }
        }
        onExited: {
            const sameRequest = root.lookupWorker.requestRevision === root.revision
                && root.lookupWorker.requestTrackKey === root.trackKey
                && root.lookupWorker.requestId === root.requestId;
            if (sameRequest)
                root.requestTimeout.stop();
            if (sameRequest && !root.outputHandled && root.state === "loading") {
                root.state = "error";
                root.message = "Lyrics are unavailable right now";
                root.lastRetryAfterMs = 0;
                root.scheduleRetry();
            }
            if (!sameRequest && root.trackKey && root.state === "loading" && !root.lookupWorker.running)
                root.lookupDebounce.restart();
        }
    }
}
