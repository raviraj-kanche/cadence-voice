import SwiftUI

@main
struct SessionCheck {
    @MainActor static func main() throws {
        var state = Snapshot(service: "cadence", protocol: 5, busy: false, test_memory: false,
                             ready: [], memory: 0, peak: 0, workers: [:], error: "", memory_warning: "",
                             atd_backend: "", jobs_pending: 0, jobs_processed: 0)
        precondition(state.saveLabel.isEmpty)
        state.memory_status = "Saved · fact"
        state.jobs_pending = 1
        precondition(state.saveLabel == "Saving…")
        state.jobs_pending = 0
        precondition(state.saveLabel == "Saved · fact")
        let fixture = #"""
        [{"id":-1,"kind":"pending","category":"identity","text":"Jo","updated":"","created":"","current":"Kai"},
         {"id":-2,"kind":"pending","category":"plan","text":"Trip","created":"","updated":""},
         {"id":1,"kind":"fact","category":"preference","text":"Coffee","created":"","updated":"",
          "importance":0.9,"mentions":3,"confirmed":1,"pinned":1}]
        """#
        let rows = try JSONDecoder().decode([Note].self, from: Data(fixture.utf8))
        precondition(rows.map(\.section) == ["Identity", "Needs Review", "Saved"])
        precondition(rows[0].current == "Kai" && rows[2].detail.contains("3 calls"))
        let titled = #"{"id":4,"kind":"summary","text":"Original","title":"Ocean Currents and Tides","created":"","updated":""}"#
        let summary = try JSONDecoder().decode(Note.self, from: Data(titled.utf8))
        precondition(summary.title == "Ocean Currents and Tides" && summary.text == "Original")
        precondition(rows[0].title == nil)
        let model = Session()
        model.notes = [Note(id: 1, kind: "summary", text: "Example", created: "", updated: "")]
        model.history = ["Last response"]
        model.page = .memory
        let pair = Suggestion(first: 1, second: 2, firstUpdated: "A", secondUpdated: "B", score: 0.93)
        model.reviewing = pair
        model.suggestions = [pair]
        model.privateCall = true
        precondition(model.suggestions.isEmpty && model.reviewing == nil)
        precondition(model.notes.isEmpty && model.history.isEmpty && model.page == .call)
        model.active = true
        func deliver(_ type: String, _ id: Int = 1) throws {
            let data = try JSONSerialization.data(withJSONObject: ["type":type, "id":id, "ms":38, "backlog":1,
                "interruptions":1, "discarded":2, "turns":9, "summarized":true] as [String:Any])
            try model.receive(JSONDecoder().decode(Packet.self, from: data))
        }
        try deliver("flush")
        precondition(model.connected && model.state == "Listening…")
        precondition(model.interruptions == 1 && model.discarded == 2)
        try deliver("context")
        try deliver("flush_latency")
        precondition(model.contextTurns == 9 && model.summarized && model.flushLatency == 38)
        model.clear()
        precondition(model.contextTurns == 0 && !model.summarized)
        try deliver("flush")
        try deliver("tick")
        precondition(model.detector == 38 && model.queued == 1)
        try deliver("thinking")
        precondition(model.thinking)
        model.mute()
        precondition(model.state == "Muted")
        model.mute()
        model.stopReply()
        try deliver("thinking")
        precondition(!model.thinking)
        try deliver("flush", 2)
        try deliver("thinking", 1)
        precondition(!model.thinking)
        try deliver("thinking", 2)
        precondition(model.thinking)
        model.history = ["Private response"]
        model.end()
        precondition(!model.occupied && model.history.isEmpty && !model.connected)
        let io = DuplexAudio()
        io.flush()
        io.stop()
        print("Private mode, session transitions, stale packets and early audio teardown passed.")
    }
}
