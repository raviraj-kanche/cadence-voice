import SwiftUI

@main
struct PreviewCheck {
    @MainActor static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        app.appearance = NSAppearance(named:.darkAqua)
        let model = Session()
        model.engine.snapshot = Snapshot(service:"cadence",protocol:5,busy:false,test_memory:false,
            ready:["atd","thinker","voice"],memory:27.6,peak:31.0,workers:["atd":3.3,"thinker":20,"voice":4.3],
            error:"",memory_warning:"",atd_backend:"mlx-4bit",jobs_pending:0,jobs_processed:0)
        model.notes = ["Morning check-in","Weekend plans","Coffee preferences"].enumerated().map { i, value in
            Note(id:i,kind:"summary",text:value,created:"2026-12-15",updated:"2026-12-15")
        }
        let first = Note(id: 10, kind: "fact", text: "Prefers black coffee at breakfast.", created: "2026-12-17", updated: "2026-12-17")
        let second = Note(id: 11, kind: "fact", text: "Enjoys coffee without milk in the morning.", created: "2026-12-16", updated: "2026-12-16")
        model.notes.insert(contentsOf: [first, second], at: 0)
        model.suggestions = [Suggestion(first: 10, second: 11, firstUpdated: first.updated, secondUpdated: second.updated, score: 0.93)]
        let window = NSWindow(contentRect:NSRect(x:0,y:0,width:1100,height:760),
            styleMask:[.titled,.closable,.resizable,.fullSizeContentView],backing:.buffered,defer:false)
        let host = NSHostingView(rootView:Root(session:model))
        window.contentView = host
        window.center()
        window.orderFront(nil)
        Task { @MainActor in
            for page in Page.allCases {
                model.page = page
                if page == .memory { model.engine.snapshot = nil }
                try? await Task.sleep(for:.milliseconds(520))
                guard let rep = host.bitmapImageRepForCachingDisplay(in:host.bounds) else { exit(2) }
                host.cacheDisplay(in:host.bounds,to:rep)
                try! rep.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:"build/\(page).png"))
            }
            exit(0)
        }
        app.run()
    }
}
