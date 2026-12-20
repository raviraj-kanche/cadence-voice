import SwiftUI
@preconcurrency import AVFoundation

enum Page: String, CaseIterable, Identifiable {
    case call = "Voice Call", memory = "Memory", models = "Models", settings = "Settings"
    var id: Self { self }
    var icon: String {
        switch self {
        case .call: "mic"
        case .memory: "square.3.layers.3d"
        case .models: "cpu"
        case .settings: "gearshape"
        }
    }
}

@MainActor @Observable
final class Levels {
    var input: Float = 0
    var output: Float = 0
}

@MainActor @Observable
final class Session {
    let engine = Engine()
    let levels = Levels()
    let prefs = Preferences()
    var page: Page = .call
    var active = false
    var testing = false
    var muted = false
    var speaking = false
    var thinking = false
    var connected = false
    var started = Date()
    var warning = ""
    var history = [String]()
    var notes = [Note]()
    var suggestions = [Suggestion]()
    var reviewing: Suggestion?
    var interruptions = 0
    var discarded = 0
    var contextTurns = 0
    var summarized = false
    var flushLatency: Int?
    var search = ""
    var editing: Note?
    var pendingDelete: Note?
    var erase = false
    var detector = 0
    var queued = 0
    var latency = 0
    var speed = 0.0
    var privateCall = UserDefaults.standard.bool(forKey: "privateDefault") {
        didSet {
            memoryRequest += 1
            notes.removeAll()
            suggestions.removeAll()
            reviewing = nil
            pendingDelete = nil
            erase = false
            search = ""
            editing = nil
            history.removeAll()
            if privateCall { page = .call } else { Task { await memory() } }
        }
    }
    var occupied: Bool { active || testing }
    var canStart: Bool { engine.ready && engine.snapshot?.busy == false && !occupied }
    var state: String {
        if testing { return "Testing microphone" }
        if !active {
            if engine.ready { return engine.snapshot?.busy == true ? "Call in use" : "Ready to talk" }
            return engine.process?.isRunning == true && engine.snapshot == nil ? "Starting engine…" : engine.label
        }
        if !connected { return "Connecting…" }
        if muted { return "Muted" }
        if speaking { return "Speaking…" }
        return thinking ? "Thinking…" : "Listening…"
    }

    @ObservationIgnored private var audio: DuplexAudio?
    @ObservationIgnored private var socket: URLSessionWebSocketTask?
    @ObservationIgnored private var output: AsyncStream<URLSessionWebSocketTask.Message>.Continuation?
    @ObservationIgnored private var preview: AVAudioPlayer?
    private var serial = 0
    private var version = 0
    private var current: Int?
    private var pending = 0
    private var done = false
    private var newLine = true
    private var startedMonitor = false
    private var memoryRequest = 0
    private var lastJobs = -1
    private var lastTitleRevision: Int?

    func monitor() {
        guard !startedMonitor else { return }
        startedMonitor = true
        Task {
            await engine.poll()
            if prefs.autoLoad && engine.snapshot == nil && engine.problem.isEmpty { engine.load(prefs.backend) }
            while !Task.isCancelled {
                await engine.poll()
                if let status = engine.snapshot, status.loaded,
                   lastJobs != status.jobs_processed || lastTitleRevision != status.title_revision {
                    lastTitleRevision = status.title_revision
                    lastJobs = status.jobs_processed
                    await memory()
                }
                if engine.snapshot == nil {
                    lastJobs = -1
                    notes = []
                    suggestions = []
                }
                try? await Task.sleep(for: .seconds(2))
            }
        }
    }

