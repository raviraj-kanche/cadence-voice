import Foundation
import AppKit

struct Snapshot: Decodable, Sendable {
    var service: String
    var `protocol`: Int
    var busy, test_memory: Bool
    var ready: [String]
    var memory, peak: Double
    var workers: [String: Double]
    var error, memory_warning, atd_backend: String
    var jobs_pending, jobs_processed: Int
    var jobs_saved, jobs_skipped, title_revision: Int?
    var memory_status: String?
    var saveLabel: String {
        jobs_pending > 0 ? "Saving…" : memory_status ?? ""
    }
    var loaded: Bool { ready.count == 3 && error.isEmpty }
}

struct Note: Codable, Identifiable, Sendable {
    var id: Int
    var kind, text, created, updated: String
    var category, current, lastMentioned, recentText, title: String?
    var importance: Double?
    var confirmed, mentions, pinned, archived: Int?
    var pending: Bool { kind == "pending" }
    var section: String { category == "identity" ? "Identity" : pending ? "Needs Review" : "Saved" }
    var detail: String {
        let status = archived == 1 ? "Search only" : pending ? "Needs review" : confirmed == 1 ? "Confirmed" : "Automatic"
        let score = (importance ?? 0).formatted(.percent.precision(.fractionLength(0)))
        let count = mentions.map { " · \($0) calls" } ?? ""
        return "\(status) · \(score) importance\(count) · \(date)"
    }
    var date: String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.date(from: lastMentioned ?? updated)?.formatted(date: .abbreviated, time: .shortened) ?? String(updated.prefix(10))
    }
}

struct Suggestion: Codable, Identifiable, Sendable {
    let first, second: Int
    let firstUpdated, secondUpdated: String
    let score: Double
    var id: String { "\(first)-\(second)" }
}

struct Packet: Decodable, Sendable {
    let type: String
    let id: Int
    let pcm, text, message: String?
    let index, ms, backlog: Int?
    let value: Double?
    let interruptions, discarded, turns: Int?
    let summarized: Bool?
}

struct LocalAPI: Sendable {
    let root: URL
    let session = URLSession(configuration: .ephemeral)
    private let host = "127.0.0.1:8765"

    func request(_ path: String, socket: Bool = false) throws -> URLRequest {
        var r = URLRequest(url: URL(string: (socket ? "ws://" : "http://") + host + path)!,
                           cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: socket ? 60 : 4)
        if path != "/status" {
            guard let key = try? String(contentsOf: root.appendingPathComponent(".cadence-native"), encoding: .utf8),
                  key.count == 64, key.allSatisfy({ $0.isHexDigit }) else {
                throw Failure("Cannot find the local access key. Restart Cadence from the same project.")
            }
            r.setValue(key, forHTTPHeaderField: "X-Cadence-Token")
        }
        return r
    }

    func status() async throws -> Snapshot {
        // Public discovery still works before startup and with older browser servers.
        let hasKey = FileManager.default.fileExists(atPath: root.appendingPathComponent(".cadence-native").path)
        let (data, response) = try await session.data(for: request(hasKey ? "/native/status" : "/status"))
        if (response as? HTTPURLResponse)?.statusCode == 403 {
            throw Failure("Local access denied. Check that the app and server use the same project.")
        }
        guard let result = try? JSONDecoder().decode(Snapshot.self, from: data),
              result.service == "cadence", result.protocol == 5 else {
            throw Failure("An incompatible server is using port 8765. Stop it before loading.")
        }
        guard hasKey else { throw Failure("Missing access key. Check the server folder.") }
        return result
    }

    func post(_ path: String, body: Data) async throws -> Data {
        var r = try request(path)
        r.httpMethod = "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let (data, response) = try await session.upload(for: r, from: body)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            struct Problem: Decodable { let detail: String }
            let detail = try? JSONDecoder().decode(Problem.self, from: data)
            throw Failure(detail?.detail ?? "The engine is busy or access was denied.")
        }
        return data
    }

    func socket(mode: String) throws -> URLSessionWebSocketTask {
        let task = session.webSocketTask(with: try request("/call?memory=" + mode, socket: true))
        task.maximumMessageSize = 8_000_000
        task.resume()
        return task
    }
}

