import AppKit
import SwiftUI

struct Card<Content: View>: View {
    let title: String?
    let content: Content
    init(_ title: String? = nil, @ViewBuilder content: () -> Content) {
        self.title = title
        self.content = content()
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let title { Text(title).font(.headline) }
            content
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color(nsColor: .separatorColor).opacity(0.35), lineWidth: 1))
    }
}

struct KV: View {
    let k: String
    let v: String
    init(_ k: String, _ v: String) { self.k = k; self.v = v }
    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Text(k).foregroundStyle(.secondary).frame(width: 190, alignment: .leading)
            Text(v).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(.callout)
        .fixedSize(horizontal: false, vertical: true)
    }
}

struct Badge: View {
    let text: String
    let color: Color
    var body: some View {
        Text(text)
            .font(.caption.weight(.medium))
            .padding(.horizontal, 7).padding(.vertical, 2)
            .background(Capsule().fill(color.opacity(0.18)))
            .foregroundStyle(color)
    }
}

func sevColor(_ sev: String) -> Color {
    switch sev {
    case "high": return .red
    case "warn": return .orange
    case "ok": return .green
    default: return .secondary
    }
}

struct ActionButton: View {
    let title: String
    var destructive = false
    var confirmText: String? = nil
    let action: () async -> Void
    @State private var asking = false

    var body: some View {
        Button(role: destructive ? .destructive : nil) {
            if confirmText != nil {
                asking = true
            } else {
                Task { await action() }
            }
        } label: {
            Text(title).font(.callout)
        }
        .buttonStyle(.bordered)
        .controlSize(.small)
        .confirmationDialog("Are you sure?", isPresented: $asking, titleVisibility: .visible) {
            Button(confirmText ?? "Confirm", role: destructive ? .destructive : nil) {
                Task { await action() }
            }
            Button("Cancel", role: .cancel) {}
        }
    }
}

struct StatCard: View {
    let title: String
    let value: String
    var sub: String = ""
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.title2.weight(.semibold)).monospacedDigit()
            if !sub.isEmpty { Text(sub).font(.caption).foregroundStyle(.secondary) }
        }
        .padding(14)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
    }
}

struct TextSheetItem: Identifiable {
    let id = UUID()
    let title: String
    var text: String
    var editable: Bool = false
    /// Returns an error message, or nil when saved.
    var onSave: ((String) async -> String?)? = nil
}

struct TextSheet: View {
    @Environment(\.dismiss) private var dismiss
    let item: TextSheetItem
    @State private var text: String
    @State private var error: String?

    init(item: TextSheetItem) {
        self.item = item
        _text = State(initialValue: item.text)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(item.title).font(.headline)
            if item.editable {
                TextEditor(text: $text)
                    .font(.system(.body, design: .monospaced))
                    .frame(minWidth: 640, minHeight: 380)
            } else {
                ScrollView {
                    Text(text)
                        .font(.system(.body, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minWidth: 640, minHeight: 300)
            }
            HStack {
                if let error { Text(error).font(.callout).foregroundStyle(.red).textSelection(.enabled) }
                Spacer()
                Button("Close") { dismiss() }
                if let save = item.onSave {
                    Button("Save") {
                        Task {
                            error = await save(text)
                            if error == nil { dismiss() }
                        }
                    }
                    .keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(16)
    }
}

struct GuardRow: View {
    let label: String
    let ok: Bool
    var note: String = ""
    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: ok ? "checkmark.circle.fill" : (note.contains("not available") ? "minus.circle" : "xmark.circle.fill"))
                .foregroundStyle(ok ? .green : (note.contains("not available") ? .secondary : .red))
            Text(label)
            if !note.isEmpty { Text(note).foregroundStyle(.secondary).font(.caption) }
            Spacer()
        }
        .font(.callout)
    }
}