    func memory(_ action: String = "list", id: Int? = nil, text: String = "", pair: Suggestion? = nil) async {
        guard !privateCall, engine.ready else { return }
        memoryRequest += 1
        let request = memoryRequest
        do {
            var payload: [String: Any] = ["action": action, "text": text]
            if let id { payload["id"] = id }
            if let pair {
                payload["pair"] = try JSONSerialization.jsonObject(with: JSONEncoder().encode(pair))
            }
            let body = try JSONSerialization.data(withJSONObject: payload)
            let data = try await engine.api.post("/memory", body: body)
            guard !privateCall, memoryRequest == request else { return }
            notes = try JSONDecoder().decode([Note].self, from: data)
            if ["edit","delete","erase","merge","confirm","dismiss_candidate"].contains(action) { history = [] }
            suggestions = []
            guard prefs.suggestions, page == .memory, !occupied else { return }
            let review = try await engine.api.post("/memory", body: Data(#"{"action":"review"}"#.utf8))
            guard !privateCall, prefs.suggestions, memoryRequest == request else { return }
            let pairs = try JSONDecoder().decode([Suggestion].self, from: review)
            let revisions = Dictionary(uniqueKeysWithValues: notes.map { ($0.id, $0.updated) })
            suggestions = pairs.filter {
                revisions[$0.first] == $0.firstUpdated && revisions[$0.second] == $0.secondUpdated
            }
        } catch {
            if !privateCall && memoryRequest == request { warning = error.localizedDescription }
        }
    }

    func start(test: Bool = false) {
        guard !occupied, test || canStart else { return }
        preview?.stop()
        warning = ""
        serial += 1
        let ticket = serial
        testing = test
        active = !test
        if !test {
            history = []; detector = 0; latency = 0; speed = 0
            interruptions = 0; discarded = 0; flushLatency = nil
            contextTurns = 0; summarized = false
        }
        Task {
            let allowed = await AVCaptureDevice.requestAccess(for: .audio)
            guard ticket == serial else { return }
            guard allowed else { end("Allow microphone access in System Settings → Privacy & Security → Microphone."); return }
            do {
                let io = DuplexAudio()
                audio = io
                try io.start(input: prefs.input, output: prefs.output, echo: prefs.echo, changed: { [weak self] in
                    if self?.serial == ticket { self?.end("Audio device changed. Start again to reconnect.") }
                }, receive: { [weak self, weak io] bytes, rms, voice in
                    guard let self, serial == ticket else { return }
                    if let bytes {
                        if active, case .dropped = output?.yield(.data(bytes)) {
                            end("The audio queue filled. Reconnect to start a fresh call.")
                        }
                    } else {
                        if rms < 0 { end("Audio conversion failed."); return }
                        levels.input = rms
                        io?.duck(voice)
                    }
                }, meter: { [weak self] rms in
                    if self?.serial == ticket { self?.levels.output = rms }
                })
                if test {
                    try await Task.sleep(for: .seconds(10))
                    if ticket == serial { end() }
                    return
                }
                started = Date()
                let ws = try engine.api.socket(mode: privateCall ? "private" : "on")
                socket = ws
                let (stream, sender) = AsyncStream<URLSessionWebSocketTask.Message>.makeStream(bufferingPolicy: .bufferingOldest(24))
                output = sender
                Task { [weak self] in
                    do {
                        for await msg in stream {
                            guard self?.serial == ticket else { return }
                            try await ws.send(msg)
                        }
                    } catch { if self?.serial == ticket { self?.end(error.localizedDescription) } }
                }
                send("configure", ["voice": prefs.voice, "length": prefs.length, "tone": prefs.tone,
                                   "instructions": prefs.instructions, "extended": prefs.extended,
                                   "expression": prefs.expression, "pause": prefs.pause])
                send("rasp", ["voice":prefs.voice, "value": Int((prefs.rasp * 100).rounded())])
                send("ack", ["value":prefs.ack])
                while serial == ticket {
                    let msg = try await ws.receive()
                    guard serial == ticket else { break }
                    guard case .string(let string) = msg else { continue }
                    try receive(JSONDecoder().decode(Packet.self, from: Data(string.utf8)))
                }
            } catch {
                if serial == ticket { end(error.localizedDescription) }
            }
        }
    }

    func send(_ type: String, _ data: [String: Any] = [:]) {
        var json = data
        json["type"] = type
        if let current { json["id"] = current }
        if let bytes = try? JSONSerialization.data(withJSONObject: json) {
            output?.yield(.string(String(decoding: bytes, as: UTF8.self)))
        }
    }

    func flush() {
        version += 1
        audio?.flush()
        pending = 0
        done = false
        speaking = false
        thinking = false
        newLine = true
        levels.output = 0
    }

    func stopReply() { send("stop"); flush(); current = nil }
    func clear() { history = []; contextTurns = 0; summarized = false; if active { send("clear"); flush(); current = nil; audio?.capture?.reset() } }
    func mute() {
        muted.toggle()
        audio?.capture?.mute(muted)
        if muted { audio?.stopAcknowledgment() }
        send("ack", ["value":prefs.ack && !muted])
    }

    func end(_ message: String = "") {
        serial += 1
        flush()
        output?.finish()
        output = nil
        socket?.cancel(with: .normalClosure, reason: nil)
        socket = nil
        audio?.stop()
        audio = nil
        current = nil
        active = false
        testing = false
        connected = false
        muted = false
        levels.input = 0
        contextTurns = 0
        summarized = false
        if privateCall { history = [] }
        warning = message
        Task { await engine.poll() }
    }

    private func idle() {
        if pending == 0 && done {
            speaking = false
            thinking = false
            send("playing", ["value": false])
        }
    }

    func receive(_ msg: Packet) throws {
        if msg.type == "flush" {
            flush()
            current = msg.id
            connected = true
            if let count = msg.interruptions, count > interruptions { send("flushed") }
            interruptions = msg.interruptions ?? interruptions
            discarded = msg.discarded ?? discarded
        }
        guard current == msg.id else { return }
        switch msg.type {
        case "error": end(msg.message ?? "Engine error")
        case "thinking": audio?.stopAcknowledgment(); thinking = true
        case "tick": detector = msg.ms ?? 0; queued = msg.backlog ?? 0
        case "speed": speed = msg.value ?? 0
        case "context":
            contextTurns = msg.turns ?? 0
            summarized = msg.summarized ?? false
        case "flush_latency": flushLatency = msg.ms
        case "latency": latency = msg.ms ?? 0
        case "done": done = true; idle()
        case "audio", "ack":
            let ack = msg.type == "ack"
            if ack && (muted || speaking || !prefs.ack) { return }
            guard let encoded = msg.pcm, let bytes = Data(base64Encoded: encoded), let audio else { return }
            let ticket = version
            if !ack {
                pending += 1
                if !speaking { speaking = true; send("playing", ["value":true]) }
            }
            try audio.play(bytes, ack: ack) { [weak self] in
                guard let self, ticket == version, !ack else { return }
                pending -= 1
                if let text = msg.text, !text.isEmpty, let index = msg.index {
                    send("heard", ["index":index])
                    if newLine || history.isEmpty { history.append(text); newLine = false }
                    else { history[history.count-1] += " " + text }
                }
                idle()
            }
        default: break
        }
    }

    func previewVoice() {
        do {
            preview = try AVAudioPlayer(contentsOf: engine.api.root.appendingPathComponent("voices/\(prefs.voice).wav"))
            preview?.play()
        } catch { warning = error.localizedDescription }
    }
}