@MainActor @Observable
final class Engine {
    let api: LocalAPI
    var snapshot: Snapshot?
    var problem = ""
    var transition = ""
    var pressure = "Normal"
    private(set) var process: Process?
    private(set) var quitting = false
    private let pressureSource = DispatchSource.makeMemoryPressureSource(eventMask: [.normal,.warning,.critical], queue: .main)
    var ready: Bool { !quitting && snapshot?.loaded == true && transition.isEmpty }
    var label: String {
        if !transition.isEmpty { return transition }
        guard let s = snapshot else { return problem.isEmpty ? "Engine off" : "Unavailable" }
        if !s.error.isEmpty { return "Engine error" }
        return s.loaded ? "On device" : "Loading \(s.ready.count)/3"
    }

    init() {
        let path: String
        if Bundle.main.object(forInfoDictionaryKey: "CadencePackaged") as? Bool == true {
            path = URL.applicationSupportDirectory.appending(path: "Cadence/Runtime").path
        } else {
            path = Bundle.main.object(forInfoDictionaryKey: "CadenceRoot") as? String ?? FileManager.default.currentDirectoryPath
        }
        api = LocalAPI(root: URL(fileURLWithPath: path).standardizedFileURL)
        pressureSource.setEventHandler { [weak self] in
            guard let self else { return }
            let event = self.pressureSource.data
            self.pressure = event.contains(.critical) ? "Critical" : event.contains(.warning) ? "Warning" : "Normal"
        }
        pressureSource.resume()
    }

    func poll() async {
        guard transition.isEmpty else { return }
        do {
            let s = try await api.status()
            guard transition.isEmpty else { return }
            snapshot = s
            problem = s.error
        } catch {
            guard transition.isEmpty else { return }
            snapshot = nil
            if (error as? URLError)?.code != .cannotConnectToHost { problem = error.localizedDescription }
        }
    }

    func load(_ backend: String) {
        guard !quitting, transition.isEmpty, snapshot == nil, process?.isRunning != true else { return }
        let script = api.root.appendingPathComponent("start.sh")
        guard FileManager.default.isExecutableFile(atPath: script.path) else {
            problem = "Project missing. Rebuild the app from your Cadence folder."
            return
        }
        problem = ""
        let task = Process()
        task.executableURL = script
        task.currentDirectoryURL = api.root
        task.arguments = ["--no-browser","--atd-backend",backend]
        task.standardOutput = FileHandle.nullDevice
        task.standardError = FileHandle.nullDevice
        task.terminationHandler = { [weak self] ended in
            Task { @MainActor in
                guard let self, self.process === ended else { return }
                self.process = nil
                if ended.terminationStatus != 0 && self.transition.isEmpty && self.snapshot == nil {
                    self.problem = "Engine stopped. Check setup and run ./start.sh --no-browser for details."
                }
            }
        }
        do {
            try task.run()
            process = task
        } catch { problem = error.localizedDescription }
    }

    private func unload() async throws {
        // Keep the server alive while confirmed turns are being committed.
        for _ in 0..<240 {
            let state = try await api.status()
            if state.jobs_pending == 0 { break }
            transition = "Saving memory…"
            try await Task.sleep(for: .milliseconds(250))
        }
        transition = "Unloading…"
        _ = try await api.post("/native/unload", body: Data("{}".utf8))
        // The server removes the key after draining memory jobs and closing workers.
        let key = api.root.appendingPathComponent(".cadence-native")
        for _ in 0..<120 {
            try await Task.sleep(for: .milliseconds(200))
            if process?.isRunning != true && !FileManager.default.fileExists(atPath: key.path) {
                snapshot = nil
                process = nil
                problem = ""
                return
            }
        }
        throw Failure("Engine is still shutting down. Check Models.")
    }

    func stop(restart backend: String? = nil) async {
        guard !quitting, transition.isEmpty, snapshot?.busy == false else { return }
        transition = "Unloading…"
        do {
            try await unload()
            transition = ""
            if let backend { load(backend) }
        } catch {
            problem = error.localizedDescription
            transition = ""
        }
    }

    func quit() async throws {
        quitting = true
        // Let an existing unload finish. load() suppresses a pending restart.
        while !transition.isEmpty { try await Task.sleep(for: .milliseconds(100)) }
        transition = "Unloading…"
        defer { transition = "" }
        for _ in 0..<40 {
            do {
                let state = try await api.status()
                if !state.busy {
                    try await unload()
                    return
                }
                // The native WebSocket may still be closing after End Call.
            } catch let error as URLError where error.code == .cannotConnectToHost {
                // A server launched by the app may still be starting.
                if process?.isRunning != true { return }
            }
            try await Task.sleep(for: .milliseconds(150))
        }
        throw Failure("The engine is starting or another call is still active. End any browser call and try again.")
    }

    func cancelQuit() { quitting = false }
}
