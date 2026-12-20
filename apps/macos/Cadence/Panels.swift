import SwiftUI
import ServiceManagement

struct Compact: View {
    @Bindable var session: Session
    let floating: Bool
    var body: some View {
        VStack(spacing:9) {
            HStack {
                if !floating { Label("Cadence",systemImage:"waveform").fontWeight(.semibold) }
                Spacer()
                Text(session.state).lineLimit(1)
                if session.privateCall { Image(systemName:"checkmark.shield.fill").foregroundStyle(.mint) }
                Spacer()
                Button {
                    Desktop.shared.main?()
                    if floating { Desktop.shared.panel?.orderOut(nil) }
                } label: { Image(systemName:"arrow.up.left.and.arrow.down.right") }.help("Show Cadence")
            }.buttonStyle(.plain)
            Wave(session:session).frame(height: floating ? 40 : 64)
            Controls(session:session,compact:true)
            if !floating {
                Toggle("Private call",isOn:$session.privateCall).disabled(session.occupied)
                if let status = session.engine.snapshot {
                    Text("\(session.engine.label) · \(status.memory,specifier:"%.1f") GiB").foregroundStyle(.secondary)
                }
                if !session.warning.isEmpty { Text(session.warning).foregroundStyle(.orange) }
                Divider()
                HStack {
                    Button("Floating assistant") { Desktop.shared.togglePanel() }
                    Spacer()
                    Button("Quit") { NSApp.terminate(nil) }
                }
            }
        }.padding(16).padding(.top,floating ? 9 : 0).frame(width:360,height:floating ? 160 : nil)
            .background(.ultraThinMaterial)
    }
}

struct MemoryView: View {
    @Bindable var session: Session
    @State private var filter = "Saved"
    @State private var draft = ""
    var filtered: [Note] {
        session.notes.filter { note in
            filter == note.section &&
                (session.search.isEmpty || note.text.localizedCaseInsensitiveContains(session.search) ||
                 note.title?.localizedCaseInsensitiveContains(session.search) == true)
        }
    }
    var body: some View {
        if session.privateCall {
            ContentUnavailableView("Private call",systemImage:"lock",description:Text("Turn off Private before starting a call to use saved memory."))
        } else {
            VStack(spacing:12) {
                HStack {
                    TextField("Search memory",text:$session.search).textFieldStyle(.roundedBorder)
                    Picker("Kind",selection:$filter) {
                        ForEach(["Saved","Needs Review","Identity"],id:\.self) { Text($0) }
                    }.labelsHidden().pickerStyle(.segmented).frame(width:305)
                    Button { Task { await session.memory() } } label: { Image(systemName:"arrow.clockwise") }.help("Refresh memory")
                }
                if filter == "Saved" && session.prefs.suggestions && !session.suggestions.isEmpty && !session.occupied {
                    SuggestionStrip(session: session)
                }
                if filter == "Identity" {
                    Text("Confirm a name before Cadence can use it. Confirming a replacement removes the previous name.")
                        .foregroundStyle(.secondary)
                }
                List(filtered) { note in
                    VStack(alignment:.leading,spacing:8) {
                        Label((note.category ?? note.kind).capitalized,systemImage:note.pinned == 1 ? "pin.fill" : "note.text")
                        Text(note.detail).font(.caption).foregroundStyle(.secondary)
                        if let current = note.current { Text("Current · \(current)").foregroundStyle(.secondary) }
                        if let title = note.title {
                            Text(verbatim: title).font(.headline)
                        }
                        Text(verbatim:note.text).textSelection(.enabled)
                        HStack {
                            if note.pending {
                                Button("Confirm") { Task { await session.memory("confirm",id:note.id) } }
                                Button("Dismiss") { Task { await session.memory("dismiss_candidate",id:note.id) } }
                            } else {
                                if note.archived != 1 && note.category != "identity" {
                                    Button(note.pinned == 1 ? "Unpin" : "Pin") {
                                        Task { await session.memory(note.pinned == 1 ? "unpin" : "pin",id:note.id) }
                                    }
                                }
                                Button("Delete",role:.destructive) { session.pendingDelete = note }
                            }
                            Button(note.pending ? "Edit and Confirm" : "Edit") {
                                draft = note.text
                                session.editing = note
                            }
                        }.disabled(session.occupied).buttonStyle(.borderless)
                    }.padding(.vertical,9)
                }.scrollContentBackground(.hidden)
                    .overlay { if filtered.isEmpty { ContentUnavailableView("No matching memories",systemImage:"tray") } }
                HStack {
                    Text(session.occupied ? "End the call before editing." : "Saved on this Mac").foregroundStyle(.secondary)
                    Spacer()
                    Button("Delete All",role:.destructive) { session.erase = true }
                        .disabled(session.occupied || session.notes.isEmpty)
                }
            }.padding(22)
                .task(id: session.occupied) {
                    if !session.occupied { await session.memory() }
                }
                .sheet(item:$session.editing) { item in
                    VStack(alignment:.leading) {
                        Text("Edit memory").font(.title2)
                        TextEditor(text:$draft).frame(width:400,height:130)
                        HStack {
                            Spacer()
                            Button("Cancel") { session.editing = nil }.keyboardShortcut(.cancelAction)
                            Button(item.pending || item.category == "identity" ? "Confirm" : "Save") {
                                session.editing = nil
                                Task { await session.memory(item.pending ? "confirm" : "edit",id:item.id,text:draft) }
                            }.disabled(draft.isEmpty || draft.count > (item.category == "identity" ? 180 : 480)).keyboardShortcut(.defaultAction)
                        }
                    }.padding()
                }
                .alert("Delete this memory?",isPresented:Binding(get:{session.pendingDelete != nil},set:{ if !$0 {session.pendingDelete = nil} }),presenting:session.pendingDelete) { item in
                    Button("Delete",role:.destructive) { Task { await session.memory("delete",id:item.id) } }
                    Button("Cancel",role:.cancel) {}
                } message: { Text(verbatim:$0.text) }
                .alert("Permanently delete all facts and summaries?",isPresented:$session.erase) {
                    Button("Delete All",role:.destructive) { Task { await session.memory("erase",text:"DELETE ALL") } }
                    Button("Cancel",role:.cancel) {}
                }
        }
    }
}

