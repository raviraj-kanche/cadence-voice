import SwiftUI

extension Color {
    static let sea = Color(red:0.52,green:0.94,blue:0.81)
    static let night = Color(red:0.075,green:0.09,blue:0.12)
    static let coral = Color(red:1,green:0.42,blue:0.40)
}

struct Root: View {
    @Bindable var session: Session
    @Environment(\.openWindow) private var open
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let recent = session.notes.lazy.filter {
            $0.kind == "summary" && $0.archived != 1 && !($0.recentText ?? $0.text).isEmpty
        }.prefix(5)
        NavigationSplitView {
            VStack(alignment: .leading,spacing: 16) {
                HStack(spacing:12) {
                    Image(systemName:"waveform").foregroundStyle(.mint).font(.title)
                    Text("Cadence").font(.title.bold())
                }.padding(.leading, 20).padding(.top, 8)
                List(selection: $session.page) {
                    ForEach(Page.allCases) { page in
                        Label {
                            Text(page.rawValue)
                        } icon: {
                            Image(systemName:page.icon).foregroundStyle(session.page == page ? Color.mint : Color.primary)
                        }.font(.system(size:15)).padding(.vertical,8).tag(page)
                    }
                    if !session.privateCall && !recent.isEmpty {
                        Section("Recent") {
                            ForEach(Array(recent)) { note in
                                Button {
                                    session.search = note.text
                                    session.page = .memory
                                } label: {
                                    Label { Text(verbatim:note.title ?? note.recentText ?? note.text).lineLimit(1) } icon: {
                                        Image(systemName:"clock").foregroundStyle(.secondary)
                                    }
                                }.buttonStyle(.plain).help(note.recentText ?? note.text)
                            }
                        }
                    }
                }.listStyle(.sidebar)
                Divider()
                HStack {
                    Circle().fill(session.engine.ready ? .mint : .orange).frame(width: 8,height: 8)
                    VStack(alignment:.leading,spacing: 4) {
                        Text(session.engine.label).fontWeight(.medium)
                        if let state = session.engine.snapshot {
                            Text("\(state.memory, specifier: "%.1f") GiB · \(state.test_memory ? "Test" : "Local")").foregroundStyle(.secondary)
                        }
                    }
                }.padding(.horizontal,20).padding(.bottom,18)
            }.navigationSplitViewColumnWidth(min: 185,ideal: 238,max: 285)
        } detail: {
            VStack(spacing: 0) {
                if !session.warning.isEmpty || !session.engine.problem.isEmpty {
                    HStack {
                        Text(session.warning.isEmpty ? session.engine.problem : session.warning).textSelection(.enabled)
                        Spacer()
                        Button("Dismiss") { session.warning = ""; session.engine.problem = "" }
                    }.padding(12).background(.orange.opacity(0.13))
                }
                if session.engine.snapshot?.test_memory == true { Text("Temporary test memory").foregroundStyle(.orange) }
                if !session.privateCall, let info = session.engine.snapshot {
                    if !info.memory_warning.isEmpty { Text(info.memory_warning).foregroundStyle(.orange) }
                    if !info.saveLabel.isEmpty {
                        Label("Memory · \(info.saveLabel)", systemImage: info.jobs_pending > 0 ? "clock" : "brain")
                            .font(.callout)
                            .foregroundStyle(info.saveLabel == "Failed" ? Color.orange : Color.secondary)
                    }
                }
                switch session.page {
                case .call: CallView(session:session)
                case .memory: MemoryView(session:session)
                case .models: Models(session:session)
                case .settings: PreferencesView(session:session, prefs:session.prefs)
                }
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
                .background(scheme == .dark ? Color.night : Color(nsColor: .windowBackgroundColor))
                .navigationTitle(session.page.rawValue)
                .toolbar {
                    Button { Desktop.shared.togglePanel() } label: { Image(systemName:"rectangle.inset.filled") }
                        .help("Floating assistant").accessibilityLabel("Floating assistant")
                    Toggle(isOn:$session.privateCall) {
                        Label("Private",systemImage:"checkmark.shield").labelStyle(.titleAndIcon)
                    }.toggleStyle(.switch).disabled(session.occupied).help("Skip reading and saving memories")
                }
        }
        .tint(.mint)
        .onAppear {
            let open = open
            Desktop.shared.main = { open(id:"main"); NSApp.activate(ignoringOtherApps:true) }
        }
    }
}

struct Wave: View {
    let session: Session
    @Environment(\.accessibilityReduceMotion) private var reduce
    @Environment(\.colorScheme) private var scheme
    var body: some View {
        let active = session.occupied
        let level = session.speaking ? session.levels.output : session.levels.input
        TimelineView(.animation(minimumInterval: 1/60, paused: reduce || !active)) { tick in
            Canvas { context, size in
                let t = active && !reduce ? tick.date.timeIntervalSinceReferenceDate * 3 : 0
                let strength = min(1,Double(level)*10)
                let gradient = Gradient(colors: scheme == .dark ? [.sea,.cyan,Color(red:0.75,green:0.61,blue:1)] : [.teal,.blue,.purple])
                let fill = GraphicsContext.Shading.linearGradient(gradient,startPoint:.zero,endPoint:CGPoint(x:size.width,y:0))
                let spacing = max(4,size.width/84)
                let count = max(2,Int(size.width/spacing))
                for i in 0..<count {
                    let x = Double(i)/Double(count-1)
                    let wave = abs(sin(x*16+t)*0.64 + sin(x*29-t*0.66)*0.36)
                    let envelope = pow(sin(.pi*x),1.3)
                    let energy = (active ? 0.15 : 0.56) + 0.8*strength
                    let h = max(3, size.height*envelope*(0.10+0.90*wave)*energy)
                    let rect = CGRect(x: x*(size.width-spacing),y:(size.height-h)/2,width:spacing*0.52,height:h)
                    context.fill(Path(roundedRect:rect,cornerRadius:spacing/2),with:fill)
                }
            }
        }.accessibilityHidden(true)
    }
}

