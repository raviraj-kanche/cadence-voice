import AppKit

let app = NSApplication.shared
app.setActivationPolicy(.regular)
app.activate(ignoringOtherApps: true)
let files = Bundle.main.resourceURL!
let intro = NSAlert()
intro.messageText = "Install Cadence"
intro.informativeText = """
Built with Fish Audio · Private preview

Install in ~/Applications and download about 40 GiB of models plus Python dependencies. Allow 55 GiB of free space. Tested on a 128 GB Apple silicon Mac.

By choosing Install, you accept the included model terms for research or noncommercial use. Review them before continuing.
"""
intro.addButton(withTitle: "Install")
intro.addButton(withTitle: "Cancel")
intro.addButton(withTitle: "Review Licenses")
while true {
    let choice = intro.runModal()
    if choice == .alertFirstButtonReturn { break }
    if choice != .alertThirdButtonReturn { exit(0) }
    NSWorkspace.shared.open(files.appending(path: "docs/licenses"))
}

@MainActor final class LogAction: NSObject {
    let file: URL
    init(_ file: URL) { self.file = file }
    @objc func show() { NSWorkspace.shared.open(file) }
}

@MainActor func install() throws {
    let folder = URL.applicationSupportDirectory.appending(path: "Cadence")
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let log = folder.appending(path: "installation.log")
    try Data().write(to: log, options: .atomic)
    let output = try FileHandle(forWritingTo: log)
    defer { try? output.close() }
    let task = Process()
    task.executableURL = URL(filePath: "/bin/bash")
    task.arguments = [files.appending(path: "install.sh").path]
    task.standardOutput = output
    task.standardError = output
    let progress = NSAlert()
    progress.messageText = "Installing Cadence…"
    progress.informativeText = "Keep this disk mounted during setup. Downloads may take a while. If a download fails, run Install again to resume."
    let spinner = NSProgressIndicator(frame: NSRect(x: 0, y: 0, width: 280, height: 18))
    spinner.startAnimation(nil)
    progress.accessoryView = spinner
    let button = progress.addButton(withTitle: "Show Log")
    let action = LogAction(log)
    button.target = action
    button.action = #selector(LogAction.show)
    defer { withExtendedLifetime(action) {} }
    progress.layout()
    let window = progress.window
    window.center()
    window.makeKeyAndOrderFront(nil)
    defer { window.orderOut(nil) }
    try task.run()
    while task.isRunning {
        if let event = app.nextEvent(matching: .any, until: Date(timeIntervalSinceNow: 0.2), inMode: .default, dequeue: true) {
            app.sendEvent(event)
        }
    }
    if task.terminationStatus != 0 {
        NSWorkspace.shared.open(log)
        throw NSError(domain: "Cadence", code: 1, userInfo: [NSLocalizedDescriptionKey: "See the installation log for details. Existing installations are preserved."])
    }
}
do {
    try install()
    NSWorkspace.shared.open(URL.homeDirectory.appending(path: "Applications/Cadence.app"))
} catch {
    let alert = NSAlert(error: error)
    alert.runModal()
    exit(1)
}