struct Models: View {
    let session: Session
    @State private var confirm = false
    @State private var restart = false
    var body: some View {
        let engine = session.engine
        let state = engine.snapshot
        @Bindable var prefs = session.prefs
        Form {
            Section("Local inference") {
                ForEach(["atd","thinker","voice","memory"],id:\.self) { key in
                    HStack {
                        let loaded = state?.ready.contains(key) == true
                        let title = ["atd":"Fish ATD","thinker":"Realtime1-Mini Thinker","voice":"Fish S2-Pro","memory":"MiniLM · Memory"][key]!
                        Image(systemName:key == "memory" ? "brain" : "cpu").foregroundStyle(.mint)
                        VStack(alignment:.leading) {
                            Text(title)
                            Text(key == "atd" ? state?.atd_backend ?? prefs.backend : "MLX 4-bit").font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        if key == "memory" {
                            Text(state == nil ? "Off" : state?.memory_warning == "" ? "On demand" : "Check memory")
                        } else if loaded {
                            Text("\(state?.workers[key] ?? 0,specifier:"%.1f") GiB")
                        } else { Text(state == nil ? "Off" : "Loading…") }
                    }.padding(.vertical,4)
                }
            }
            if !session.privateCall, let state, let saved = state.jobs_saved, let skipped = state.jobs_skipped {
                Section("Memory since launch") {
                    LabeledContent("Processed", value: String(state.jobs_processed))
                    LabeledContent("Saved", value: String(saved))
                    LabeledContent("Skipped", value: String(skipped))
                    LabeledContent("Failed", value: String(max(0, state.jobs_processed - saved - skipped)))
                }
            }
            Section("Performance") {
                LabeledContent("Workers",value:String(format:"%.1f GiB · %.1f peak",state?.memory ?? 0,state?.peak ?? 0))
                LabeledContent("Memory pressure",value:engine.pressure)
                LabeledContent("Detector",value:"\(session.detector) ms · \(session.queued) queued")
                LabeledContent("Turn to playback",value:"\(session.latency) ms")
                LabeledContent("Synthesis",value:String(format:"%.2f×",session.speed))
            }
            Section("Conversation") {
                LabeledContent("Confirmed interruptions", value: String(session.interruptions))
                LabeledContent("Confirmation to stop", value: session.flushLatency.map { "\($0) ms" } ?? "—")
                    .help("Includes the local round trip to acknowledge clearing playback.")
                LabeledContent("Canceled drafts", value: String(session.discarded))
                LabeledContent("Context used for reply", value: "\(session.contextTurns) prior turns" + (session.summarized ? " + brief" : ""))
            }
            Section("Engine") {
                Picker("Turn detector on next load",selection:$prefs.backend) {
                    ForEach(["mlx-4bit","mlx-8bit","mlx-bf16","torch"],id:\.self) { Text($0) }
                }
                HStack {
                    Button("Load All") { engine.load(prefs.backend) }.disabled(state != nil || engine.process?.isRunning == true)
                    Button("Unload All") { restart = false; confirm = true }.disabled(state == nil)
                    Button("Restart Engine") { restart = true; confirm = true }.disabled(state == nil)
                }.disabled(session.occupied || state?.busy == true || !engine.transition.isEmpty)
                if state != nil { Text("Quit Cadence (⌘Q) to unload all models. Closing the window keeps them running.").font(.caption) }
            }
        }.formStyle(.grouped)
            .alert(restart ? "Restart the local engine?" : "Unload all models?",isPresented:$confirm) {
                Button("Cancel",role:.cancel) {}
                Button(restart ? "Restart" : "Unload",role:.destructive) {
                    Task { await engine.stop(restart:restart ? prefs.backend : nil) }
                }
            } message: { Text("This stops the local server used by both Cadence and the browser.") }
    }
}

struct PreferencesView: View {
    @Bindable var session: Session
    @Bindable var prefs: Preferences
    @AppStorage("showMenu") var showMenu = true
    @AppStorage("privateDefault") var privateDefault = false
    @State private var login = SMAppService.mainApp.status == .enabled
    @State private var inputs = Device.list(input:true)
    @State private var outputs = Device.list(input:false)

