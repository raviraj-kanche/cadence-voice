import SwiftUI

struct ConversationSettings: View {
    @Bindable var prefs: Preferences

    var body: some View {
        Section("Conversation") {
            Picker("Emotional expression", selection: $prefs.expression) {
                ForEach(["Steady", "Subtle", "Expressive"], id: \.self) { Text($0) }
            }
            Picker("Pause sensitivity", selection: $prefs.pause) {
                ForEach(["Quick", "Natural", "Patient"], id: \.self) { Text($0) }
            }
            LabeledContent("Interruptions", value: "Confirmed speech")
            Toggle("Extended context", isOn: $prefs.extended)
            Text(prefs.extended
                 ? "Keep up to 12 recent turns and a brief of earlier turns until the call ends."
                 : "Keep up to five recent turns during the call.")
                .font(.caption).foregroundStyle(.secondary)
            Toggle("Memory suggestions", isOn: $prefs.suggestions)
        }
    }
}

struct SuggestionStrip: View {
    @Bindable var session: Session
    @State private var expanded = true

    var body: some View {
        DisclosureGroup(isExpanded: $expanded) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    ForEach(session.suggestions) { pair in
                        if let first = session.notes.first(where: { $0.id == pair.first }),
                           let second = session.notes.first(where: { $0.id == pair.second }) {
                            VStack(alignment: .leading, spacing: 8) {
                                Text(verbatim: first.text).fontWeight(.medium)
                                Text(verbatim: second.text).foregroundStyle(.secondary)
                                HStack {
                                    Button("Merge and Edit…") { session.reviewing = pair }
                                        .buttonStyle(.borderedProminent)
                                    Button("Keep Both") { Task { await session.memory("keep", pair: pair) } }
                                    Spacer()
                                    Button("Dismiss") { Task { await session.memory("dismiss", pair: pair) } }
                                }
                            }.padding(12).background(.quaternary, in: RoundedRectangle(cornerRadius: 10))
                        }
                    }
                }
            }.frame(maxHeight: 178).padding(.top, 6)
        } label: {
            Label("Review Suggestions (\(session.suggestions.count))", systemImage: "square.stack")
                .font(.headline)
        }
        .sheet(item: $session.reviewing) { pair in
            if let first = session.notes.first(where: { $0.id == pair.first }),
               let second = session.notes.first(where: { $0.id == pair.second }) {
                MergeEditor(session: session, pair: pair, first: first, second: second)
            }
        }
    }
}

private struct MergeEditor: View {
    @Bindable var session: Session
    let pair: Suggestion
    let first: Note
    let second: Note
    @State private var text = ""
    @State private var confirming = false

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Merge memories").font(.title2.bold())
            Text("Check both facts before replacing them with one. The newer fact’s topic will be kept.")
                .foregroundStyle(.secondary)
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach([first, second]) { note in
                        Text(note.date).font(.caption).foregroundStyle(.secondary)
                        Text(verbatim: note.text).textSelection(.enabled)
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }.frame(maxHeight: 150)
            Text("Merged fact").font(.headline)
            TextEditor(text: $text).frame(height: 94)
                .accessibilityLabel("Merged fact")
            HStack {
                Text("\(text.count) / 480").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Cancel") { session.reviewing = nil }.keyboardShortcut(.cancelAction)
                Button("Review Merge…") { confirming = true }
                    .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || text.count > 480)
            }
        }
        .padding(24).frame(width: 470)
        .onAppear { text = first.text }
        .alert("Replace both facts with this memory?", isPresented: $confirming) {
            Button("Cancel", role: .cancel) {}
            Button("Merge", role: .destructive) {
                session.reviewing = nil
                Task { await session.memory("merge", text: text, pair: pair) }
            }
        } message: { Text(verbatim: text) }
    }
}
