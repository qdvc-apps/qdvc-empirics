import AppKit
import EmpiricsCore
import SwiftUI

// Find in a file: the find bar above a text or PDF file (⌘F), every match
// highlighted, Return or ⌘G for the next, ⇧Return or ⇧⌘G for the previous.
// The search ignores case and accents; nothing is changed or selected.

extension AppModel {
    /// The file on show, if one is.
    var findFile: String? {
        if case .file(let key) = sidebar { return key }
        return nil
    }

    /// ⌘F: shows the find bar (with the selected text, if a short one) and
    /// puts the keyboard focus in it.
    func showFind() {
        guard findFile != nil else { return }
        let picked = textSelectionQuote.trimmingCharacters(in: .whitespacesAndNewlines)
        if !picked.isEmpty, picked.count <= 80, !picked.contains("\n") {
            findQuery = picked
        }
        findVisible = true
        findFocusRevision += 1
        runFind()
    }

    /// Edit › Find from the document (`NSTextFinder.Action` tags): show (1),
    /// next (2), previous (3), use the selection (7).
    func findAction(_ tag: Int) {
        switch tag {
        case 2: if findVisible { findNext(1) } else { showFind() }
        case 3: if findVisible { findNext(-1) } else { showFind() }
        default: showFind()
        }
    }

    func hideFind() {
        findVisible = false
        findMatches = []
        focusDocument()
    }

    /// Typing in the find field: searches as you type and shows the first
    /// match.
    func setFindQuery(_ query: String) {
        guard query != findQuery else { return }
        findQuery = query
        findCurrent = 0
        runFind()
        revealMatch()
    }

    /// ⌘G / ⇧⌘G, Return / ⇧Return: the next or previous match, round the end.
    func findNext(_ step: Int) {
        guard !findMatches.isEmpty else { return }
        let n = findMatches.count
        findCurrent = ((findCurrent + step) % n + n) % n
        revealMatch()
    }

    /// "3 of 12", "Not found" or nothing.
    var findStatus: String {
        let q = findQuery.trimmingCharacters(in: .whitespaces)
        if q.isEmpty { return "" }
        if findMatches.isEmpty { return "Not found" }
        let more = findMatches.count >= Self.findLimit ? "+" : ""
        return "\(findCurrent + 1) of \(findMatches.count)\(more)"
    }

    static let findLimit = 5000

    /// Finds the query in the file on show (each page of a PDF).
    func runFind() {
        let q = findQuery.trimmingCharacters(in: .whitespaces)
        guard let key = findFile, !q.isEmpty, let file = project.files[key], let pages = pages(key) else {
            findMatches = []
            return
        }
        let isPDF = file.kind == .pdf
        var found: [TextSpan] = []
        search: for (i, text) in pages.enumerated() {
            let ns = text as NSString
            var from = 0
            while from < ns.length {
                let r = ns.range(of: q, options: [.caseInsensitive, .diacriticInsensitive],
                                 range: NSRange(location: from, length: ns.length - from))
                if r.location == NSNotFound { break }
                found.append(TextSpan(page: isPDF ? i : nil, start: r.location, length: r.length))
                if found.count >= Self.findLimit { break search }
                from = r.location + max(1, r.length)
            }
        }
        findMatches = found
        if findCurrent >= found.count { findCurrent = 0 }
    }

    func revealMatch() {
        guard let key = findFile, findCurrent < findMatches.count else { return }
        reveal([findMatches[findCurrent]], in: key)
    }
}

/// The find bar above a file (⌘F): the query, how many matches, previous
/// and next, and Done (or Esc).
struct FindBar: View {
    @Environment(AppModel.self) private var model
    @FocusState private var focused: Bool

    var body: some View {
        let model = model
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField("Find in this file", text: Binding(get: { model.findQuery }, set: { model.setFindQuery($0) }))
                .textFieldStyle(.roundedBorder)
                .frame(minWidth: 160, maxWidth: 320)
                .focused($focused)
                .onSubmit { model.findNext(1) }
                .onKeyPress(.return, phases: .down) { press in
                    guard press.modifiers.contains(.shift) else { return .ignored }
                    model.findNext(-1)
                    return .handled
                }
                .onKeyPress(.escape) {
                    model.hideFind()
                    return .handled
                }
            Text(model.findStatus)
                .font(.caption)
                .foregroundStyle(model.findStatus == "Not found" ? Color.orange : Color.secondary)
                .monospacedDigit()
                .lineLimit(1)
            ControlGroup {
                Button {
                    model.findNext(-1)
                } label: {
                    Image(systemName: "chevron.left")
                }
                .keyboardShortcut("g", modifiers: [.command, .shift])
                .help("Previous match (⇧⌘G)")
                Button {
                    model.findNext(1)
                } label: {
                    Image(systemName: "chevron.right")
                }
                .keyboardShortcut("g", modifiers: .command)
                .help("Next match (⌘G)")
            }
            .fixedSize()
            .disabled(model.findMatches.isEmpty)
            Spacer(minLength: 8)
            Button("Done") { model.hideFind() }
        }
        .controlSize(.small)
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(.bar)
        .onAppear { focused = true }
        .onChange(of: model.findFocusRevision) { _, _ in focused = true }
    }
}