    var body: some View {
        Form {
            Section("General") {
                Toggle("Launch at login",isOn:Binding(get:{login},set:{ value in
                    do {
                        if value { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
                        login = SMAppService.mainApp.status == .enabled
                        if value && !login { SMAppService.openSystemSettingsLoginItems() }
                    } catch { session.warning = error.localizedDescription }
                }))
                Toggle("Show in menu bar",isOn:$showMenu)
                Toggle("Load models on launch",isOn:$prefs.autoLoad)
                Picker("Appearance",selection:$prefs.appearance) {
                    ForEach(["System","Light","Dark"],id:\.self) { Text($0) }
                }
                Picker("Floating assistant shortcut",selection:$prefs.shortcut) {
                    ForEach(["Option Space","Shift Option Space","Disabled"],id:\.self) { Text($0) }
                }
            }
            Section("Voice") {
                VoicePicker(prefs:prefs)
                Button("Preview reference") { session.previewVoice() }
                Slider(value:$prefs.rasp,in:0...1,step:0.01) { Text("Rasp \(Int((prefs.rasp*100).rounded()))%") }
                Toggle("Brief listening sounds",isOn:$prefs.ack)
            }.disabled(session.occupied)
            ConversationSettings(prefs: prefs).disabled(session.occupied)
            Section("Personality") {
                Picker("Tone",selection:$prefs.tone) {
                    ForEach(["Natural","Gentle","Playful","Direct"],id:\.self) { Text($0) }
                }
                Picker("Reply length",selection:$prefs.length) {
                    ForEach(["Brief","Standard","Detailed"],id:\.self) { Text($0) }
                }
                TextField("Custom instructions",text:$prefs.instructions,axis:.vertical).lineLimit(2...5)
                    .onChange(of:prefs.instructions) { _, value in prefs.instructions = String(value.filter { $0 != "<" && $0 != ">" }.prefix(500)) }
            }.disabled(session.occupied)
            Section("Audio") {
                Group {
                    devicePicker("Microphone",$prefs.input,inputs)
                    devicePicker("Speakers",$prefs.output,outputs)
                    Toggle("Echo cancellation",isOn:$prefs.echo)
                    Button("Refresh devices") { inputs = Device.list(input:true); outputs = Device.list(input:false) }
                }.disabled(session.occupied)
                HStack {
                    Button(session.testing ? "Stop test" : "Test microphone") {
                        if session.testing { session.end() } else { session.start(test:true) }
                    }.disabled(session.active)
                    ProgressView(value:min(1,Double(session.levels.input)*10)).accessibilityLabel("Microphone level")
                }
            }
            Section("Privacy") {
                Toggle("Default to private calls on launch",isOn:$privateDefault)
                Button("Manage memory") { session.page = .memory }
                Text("Saved locally in ~/Library/Application Support/Cadence. Private calls skip saved memory. Custom instructions apply to all calls.").foregroundStyle(.secondary)
            }
        }.formStyle(.grouped)
    }

    func devicePicker(_ label:String,_ value:Binding<Int>,_ devices:[Device]) -> some View {
        Picker(label,selection:value) {
            Text("System Default").tag(0)
            ForEach(devices) { Text($0.name).tag(Int($0.id)) }
            if value.wrappedValue != 0 && !devices.contains(where:{Int($0.id) == value.wrappedValue}) {
                Text("Unavailable").tag(value.wrappedValue)
            }
        }
    }
}
