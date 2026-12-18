import SwiftUI
import Carbon.HIToolbox
import ServiceManagement

@MainActor @Observable
final class Preferences {
    private let defaults = UserDefaults.standard
    private func save(_ key: String, _ value: Any) { defaults.set(value, forKey: key) }
    var voice = UserDefaults.standard.string(forKey: "voice") ?? "warm" { didSet { save("voice", voice) } }
    var expression = UserDefaults.standard.string(forKey: "expression") ?? "Expressive" { didSet { save("expression", expression) } }
    var pause = UserDefaults.standard.string(forKey: "pause") ?? "Natural" { didSet { save("pause", pause) } }
    var extended = !UserDefaults.standard.bool(forKey: "shortContext") { didSet { save("shortContext", !extended) } }
    var suggestions = !UserDefaults.standard.bool(forKey: "hideSuggestions") { didSet { save("hideSuggestions", !suggestions) } }
    var tone = UserDefaults.standard.string(forKey: "tone") ?? "Natural" { didSet { save("tone", tone) } }
    var length = UserDefaults.standard.string(forKey: "length") ?? "Standard" { didSet { save("length", length) } }
    var instructions = UserDefaults.standard.string(forKey: "instructions") ?? "" { didSet { save("instructions", instructions) } }
    var backend = UserDefaults.standard.string(forKey: "backend") ?? "mlx-4bit" { didSet { save("backend", backend) } }
    var input = UserDefaults.standard.integer(forKey: "input") { didSet { save("input", input) } }
    var output = UserDefaults.standard.integer(forKey: "output") { didSet { save("output", output) } }
    var rasp = UserDefaults.standard.double(forKey: "rasp") { didSet { save("rasp", rasp) } }
    var echo = !UserDefaults.standard.bool(forKey: "disableEcho") { didSet { save("disableEcho", !echo) } }
    var ack = !UserDefaults.standard.bool(forKey: "disableAck") { didSet { save("disableAck", !ack) } }
    var autoLoad = !UserDefaults.standard.bool(forKey: "manualLoad") { didSet { save("manualLoad", !autoLoad) } }
    var appearance = UserDefaults.standard.string(forKey: "appearance") ?? "Dark" {
        didSet { save("appearance", appearance); theme() }
    }
    var shortcut = UserDefaults.standard.string(forKey: "shortcut") ?? "Option Space" {
        didSet { save("shortcut", shortcut); Desktop.shared.register(shortcut) }
    }
    func theme() {
        NSApp.appearance = appearance == "System" ? nil : NSAppearance(named: appearance == "Dark" ? .darkAqua : .aqua)
    }
}

@MainActor
final class Desktop: NSObject, NSApplicationDelegate {
    static let shared = Desktop()
    let session = Session()
    var panel: NSPanel?
    var main: (() -> Void)?
    private var hotkey: EventHotKeyRef?
    private var eventHandler: EventHandlerRef?

    func launch() {
        session.prefs.theme()
        session.monitor()
        let speechTest = CommandLine.arguments.contains("--check-speech")
        if (speechTest || CommandLine.arguments.contains("--check-audio")) && !session.occupied {
            session.testing = true
            Task { @MainActor in
                let reference = session.engine.api.root.appendingPathComponent("voices/warm.wav")
                session.warning = await DuplexCheck.run(reference: speechTest ? reference : nil)
                session.testing = false
            }
        }
        guard eventHandler == nil else { return }
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
            Task { @MainActor in Desktop.shared.togglePanel() }
            return noErr
        }, 1, &spec, nil, &eventHandler)
        register(session.prefs.shortcut)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(sleeping),
            name: NSWorkspace.willSleepNotification, object: nil)
    }

    @objc func sleeping() { if session.occupied { session.end("Call ended for sleep.") } }

    func register(_ name: String) {
        if let hotkey { UnregisterEventHotKey(hotkey); self.hotkey = nil }
        if name == "Disabled" { return }
        let mask = name == "Option Space" ? optionKey : optionKey | shiftKey
        let result = RegisterEventHotKey(UInt32(kVK_Space), UInt32(mask),
            EventHotKeyID(signature: 0x43414445, id: 1), GetApplicationEventTarget(), 0, &hotkey)
        if result != noErr { session.warning = "Shortcut in use. Choose another in Settings." }
    }

    func togglePanel() {
        if let panel, panel.isVisible { panel.orderOut(nil); return }
        if panel == nil {
            let window = NSPanel(contentRect: NSRect(x: 0,y: 0,width: 360,height: 160),
                                 styleMask: [.titled,.closable,.nonactivatingPanel,.fullSizeContentView],
                                 backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.titleVisibility = .hidden
            window.titlebarAppearsTransparent = true
            window.level = .floating
            window.hidesOnDeactivate = false
            window.collectionBehavior = [.canJoinAllSpaces,.fullScreenAuxiliary]
            window.isMovableByWindowBackground = true
            window.contentView = NSHostingView(rootView: Compact(session: session, floating: true))
            window.center()
            window.setFrameAutosaveName("CadenceOverlay")
            panel = window
        }
        panel?.orderFrontRegardless()
    }
}

final class Delegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) { Desktop.shared.launch() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    private var terminating = false

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard !terminating else { return .terminateLater }
        terminating = true
        let session = Desktop.shared.session
        if session.occupied { session.end() }
        Task { @MainActor in
            do {
                try await session.engine.quit()
                sender.reply(toApplicationShouldTerminate: true)
            } catch {
                let alert = NSAlert()
                alert.messageText = "Cadence could not confirm model shutdown"
                alert.informativeText = error.localizedDescription
                alert.addButton(withTitle: "Stay Open")
                alert.addButton(withTitle: "Quit Anyway")
                let leave = alert.runModal() == .alertSecondButtonReturn
                if !leave {
                    session.engine.cancelQuit()
                    terminating = false
                }
                sender.reply(toApplicationShouldTerminate: leave)
            }
        }
        return .terminateLater
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        Desktop.shared.main?()
        return true
    }
}

#if !PREVIEW_CHECK
@main
#endif
struct CadenceApp: App {
    @NSApplicationDelegateAdaptor(Delegate.self) private var delegate
    @AppStorage("showMenu") var showMenu = true
    @State private var session = Desktop.shared.session
    var body: some Scene {
        Window("Cadence", id: "main") {
            Root(session: session)
                .frame(minWidth: 780, minHeight: 625)
        }
        .defaultSize(width: 1100,height: 760)
        .windowToolbarStyle(.unified)
        .commands {
            CommandGroup(replacing: .appSettings) {
                Button("Settings…") { session.page = .settings; Desktop.shared.main?() }
                    .keyboardShortcut(",")
            }
            CommandMenu("Call") {
                Button(session.active ? "End Call" : "Start Call") {
                    if session.active { session.end() } else { session.start() }
                }.disabled(!session.active && !session.canStart).keyboardShortcut(.return)
                Button("Mute or Unmute") { session.mute() }.disabled(!session.active).keyboardShortcut("m", modifiers: [.command,.shift])
                Button("Stop Reply") { session.stopReply() }.disabled(!session.active).keyboardShortcut(".")
                Button("Toggle Floating Assistant") { Desktop.shared.togglePanel() }
            }
        }
        MenuBarExtra(isInserted: $showMenu) { Compact(session: session, floating: false) }
            label: { Label("Cadence", systemImage: session.active ? "waveform.circle.fill" : "waveform") }
            .menuBarExtraStyle(.window)
    }
}
