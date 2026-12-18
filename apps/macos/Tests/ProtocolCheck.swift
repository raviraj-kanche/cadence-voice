import Foundation

// Run from the checkout root against an idle --test-memory server.
@main struct ProtocolCheck {
    static func main() async throws {
        let api = LocalAPI(root: URL(fileURLWithPath: FileManager.default.currentDirectoryPath))
        let status = try await api.status()
        guard status.loaded, status.test_memory, !status.busy else {
            throw Failure("Expected an idle test server.")
        }
        let notes = try await api.post("/memory", body: Data(#"{"action":"list"}"#.utf8))
        _ = try JSONDecoder().decode([Note].self, from: notes)
        let pcm = try Data(contentsOf: URL(fileURLWithPath: "apps/macos/build/test.pcm"))
        let socket = try api.socket(mode: "test")
        defer { socket.cancel(with: .normalClosure, reason: nil) }
        try await socket.send(.string(#"{"type":"configure","voice":"warm","length":"Brief","tone":"Natural"}"#))
        let sender = Task {
            var offset = 0
            while !Task.isCancelled {
                let end = offset + (offset == 0 ? 10720 : 10240)
                if end > pcm.count { break }
                try await socket.send(.data(pcm.subdata(in: offset..<end)))
                offset = end
                try await Task.sleep(for: .milliseconds(320))
            }
        }
        defer { sender.cancel() }
        let limit = Date().addingTimeInterval(30)
        var count = 0
        var configured = false
        var answer = ""
        while Date() < limit {
            guard case .string(let json) = try await socket.receive() else { continue }
            let packet = try JSONDecoder().decode(Packet.self, from: Data(json.utf8))
            switch packet.type {
            case "configured":
                configured = packet.text == "warm"
            case "audio":
                guard configured else { throw Failure("Native configuration was not applied") }
                guard let bytes = Data(base64Encoded: packet.pcm ?? ""), bytes.count > 0,
                      bytes.count.isMultiple(of: 2), let index = packet.index else { throw Failure("Bad PCM") }
                count += bytes.count
                answer += packet.text ?? ""
                try await socket.send(.string(#"{"type":"playing","value":true,"id":\#(packet.id)}"#))
                if packet.text?.isEmpty == false {
                    try await socket.send(.string(#"{"type":"heard","index":\#(index),"id":\#(packet.id)}"#))
                }
            case "done" where count > 0:
                try await socket.send(.string(#"{"type":"playing","value":false,"id":\#(packet.id)}"#))
                print("Native reply:", answer, count, "PCM bytes")
                return
            case "error": throw Failure(packet.message ?? "Engine error")
            default: break
            }
        }
        throw Failure("No complete audio reply")
    }
}