struct VoicePicker: View {
    @Bindable var prefs: Preferences
    var body: some View {
        Picker("Voice",selection:$prefs.voice) {
            ForEach(["warm","husky","conversational"],id:\.self) { Text($0.capitalized).tag($0) }
        }
    }
}

struct CallView: View {
    let session: Session
    @State private var expanded = false
    var body: some View {
        VStack(spacing:16) {
            Spacer(minLength: 8)
            HStack {
                Image(systemName:"speaker.wave.2")
                VoicePicker(prefs:session.prefs).labelsHidden().pickerStyle(.menu).buttonStyle(.borderless)
            }.padding(.horizontal,16).padding(.vertical,9).background(.quaternary,in:Capsule()).disabled(session.occupied)
            Spacer(minLength: 4)
            Text(session.state).font(.system(size:44,weight:.medium,design:.rounded)).minimumScaleFactor(0.65).lineLimit(1)
            Wave(session:session).frame(minHeight:80,idealHeight:146,maxHeight:188)
                .background {
                    ZStack {
                        EllipticalGradient(colors: [.mint.opacity(0.14), .clear], center: UnitPoint(x: 0.35, y: 0.5), endRadiusFraction: 0.35)
                        EllipticalGradient(colors: [.indigo.opacity(0.22), .clear], center: UnitPoint(x: 0.65, y: 0.5), endRadiusFraction: 0.35)
                    }.padding(.vertical, -38).allowsHitTesting(false)
                }
            if session.active {
                Text(session.started, style: .timer).monospacedDigit().font(.title3).foregroundStyle(.secondary)
            } else { Text(session.privateCall ? "Private · Memory off" : "On this Mac · Memory on").foregroundStyle(.secondary) }
            Spacer(minLength: 4)
            Controls(session:session,compact:false)
            Spacer(minLength: 10)
            Divider()
            HStack {
                Text(expanded ? "Spoken replies" : "Latest reply").foregroundStyle(.secondary)
                Spacer()
                Button("Clear") { session.clear() }.disabled(session.history.isEmpty && !session.active)
                Button { expanded.toggle() } label: { Image(systemName:"clock.arrow.circlepath") }.help("Conversation history")
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(session.history.last ?? "", forType:.string)
                } label: { Image(systemName:"doc.on.doc") }.help("Copy latest reply").disabled(session.history.isEmpty)
            }.buttonStyle(.plain)
            ScrollView {
                VStack(alignment:.leading, spacing:12) {
                    if session.history.isEmpty {
                        Text("Spoken replies will appear here.").foregroundStyle(.secondary)
                    }
                    ForEach(Array(session.history.indices.suffix(expanded ? session.history.count : 1)),id:\.self) { i in
                        Text(verbatim:session.history[i]).textSelection(.enabled)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading).font(.title3)
            }.frame(height: expanded ? 130 : 57)
        }.padding(.horizontal,38).padding(.vertical,22)
    }
}

struct Controls: View {
    let session: Session
    let compact: Bool
    var body: some View {
        HStack(spacing:compact ? 10 : 16) {
            button(session.muted ? "Unmute" : "Mute", session.muted ? "mic.slash" : "mic", nil) {
                session.mute()
            }.disabled(!session.active)
            let loading = !session.engine.ready && !session.active
            button(loading ? "Load Models" : session.active ? "End Call" : "Start Call",
                   loading ? "cpu" : session.active ? "phone.down.fill" : "phone.fill",
                   session.active ? .coral : .sea) {
                if session.active { session.end() }
                else if loading { session.engine.load(session.prefs.backend) }
                else { session.start() }
            }.disabled(!session.active && !session.canStart && (!loading || session.engine.snapshot != nil || session.engine.process?.isRunning == true))
            button("Stop Reply","stop",nil) { session.stopReply() }.disabled(!session.active)
        }
    }
    func button(_ title:String,_ icon:String,_ color:Color?,action:@escaping ()->Void) -> some View {
        Button(action:action) {
            HStack {
                Image(systemName:icon)
                if !compact || color != nil { Text(title) }
            }.font(.system(size:compact ? 13 : 15,weight:.medium))
                .padding(.horizontal,compact ? 14 : 23).frame(height:compact ? 34 : 51)
                .foregroundStyle(color == nil ? Color.primary : Color.black)
                .background(color ?? Color.secondary.opacity(0.16),in:Capsule())
        }.buttonStyle(.plain).accessibilityLabel(title).help(title)
    }
}
