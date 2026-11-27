import AppKit
import EmpiricsCore
import SwiftUI

/// What the text view draws over the text: highlights of the active layer,
/// dimmed irrelevant text, underlines from other visible layers, speaker
/// header lines; and what the margins show beside it.
struct TextDecorations: Equatable {
    struct Fill: Equatable {
        var range: NSRange
        var color: NSColor
    }

    var fills: [Fill] = []
    var dimmed: [NSRange] = []
    var underlines: [Fill] = []
    var headers: [Fill] = []
    /// Coding stripes (one per selection of the active layer).
    var stripes: [StripeSpec] = []
    /// Speaker turns.
    var turns: [TurnSpec] = []
    /// Protocol segments: the active layer's when it is deductive, else
    /// those of the visible deductive layers.
    var segments: [SegmentSpec] = []
    /// Find: every match, and the current one.
    var found: [NSRange] = []
    var currentFound: NSRange?
}

/// A protocol segment, in the margin at the far left.
struct SegmentSpec: Equatable {
    var key: String
    var range: NSRange
    /// "2 · Prompt".
    var label: String
    /// The item's label ("Long sessions").
    var caption: String
    var help: String
    var focused: Bool
    var prompt: Bool
    /// The deductive layer it is in, and its protocol item (whose summary
    /// for the file shows in a bubble under the label).
    var layer: String
    var item: String
    /// In another layer than the active one (shown for reference).
    var reference: Bool
}

struct StripeSpec: Equatable {
    var key: String
    var range: NSRange
    var color: NSColor
    var help: String
    var focused: Bool
    /// Shown beside the stripe when there is room: the codes' names (open
    /// or a priori), or "Irrelevant".
    var label: String = ""
    /// The codes' working identifiers, on the label's first line.
    var badges: [LabelBadge] = []
    /// Irrelevant text: a dashed grey ribbon.
    var dashed = false
}

/// A working identifier ("OC 12") on a stripe's label, in its code's colour.
struct LabelBadge: Equatable {
    var text: String
    var color: NSColor
}

struct TurnSpec: Equatable {
    var range: NSRange
    var name: String
    var color: NSColor
    /// The researcher or interviewee speaking, or "" if unknown.
    var person: String = ""
}

/// A stripe or turn placed beside its lines.
struct PlacedMark: Identifiable, Equatable {
    var id: String
    var y: CGFloat
    var height: CGFloat
    var lane: Int
    var color: NSColor
    var text: String
    var focused: Bool
    var label: String = ""
    var badges: [LabelBadge] = []
    var dashed = false
    var caption: String = ""
    /// Protocol segments: the layer and the protocol item (for the summary
    /// bubble), and whether it is in another layer than the active one.
    var layer: String = ""
    var item: String = ""
    var reference = false
    /// The selection it stands for, when that isn't its id (a selection
    /// across PDF pages has a mark per page).
    var selection: String = ""
    /// Speaker turns: the researcher or interviewee speaking ("" if unknown).
    var person: String = ""

    /// The selection to focus when it is clicked.
    var target: String { selection.isEmpty ? id : selection }
}

/// How the file page's width is shared: speaker names, the text, coding
/// stripes and open code names, centred, with whatever is left over as the
/// outer margins. As the window narrows, the outer margins go first; then
/// the text narrows a little; then the code names shrink and go; then the
/// speaker margin narrows; only then does the text narrow further. Nothing
/// ever asks for more than the width given, so the sidebar is never pushed.
struct ColumnLayout: Equatable {
    var speaker: CGFloat
    var text: CGFloat
    var stripes: CGFloat
    var labels: CGFloat
    /// Protocol segments (deductive layers), at the far left; 0 if none.
    var protocols: CGFloat = 0

    var total: CGFloat { protocols + speaker + text + stripes + labels }

    static let protocolWidth: CGFloat = 118
    static let narrowProtocolWidth: CGFloat = 64

    /// As `make(width:reading:speakers:stripes:labels:)`, with a protocol
    /// column taken from the width first (narrower in narrow windows).
    static func make(width: CGFloat, reading: CGFloat, speakers: Bool, stripes: Bool, labels: Bool,
                     protocols: Bool) -> ColumnLayout {
        guard protocols else { return make(width: width, reading: reading, speakers: speakers, stripes: stripes, labels: labels) }
        let pr = width >= reading + protocolWidth + speakerWidth + stripeWidth ? protocolWidth : narrowProtocolWidth
        var layout = make(width: width - pr, reading: reading, speakers: speakers, stripes: stripes, labels: labels)
        layout.protocols = pr
        return layout
    }

    static let stripeWidth: CGFloat = 56
    /// Speaker names run up the margin (SpeakerMargin), so it is narrow.
    static let speakerWidth: CGFloat = 32
    static let minSpeakerWidth: CGFloat = 32
    static let maxLabelWidth: CGFloat = 200
    static let minLabelWidth: CGFloat = 110

    static func make(width: CGFloat, reading: CGFloat, speakers: Bool, stripes: Bool, labels: Bool) -> ColumnLayout {
        let w = max(0, width)
        let sp: CGFloat = speakers ? speakerWidth : 24
        let st: CGFloat = stripes ? stripeWidth : 24
        let room = w - sp - st
        // The text gives up a quarter of its width (not below 420) to make
        // room for code names before they are hidden.
        let soft = min(reading, max(420, reading * 0.75))
        if stripes, labels, room - soft >= minLabelWidth {
            let label = min(maxLabelWidth, room - soft)
            return ColumnLayout(speaker: sp, text: min(reading, room - label), stripes: st, labels: label)
        }
        var speaker = sp
        var text = min(reading, room)
        if speakers, text < 380 {
            speaker = max(minSpeakerWidth, sp - (380 - text))
            text = min(reading, w - speaker - st)
        }
        return ColumnLayout(speaker: speaker, text: max(120, text), stripes: st, labels: 0)
    }
}

/// A text or Markdown file, for reading and coding: the text in a readable
/// column, speaker names on the left (Interlocutor layer), protocol segments
/// at the far left (deductive layers), coding stripes on the right (with the
/// codes' names beside them when there is room), and the coding bar below.
struct TextCodingView: View {
    @Environment(AppModel.self) private var model
    let fileKey: String
    let text: String
    @State private var stripes: [PlacedMark] = []
    @State private var turnMarks: [PlacedMark] = []
    @State private var segmentMarks: [PlacedMark] = []
    /// The open codes above and below the screen (CodeHints).
    @State private var hints = CodeHintsState()

    var body: some View {
        let speakers = model.project.settings.interlocutorLayer && model.showSpeakers
        let deco = decorations(speakers: speakers)
        let protocols = !deco.segments.isEmpty
        VStack(spacing: 0) {
            GeometryReader { geo in
                let layout = ColumnLayout.make(width: geo.size.width, reading: model.readingWidth, speakers: speakers,
                                               stripes: model.showStripes, labels: model.showCodeNames, protocols: protocols)
                // The scroll view spans the whole width (so the margins
                // scroll too); the column is centred inside it.
                FillingScroll {
                    HStack(alignment: .top, spacing: 0) {
                        if layout.protocols > 0 {
                            SegmentMargin(fileKey: fileKey, marks: segmentMarks, width: layout.protocols)
                                .frame(width: layout.protocols)
                                .frame(maxHeight: .infinity, alignment: .top)
                        }
                        if speakers {
                            SpeakerMargin(marks: turnMarks, width: layout.speaker,
                                          onDoubleClick: { model.flashPerson($0) })
                                .frame(width: layout.speaker)
                                .frame(maxHeight: .infinity, alignment: .top)
                        } else {
                            Color.clear.frame(width: layout.speaker)
                        }
                        textView(deco)
                            .frame(width: layout.text)
                        if model.showStripes {
                            StripeMargin(marks: stripes)
                                .frame(width: layout.stripes)
                                .frame(maxHeight: .infinity, alignment: .top)
                        } else {
                            Color.clear.frame(width: layout.stripes)
                        }
                        if layout.labels > 0 {
                            CodeNameMargin(marks: stripes, width: layout.labels)
                                .frame(width: layout.labels)
                                .frame(maxHeight: .infinity, alignment: .top)
                        }
                    }
                    .frame(width: layout.total)
                    .fixedSize(horizontal: false, vertical: true)
                    // What is on screen, for the hints in the corners.
                    .background(VisibleRangeReader { hints.update(model, visible: $0) })
                }
                .overlay { OffscreenCodeHints(model: model, state: hints) }
            }
            .background(Color(nsColor: .textBackgroundColor))
            .clipped()
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            Divider()
            CodingProgressBar(fileKey: fileKey)
            CodingBar(fileKey: fileKey)
        }
        .onChange(of: stripes) { _, placed in
            // A text file's stripes are its active layer's selections (each
            // stripe's id is its selection's key), wherever they are.
            hints.update(model, marks: placed.map {
                OffscreenCodes.Mark(selection: $0.id, top: Double($0.y), bottom: Double($0.y + $0.height))
            })
        }
    }

    func textView(_ deco: TextDecorations) -> CodingTextView {
        CodingTextView(
            model: model,
            fileKey: fileKey,
            text: text,
            markdown: model.project.files[fileKey]?.kind == .markdown,
            font: model.readingFont.font(size: model.readingSize),
            lineSpacing: model.lineSpacing,
            decorations: deco,
            reveal: model.reveal?.file == fileKey ? model.reveal : nil,
            clearRevision: model.clearTextSelectionRevision,
            position: model.positions[fileKey],
            onSelection: { spans in model.documentSelectionChanged(file: fileKey, spans: spans) },
            onClick: { offset in model.documentClicked(file: fileKey, page: nil, offset: offset) },
            onDoubleClick: { offset in model.flashOpenCodes(file: fileKey, page: nil, offset: offset) },
            onKey: { key, tv in handleKey(key, tv) },
            onPlaced: { s, t, g in
                stripes = s
                turnMarks = t
                segmentMarks = g
            },
            onPosition: { model.rememberPosition(file: fileKey, $0) }
        )
    }

    // MARK: Decorations

    func decorations(speakers: Bool) -> TextDecorations {
        var d = TextDecorations()
        let length = (text as NSString).length
        func ok(_ s: TextSpan) -> Bool { s.page == nil && s.start >= 0 && s.end <= length && s.length > 0 }
        let p = model.project
        let strength = model.highlightStrength

        if let layer = model.activeLayer {
            let all = layer.selections[fileKey] ?? []
            // Protocol segments are structure, not coding: they go in their
            // own margin, with a light fill only while focused.
            let list = all.filter { $0.segment == nil }
            let relevant = list.filter { !$0.irrelevant }
            for s in list where s.irrelevant {
                for span in s.spans where ok(span) { d.dimmed.append(NSRange(location: span.start, length: span.length)) }
            }
            // Elementary segments between every boundary, each coloured by
            // its innermost selection, a little stronger where they overlap.
            // A sweep over start and end points, so long transcripts with many
            // selections stay quick to redraw.
            var starts: [Int: [Int]] = [:], ends: [Int: [Int]] = [:]
            for (i, s) in relevant.enumerated() {
                for span in s.spans where ok(span) {
                    starts[span.start, default: []].append(i)
                    ends[span.end, default: []].append(i)
                }
            }
            let cuts = Set(starts.keys).union(ends.keys).sorted()
            let colours = relevant.map { model.selectionColour($0, in: layer) }
            var active = Set<Int>()
            for (n, a) in cuts.enumerated() {
                for i in ends[a] ?? [] { active.remove(i) }
                for i in starts[a] ?? [] { active.insert(i) }
                guard n + 1 < cuts.count, !active.isEmpty else { continue }
                let b = cuts[n + 1]
                guard let inner = active.min(by: { relevant[$0].totalLength < relevant[$1].totalLength }) else { continue }
                let focused = active.contains { relevant[$0].key == model.focusedSelection }
                var alpha = strength + 0.1 * Double(active.count - 1)
                if focused { alpha = min(0.75, alpha + 0.25) }
                d.fills.append(.init(range: NSRange(location: a, length: b - a), color: colours[inner].withAlphaComponent(alpha)))
            }
        }
        for st in model.stripeSources(file: fileKey) {
            guard let first = st.spans.first, ok(first), let last = st.spans.last else { continue }
            d.stripes.append(StripeSpec(key: st.key, range: NSRange(location: first.start, length: last.end - first.start),
                                        color: st.color, help: st.help, focused: st.focused, label: st.label,
                                        badges: st.badges, dashed: st.dashed))
        }
        // Protocol segments are structure, like speaker turns: in their own
        // margin, with a light fill only while focused.
        for g in model.segmentSources(file: fileKey) {
            guard let first = g.spans.first, ok(first), let last = g.spans.last else { continue }
            if g.focused {
                for span in g.spans where ok(span) {
                    d.fills.append(.init(range: NSRange(location: span.start, length: span.length),
                                         color: NSColor.protocolSegment.withAlphaComponent(0.12)))
                }
            }
            d.segments.append(SegmentSpec(key: g.key, range: NSRange(location: first.start, length: last.end - first.start),
                                          label: g.label, caption: g.caption, help: g.help, focused: g.focused,
                                          prompt: g.prompt, layer: g.layer, item: g.item, reference: g.reference))
        }
        // Time indicators ("[~5 min]") are ignored for coding: shown faint.
        for span in model.timeIndicators(fileKey) where ok(span) {
            d.dimmed.append(NSRange(location: span.start, length: span.length))
        }
        if model.showOtherLayers {
            for layer in p.layers where layer.key != model.activeLayerKey && model.isLayerVisible(layer.key) {
                for s in layer.selections[fileKey] ?? [] where !s.irrelevant && s.segment == nil {
                    for span in s.spans where ok(span) {
                        d.underlines.append(.init(range: NSRange(location: span.start, length: span.length),
                                                  color: model.selectionColour(s, in: layer)))
                    }
                }
            }
        }
        if speakers {
            // A turn whose words are all irrelevant is greyed out like them,
            // header line and margin name included.
            let ns = text as NSString
            let quiet = d.dimmed.sorted { $0.location < $1.location }
            for t in model.turns(fileKey) {
                var color = model.speakerColor(t.label, in: fileKey)
                if !quiet.isEmpty, Self.covered(t.body, by: quiet, in: ns) { color = Self.irrelevantColor }
                d.headers.append(.init(range: NSRange(location: t.header.start, length: t.header.length), color: color))
                let end = max(t.header.end, t.body.end)
                d.turns.append(TurnSpec(range: NSRange(location: t.header.start, length: end - t.header.start),
                                        name: model.speakerName(t.label, in: fileKey), color: color,
                                        person: model.person(forSpeaker: t.label, in: fileKey) ?? ""))
            }
        }
        // Find: every match, and the current one.
        if model.findVisible, model.findFile == fileKey {
            for (i, m) in model.findMatches.enumerated() where ok(m) {
                let r = NSRange(location: m.start, length: m.length)
                if i == model.findCurrent { d.currentFound = r } else { d.found.append(r) }
            }
        }
        return d
    }

    /// Irrelevant text, and everything in it (speaker names too).
    static let irrelevantColor = NSColor.tertiaryLabelColor

    /// True if `span` has words and every one of them lies in `ranges`
    /// (sorted by location); blank characters between ranges don't count.
    static func covered(_ span: TextSpan, by ranges: [NSRange], in ns: NSString) -> Bool {
        let end = min(span.end, ns.length)
        guard span.start >= 0, end > span.start, !blank(ns, span.start, end) else { return false }
        var pos = span.start
        for r in ranges where NSMaxRange(r) > pos {
            if r.location >= end { break }
            if r.location > pos, !blank(ns, pos, r.location) { return false }
            pos = max(pos, NSMaxRange(r))
            if pos >= end { return true }
        }
        return blank(ns, pos, end)
    }

    static func blank(_ ns: NSString, _ a: Int, _ b: Int) -> Bool {
        guard b > a else { return true }
        return ns.substring(with: NSRange(location: a, length: b - a))
            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    // MARK: Keys

    /// Single keys while reading (no modifiers): see the coding bar's
    /// keyboard help. Returns true if handled.
    func handleKey(_ key: String, _ tv: CodingNSTextView) -> Bool {
        switch key {
        case "\r", "\u{3}", "k":
            guard model.canCode else { return false }
            model.paletteVisible = true
        case "1", "2", "3", "4", "5", "6", "7", "8", "9":
            guard model.canCode, let n = Int(key) else { return false }
            model.applyQuickCode(n)
        case "0":
            guard model.canCode else { return false }
            model.toggleIrrelevant()
        case "h":
            guard model.hasTextSelection else { return false }
            model.highlightOnly()
        case "t":
            selectTurn(tv)
        case "p":
            selectUnit(tv, sentences: false)
        case "s":
            selectUnit(tv, sentences: true)
        case "]":
            model.stepSelection(1)
        case "[":
            model.stepSelection(-1)
        case "\u{7f}", "\u{f728}":
            guard !model.hasTextSelection, model.focusedSelection != nil else { return false }
            model.deleteFocusedSelection()
        case "q", "a":
            return model.handleProtocolKey(key)
        case "\u{1b}":
            model.paletteVisible = false
            model.protocolPalette = nil
            model.focusedSelection = nil
            tv.setSelectedRange(NSRange(location: tv.selectedRange().location, length: 0))
        default:
            return false
        }
        return true
    }

    /// Selects the speaker turn at the insertion point (its words, not the
    /// header).
    func selectTurn(_ tv: CodingNSTextView) {
        let caret = tv.selectedRange().location
        guard let turn = TurnDetector.turn(at: caret, in: model.turns(fileKey)), turn.body.length > 0 else {
            NSSound.beep()
            return
        }
        tv.setSelectedRange(Self.withoutTimeIndicators(NSRange(location: turn.body.start, length: turn.body.length), in: tv.string))
    }

    /// A range without time indicators ("[~5 min]") or white space at its
    /// ends (they are ignored for coding).
    static func withoutTimeIndicators(_ r: NSRange, in text: String) -> NSRange {
        let trimmed = TimeIndicators.trim([TextSpan(start: r.location, length: r.length)], pages: [text])
        guard let span = trimmed.first else { return NSRange(location: r.location, length: 0) }
        return NSRange(location: span.start, length: span.length)
    }

    /// Selects the paragraph (or sentence) at the insertion point, without
    /// surrounding spaces.
    func selectUnit(_ tv: CodingNSTextView, sentences: Bool) {
        let ns = tv.string as NSString
        guard ns.length > 0 else { return }
        let caret = min(tv.selectedRange().location, ns.length - 1)
        var range = ns.paragraphRange(for: NSRange(location: caret, length: 0))
        if sentences {
            var found: NSRange?
            ns.enumerateSubstrings(in: range, options: .bySentences) { _, r, _, stop in
                if NSLocationInRange(caret, r) || r.location > caret {
                    found = r
                    stop.pointee = true
                }
            }
            if let found { range = found }
        }
        tv.setSelectedRange(Self.withoutTimeIndicators(Self.trimmed(range, in: ns), in: tv.string))
    }

    static func trimmed(_ r: NSRange, in ns: NSString) -> NSRange {
        var a = r.location, b = NSMaxRange(r)
        while a < b, let u = UnicodeScalar(ns.character(at: a)), CharacterSet.whitespacesAndNewlines.contains(u) { a += 1 }
        while b > a, let u = UnicodeScalar(ns.character(at: b - 1)), CharacterSet.whitespacesAndNewlines.contains(u) { b -= 1 }
        return NSRange(location: a, length: b - a)
    }
}

// MARK: - Margins

/// Coding stripes beside the text, one per selection, in lanes so
/// overlapping selections sit side by side; irrelevant text has a dashed
/// grey ribbon. Click one to focus it.
struct StripeMargin: View {
    @Environment(AppModel.self) private var model
    var marks: [PlacedMark]

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.clear
            ForEach(marks) { m in
                Ribbon(color: Color(nsColor: m.color), focused: m.focused, dashed: m.dashed, height: max(6, m.height))
                    .padding(.horizontal, 3)
                    .contentShape(Rectangle())
                    // Double-click: its open codes in the Inductive Coding Chart.
                    .onTapGesture(count: 2) { model.flashOpenCodes(selection: m.target) }
                    .simultaneousGesture(TapGesture().onEnded { model.focusSelection(m.target) })
                    .help(m.text)
                    .offset(x: 8 + CGFloat(m.lane) * 9, y: m.y)
            }
        }
    }
}

/// One coding stripe: solid in the code's colour, or dashed grey for
/// irrelevant text.
struct Ribbon: View {
    var color: Color
    var focused: Bool
    var dashed: Bool
    var height: CGFloat

    var body: some View {
        let width: CGFloat = focused ? 6 : 4
        Group {
            if dashed {
                Path { p in
                    p.move(to: CGPoint(x: width / 2, y: 0))
                    p.addLine(to: CGPoint(x: width / 2, y: height))
                }
                .stroke(color.opacity(focused ? 0.9 : 0.6), style: StrokeStyle(lineWidth: width, lineCap: .butt, dash: [5, 3]))
            } else {
                RoundedRectangle(cornerRadius: 2).fill(color.opacity(focused ? 1 : 0.8))
            }
        }
        .frame(width: width, height: height)
        .overlay(
            RoundedRectangle(cornerRadius: 2)
                .strokeBorder(Color.primary.opacity(focused ? 0.6 : 0), lineWidth: 1)
        )
    }
}

/// Open code labels beside the stripes (only when the window is wide
/// enough). Each label sits level with the top of its stripe, in the
/// stripe's colour: the open codes' working identifiers on the first line,
/// then their names in bold, wrapped so the whole label shows. When labels
/// would overlap, the later one moves down, and is left out if that would
/// take its first line past its stripe (a focused selection's label always
/// shows).
struct CodeNameMargin: View {
    @Environment(AppModel.self) private var model
    var marks: [PlacedMark]
    var width: CGFloat

    /// The names' font (bold, as drawn below) for measuring.
    static let nameFont = NSFont.boldSystemFont(ofSize: 11)
    /// The badges' font (WorkingBadge: caption, medium, monospaced digits).
    static let badgeFont = NSFont.monospacedDigitSystemFont(ofSize: 10, weight: .medium)
    static let badgeRowHeight: CGFloat = 17
    static let badgeSpacing: CGFloat = 4
    static let rowSpacing: CGFloat = 2
    /// Space kept free between one label and the next.
    static let gap: CGFloat = 6

    struct Placed: Identifiable {
        var mark: PlacedMark
        var y: CGFloat
        var badgeRows: [[LabelBadge]]
        var id: String { mark.id }
    }

    /// The width a label's text and badges wrap to.
    static func textWidth(_ width: CGFloat) -> CGFloat { max(40, width - 14) }

    /// A badge's width as WorkingBadge draws it (text, padding, border),
    /// rounded up.
    static func badgeWidth(_ text: String) -> CGFloat {
        let w = (text as NSString).size(withAttributes: [.font: badgeFont]).width
        return ceil(w) + 16
    }

    /// The badges in rows that fit the width (nearly always one row).
    static func badgeRows(_ badges: [LabelBadge], width: CGFloat) -> [[LabelBadge]] {
        var rows: [[LabelBadge]] = []
        var row: [LabelBadge] = []
        var used: CGFloat = 0
        for b in badges {
            let w = badgeWidth(b.text)
            if !row.isEmpty, used + badgeSpacing + w > width {
                rows.append(row)
                row = []
                used = 0
            }
            used += (row.isEmpty ? 0 : badgeSpacing) + w
            row.append(b)
        }
        if !row.isEmpty { rows.append(row) }
        return rows
    }

    /// The height of the names, wrapped to `width`.
    static func nameHeight(_ text: String, width: CGFloat) -> CGFloat {
        guard !text.isEmpty else { return 0 }
        let r = (text as NSString).boundingRect(with: NSSize(width: width, height: CGFloat.greatestFiniteMagnitude),
                                                options: [.usesLineFragmentOrigin, .usesFontLeading],
                                                attributes: [.font: nameFont])
        return ceil(r.height) + 1
    }

    static func arrange(_ marks: [PlacedMark], width: CGFloat) -> [Placed] {
        let w = textWidth(width)
        var result: [Placed] = []
        var nextFree: CGFloat = -.infinity
        let sorted = marks.sorted { a, b in a.y != b.y ? a.y < b.y : a.lane < b.lane }
        for m in sorted where !m.label.isEmpty || !m.badges.isEmpty {
            let rows = badgeRows(m.badges, width: w)
            let names = nameHeight(m.label, width: w)
            let parts = rows.count + (m.label.isEmpty ? 0 : 1)
            let height = CGFloat(rows.count) * badgeRowHeight + names + rowSpacing * CGFloat(max(0, parts - 1))
            let firstLine = rows.isEmpty ? min(names, 15) : badgeRowHeight
            let y = max(m.y - 1, nextFree)
            guard y <= m.y + max(0, m.height - firstLine) || m.focused else { continue }
            result.append(Placed(mark: m, y: y, badgeRows: rows))
            nextFree = y + height + gap
        }
        return result
    }

    var body: some View {
        let w = Self.textWidth(width)
        ZStack(alignment: .topLeading) {
            Color.clear
            ForEach(Self.arrange(marks, width: width)) { p in
                let color = Color(nsColor: p.mark.color)
                VStack(alignment: .leading, spacing: Self.rowSpacing) {
                    ForEach(Array(p.badgeRows.enumerated()), id: \.offset) { _, row in
                        HStack(spacing: Self.badgeSpacing) {
                            ForEach(Array(row.enumerated()), id: \.offset) { _, badge in
                                WorkingBadge(text: badge.text, color: Color(nsColor: badge.color))
                            }
                        }
                        .frame(height: Self.badgeRowHeight)
                    }
                    if !p.mark.label.isEmpty {
                        Text(p.mark.label)
                            .font(.system(size: 11, weight: .bold))
                            .foregroundStyle(color)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(width: w, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: 4)
                        .fill(color.opacity(p.mark.focused ? 0.12 : 0))
                        .padding(-3)
                )
                .contentShape(Rectangle())
                // Double-click: these open codes in the Inductive Coding Chart.
                .onTapGesture(count: 2) { model.flashOpenCodes(selection: p.mark.target) }
                .simultaneousGesture(TapGesture().onEnded { model.focusSelection(p.mark.target) })
                .help(p.mark.text)
                .offset(x: 6, y: p.y)
            }
        }
    }
}

/// The Interlocutor layer's margin: a line down each speaker's turn, with
/// the speaker's name beside it on the left, turned a quarter to the left
/// (reading upwards) so the margin can stay narrow. The name is centred on
/// the part of the line that is on screen, so on a long turn it moves as the
/// text scrolls and who is speaking stays in view, never leaving its turn.
/// Greyscale (see AppModel.speakerColor).
struct SpeakerMargin: View {
    var marks: [PlacedMark]
    var width: CGFloat
    /// Double-click on a name: the person speaking (shown in the
    /// Interactions Chart).
    var onDoubleClick: (String) -> Void = { _ in }

    /// The name's thickness across the margin, and its longest length.
    static let thickness: CGFloat = 14
    static let maxLength: CGFloat = 260
    static let kerning: CGFloat = 0.5
    static let font = NSFont.systemFont(ofSize: 10, weight: .semibold)
    /// Where the line runs, from the margin's right edge (next to the
    /// text); the name sits just left of it.
    static let lineInset: CGFloat = 9
    static let gap: CGFloat = 4

    /// A name's length along the line (in capitals).
    static func length(_ name: String) -> CGFloat {
        let w = (name.uppercased() as NSString).size(withAttributes: [.font: font, .kern: kerning]).width
        return min(maxLength, ceil(w) + 2)
    }

    /// Where the middle of a name goes: the middle of the part of its turn's
    /// line that is on screen (`visible`), kept inside the turn so the whole
    /// name stays beside its own line.
    static func centreY(_ m: PlacedMark, length: CGFloat, visible: ClosedRange<CGFloat>) -> CGFloat {
        let top = max(m.y, visible.lowerBound)
        let bottom = min(m.y + m.height, visible.upperBound)
        let middle = bottom > top ? (top + bottom) / 2 : m.y + m.height / 2
        let half = length / 2
        guard m.height > length else { return m.y + m.height / 2 }
        return min(max(middle, m.y + half), m.y + m.height - half)
    }

    var body: some View {
        // Measured once per change of marks, not on every scroll step (only
        // the GeometryReader's content runs again as the text scrolls).
        var lengths: [String: CGFloat] = [:]
        for m in marks { lengths[m.id] = min(Self.length(m.text), max(Self.thickness, m.height)) }
        let lineX = width - Self.lineInset
        return GeometryReader { geo in
            // The part of the document on screen, in this margin's
            // coordinates (from FillingScroll's coordinate space).
            let space = NamedCoordinateSpace.named(ScrollSpace.document)
            let viewport = geo.bounds(of: space)
            let top = viewport?.minY ?? max(0, -geo.frame(in: space).minY)
            let visible = top...max(top, viewport?.maxY ?? (top + 10_000))
            ZStack(alignment: .topLeading) {
                Color.clear
                ForEach(marks) { m in
                    let color = Color(nsColor: m.color)
                    RoundedRectangle(cornerRadius: 1)
                        .fill(color.opacity(0.45))
                        .frame(width: 2, height: max(8, m.height))
                        .offset(x: lineX - 1, y: m.y)
                    let length = lengths[m.id] ?? Self.thickness
                    SpeakerLabel(name: m.text, color: color, length: length, person: m.person,
                                 onDoubleClick: onDoubleClick)
                        .offset(x: lineX - Self.gap - Self.thickness,
                                y: Self.centreY(m, length: length, visible: visible) - length / 2)
                }
            }
            .frame(width: geo.size.width, height: geo.size.height, alignment: .topLeading)
        }
    }
}

/// A speaker's name in capitals, reading upwards (turned 90° anticlockwise),
/// for the left of a turn's line.
struct SpeakerLabel: View {
    var name: String
    var color: Color
    var length: CGFloat
    var person: String = ""
    var onDoubleClick: (String) -> Void = { _ in }

    var body: some View {
        let t = SpeakerMargin.thickness
        Text(name.uppercased())
            .font(.system(size: 10, weight: .semibold))
            .kerning(SpeakerMargin.kerning)
            .foregroundStyle(color)
            .lineLimit(1)
            .truncationMode(.tail)
            .frame(width: length, height: t)
            .rotationEffect(.degrees(-90))
            .frame(width: t, height: length)
            .contentShape(Rectangle())
            .onTapGesture(count: 2) { if !person.isEmpty { onDoubleClick(person) } }
            .help(tooltip)
    }

    /// A plain String, so `.help` takes its String overload.
    var tooltip: String {
        person.isEmpty ? name : name + "\nDouble-click to show in the Interactions Chart"
    }
}

/// Protocol segments at the far left: a bracket down each segment (dashed
/// for a prompt, solid for a response) with its item number and part, the
/// item's label, and a bubble for the item's summary in this file (dotted
/// while there is none; double-click it to write one). Click a segment to
/// focus it. Segments of another layer (shown while coding on an inductive
/// layer) are lighter, and only for reference.
struct SegmentMargin: View {
    @Environment(AppModel.self) private var model
    var fileKey: String
    var marks: [PlacedMark]
    var width: CGFloat
    /// The segment whose summary is being edited.
    @State private var editing: String?

    var body: some View {
        let color = Color(nsColor: .protocolSegment)
        let wide = width >= ColumnLayout.protocolWidth
        ZStack(alignment: .topTrailing) {
            Color.clear
            ForEach(marks) { m in
                HStack(alignment: .top, spacing: 5) {
                    VStack(alignment: .trailing, spacing: 2) {
                        Text(m.label)
                            .font(.system(size: 10, weight: .semibold).monospacedDigit())
                            .foregroundStyle(color.opacity(m.focused ? 1 : 0.8))
                            .lineLimit(1)
                        if wide {
                            Text(m.caption)
                                .font(.system(size: 11, weight: m.focused ? .semibold : .regular))
                                .foregroundStyle(color)
                                .lineLimit(3)
                                .multilineTextAlignment(.trailing)
                        }
                        if !m.item.isEmpty {
                            // Read here, not placed with the marks, so typing
                            // a summary doesn't lay the text out again.
                            SummaryBubble(summary: model.protocolSummary(layer: m.layer, file: fileKey, item: m.item),
                                          color: color)
                                .padding(.top, 1)
                                .onTapGesture(count: 2) { editing = m.id }
                                .popover(isPresented: Binding(get: { editing == m.id },
                                                              set: { if !$0, editing == m.id { editing = nil } }),
                                         arrowEdge: .trailing) {
                                    ProtocolSummaryEditor(model: model, layer: m.layer, file: fileKey, item: m.item)
                                }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .padding(.top, 1)
                    Bracket(dashed: m.dashed, focused: m.focused, color: color, height: max(10, m.height))
                }
                .opacity(m.reference ? 0.6 : 1)
                .frame(width: max(0, width - 10 - CGFloat(m.lane) * 7), alignment: .trailing)
                .contentShape(Rectangle())
                .onTapGesture {
                    if !m.reference { model.focusSelection(m.target) }
                }
                .help(m.text)
                .offset(x: -6 - CGFloat(m.lane) * 7, y: m.y)
            }
        }
    }
}

/// A protocol item's summary in a file, as a small bubble under its label:
/// a dotted circle while there is none, filled once written.
struct SummaryBubble: View {
    var summary: String
    var color: Color

    var body: some View {
        let empty = summary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        ZStack {
            if empty {
                Circle().strokeBorder(color.opacity(0.75), style: StrokeStyle(lineWidth: 1.2, dash: [2, 2]))
            } else {
                Circle().fill(color.opacity(0.85))
                Image(systemName: "text.alignleft")
                    .font(.system(size: 7, weight: .bold))
                    .foregroundStyle(.white)
            }
        }
        .frame(width: 14, height: 14)
        .contentShape(Circle())
        .help(empty ? "No summary yet: double-click to write one (it shows in the Protocol Responses report)."
                    : summary + "\n\nDouble-click to edit.")
    }
}

/// Writes a protocol item's summary for a file in a deductive layer (the
/// layer's Framework Matrix cell), as typed. (Takes the model directly: a
/// popover is hosted apart from the window's views.)
struct ProtocolSummaryEditor: View {
    let model: AppModel
    var layer: String
    var file: String
    var item: String
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var loaded = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(model.protocolItemTitle(item)).font(.headline)
            Text("Summary of what “\(model.itemTitle(file))” says for this item, in \(model.project.layer(layer)?.name ?? "this layer"). It shows in the Protocol Responses report.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            TextEditor(text: $text)
                .font(.body)
                .scrollContentBackground(.hidden)
                .padding(4)
                .background(RoundedRectangle(cornerRadius: 6).fill(Color(nsColor: .textBackgroundColor)))
                .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Color.secondary.opacity(0.3)))
                .frame(height: 140)
            HStack {
                Button("Clear") { text = "" }
                    .disabled(text.isEmpty)
                Spacer()
                Button("Done") { dismiss() }
                    .keyboardShortcut(.defaultAction)
            }
            .controlSize(.small)
        }
        .padding(12)
        .frame(width: 340)
        .modifier(NoWritingTools())
        .onAppear {
            text = model.protocolSummary(layer: layer, file: file, item: item)
            loaded = true
        }
        .onChange(of: text) { _, new in
            guard loaded else { return }
            model.setProtocolSummary(new, layer: layer, file: file, item: item)
        }
    }
}

/// A segment's bracket: a line down its lines with short ticks at the top
/// and bottom; dashed for a prompt.
struct Bracket: View {
    var dashed: Bool
    var focused: Bool
    var color: Color
    var height: CGFloat

    var body: some View {
        Path { p in
            p.move(to: CGPoint(x: 5, y: 0.5))
            p.addLine(to: CGPoint(x: 0.5, y: 0.5))
            p.addLine(to: CGPoint(x: 0.5, y: height - 0.5))
            p.addLine(to: CGPoint(x: 5, y: height - 0.5))
        }
        .stroke(color.opacity(focused ? 1 : 0.7),
                style: StrokeStyle(lineWidth: focused ? 2 : 1.5, lineCap: .butt, lineJoin: .miter, dash: dashed ? [4, 3] : []))
        .frame(width: 6, height: height)
    }
}

// MARK: - The text view

/// The full-text's text view: read-only, selectable, as tall as its text
/// (SwiftUI scrolls it). Single keys code and select (`onKey`).
final class CodingNSTextView: NSTextView {
    var onKey: ((String, CodingNSTextView) -> Bool)?
    var onWidthChange: (() -> Void)?
    var extraMenuItems: (() -> [NSMenuItem])?
    /// A double-click on a character (its offset); true if it was taken
    /// (a coded highlight), so it doesn't also select the word.
    var onDoubleClick: ((Int) -> Bool)?
    /// Edit › Find (⌘F, ⌘G, ⇧⌘G, ⌘E), by `NSTextFinder.Action` tag: the app's
    /// own find bar, not the text view's (which needs an NSScrollView of
    /// its own, and this text view is in SwiftUI's).
    var onFind: ((Int) -> Void)?

    override func performTextFinderAction(_ sender: Any?) {
        onFind?((sender as? NSValidatedUserInterfaceItem)?.tag ?? 1)
    }

    override func performFindPanelAction(_ sender: Any?) {
        onFind?((sender as? NSValidatedUserInterfaceItem)?.tag ?? 1)
    }

    override func validateMenuItem(_ menuItem: NSMenuItem) -> Bool {
        if Self.findActions.contains(menuItem.action) { return true }
        return super.validateMenuItem(menuItem)
    }

    static let findActions: [Selector?] = [#selector(NSResponder.performTextFinderAction(_:)),
                                           #selector(NSTextView.performFindPanelAction(_:))]

    override func mouseDown(with event: NSEvent) {
        if event.clickCount == 2, let onDoubleClick, let offset = characterOffset(at: event), onDoubleClick(offset) {
            return
        }
        super.mouseDown(with: event)
    }

    /// The character under the pointer, if it is on one (not in the blank
    /// space beside or after the text).
    func characterOffset(at event: NSEvent) -> Int? {
        guard let lm = layoutManager, let tc = textContainer else { return nil }
        let point = convert(event.locationInWindow, from: nil)
        let inContainer = NSPoint(x: point.x - textContainerOrigin.x, y: point.y - textContainerOrigin.y)
        let glyph = lm.glyphIndex(for: inContainer, in: tc, fractionOfDistanceThroughGlyph: nil)
        guard glyph < lm.numberOfGlyphs else { return nil }
        let rect = lm.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1), in: tc)
        guard rect.insetBy(dx: -1, dy: -1).contains(inContainer) else { return nil }
        let offset = lm.characterIndexForGlyph(at: glyph)
        return offset < (string as NSString).length ? offset : nil
    }

    override func setFrameSize(_ newSize: NSSize) {
        let widthChanged = abs(newSize.width - frame.width) > 0.5
        super.setFrameSize(newSize)
        if widthChanged { onWidthChange?() }
    }

    override func keyDown(with event: NSEvent) {
        let mods = event.modifierFlags.intersection([.command, .control, .option])
        if mods.isEmpty, let chars = event.charactersIgnoringModifiers?.lowercased(), !chars.isEmpty,
           let onKey, onKey(chars, self) {
            return
        }
        super.keyDown(with: event)
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        let menu = super.menu(for: event) ?? NSMenu()
        Platform.stripOutsideServices(menu)
        if let extra = extraMenuItems?(), !extra.isEmpty {
            menu.insertItem(.separator(), at: 0)
            for item in extra.reversed() { menu.insertItem(item, at: 0) }
        }
        return menu
    }

    override var acceptsFirstResponder: Bool { true }
}

struct CodingTextView: NSViewRepresentable {
    var model: AppModel
    var fileKey: String
    var text: String
    var markdown: Bool
    var font: NSFont
    var lineSpacing: Double
    var decorations: TextDecorations
    var reveal: RevealRequest?
    var clearRevision: Int
    var position: Int?
    var onSelection: ([TextSpan]) -> Void
    var onClick: (Int) -> Void
    var onDoubleClick: (Int) -> Bool
    var onKey: (String, CodingNSTextView) -> Bool
    /// Stripes, speaker turns and protocol segments, placed.
    var onPlaced: ([PlacedMark], [PlacedMark], [PlacedMark]) -> Void
    var onPosition: (Int) -> Void

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> CodingNSTextView {
        let storage = NSTextStorage()
        let layout = NSLayoutManager()
        storage.addLayoutManager(layout)
        let container = NSTextContainer(size: NSSize(width: 0, height: CGFloat.greatestFiniteMagnitude))
        container.widthTracksTextView = true
        layout.addTextContainer(container)
        let tv = CodingNSTextView(frame: .zero, textContainer: container)
        tv.isEditable = false
        tv.isSelectable = true
        tv.isRichText = false
        tv.importsGraphics = false
        tv.isVerticallyResizable = false
        tv.isHorizontallyResizable = false
        tv.autoresizingMask = []
        tv.drawsBackground = false
        tv.textContainerInset = NSSize(width: 4, height: 28)
        tv.usesFindBar = true
        tv.isIncrementalSearchingEnabled = true
        // Nothing that could look things up, fetch link previews or hand
        // text to a service.
        tv.isAutomaticLinkDetectionEnabled = false
        tv.isAutomaticDataDetectionEnabled = false
        tv.isContinuousSpellCheckingEnabled = false
        tv.isGrammarCheckingEnabled = false
        tv.isAutomaticTextCompletionEnabled = false
        tv.displaysLinkToolTips = false
        #if compiler(>=6.0)
        if #available(macOS 15.0, *) { tv.writingToolsBehavior = .none }
        #endif
        tv.delegate = context.coordinator
        context.coordinator.parent = self
        tv.onKey = { [weak coordinator = context.coordinator] key, view in
            coordinator?.parent?.onKey(key, view) ?? false
        }
        tv.onDoubleClick = { [weak coordinator = context.coordinator] offset in
            coordinator?.parent?.onDoubleClick(offset) ?? false
        }
        tv.onFind = { [weak coordinator = context.coordinator] tag in
            coordinator?.parent?.model.findAction(tag)
        }
        tv.onWidthChange = { [weak coordinator = context.coordinator, weak tv] in
            guard let coordinator, let tv else { return }
            coordinator.place(in: tv, force: true)
        }
        tv.extraMenuItems = { [weak coordinator = context.coordinator] in
            coordinator?.menuItems() ?? []
        }
        apply(to: tv, coordinator: context.coordinator, initial: true)
        model.documentView = tv
        return tv
    }

    static func dismantleNSView(_ tv: CodingNSTextView, coordinator: Coordinator) {
        coordinator.reportPosition(tv)
    }

    /// Measures only real widths, and remembers the height until the text or
    /// width changes (docs/MAINTENANCE.md §Layout).
    func sizeThatFits(_ proposal: ProposedViewSize, nsView: CodingNSTextView, context: Context) -> CGSize? {
        let c = context.coordinator
        let offered = proposal.height.flatMap { $0.isFinite ? $0 : nil } ?? 0
        guard let width = proposal.width, width.isFinite, width > 0 else {
            return CGSize(width: c.measured?.width ?? 600, height: max(c.measured?.height ?? 600, offered))
        }
        if let m = c.measured, abs(m.width - width) < 0.5, m.version == c.version {
            return CGSize(width: width, height: max(m.height, offered))
        }
        let height = Self.fittingHeight(of: nsView, width: width)
        c.measured = (width, c.version, height)
        return CGSize(width: width, height: max(height, offered))
    }

    static func fittingHeight(of tv: NSTextView, width: CGFloat) -> CGFloat {
        guard let lm = tv.layoutManager, let tc = tv.textContainer else { return 0 }
        let inset = tv.textContainerInset
        let lineWidth = max(1, width - 2 * inset.width)
        if abs(tc.containerSize.width - lineWidth) > 0.5 {
            tc.containerSize = NSSize(width: lineWidth, height: CGFloat.greatestFiniteMagnitude)
        }
        lm.ensureLayout(for: tc)
        let used = lm.usedRect(for: tc)
        let extra = lm.extraLineFragmentRect
        let line = (tv.font?.pointSize ?? 15) * 1.6
        return ceil(max(used.maxY, extra.maxY, line) + 2 * inset.height)
    }

    func updateNSView(_ tv: CodingNSTextView, context: Context) {
        context.coordinator.parent = self
        apply(to: tv, coordinator: context.coordinator, initial: false)
    }

    private func apply(to tv: CodingNSTextView, coordinator c: Coordinator, initial: Bool) {
        if initial || text != c.text || font != c.font || lineSpacing != c.lineSpacing {
            c.programmatic = true
            // (Not tv.font = …: that would restyle Markdown headings too.)
            tv.textStorage?.setAttributedString(Self.styled(text, markdown: markdown, font: font, lineSpacing: lineSpacing))
            c.programmatic = false
            c.text = text
            c.font = font
            c.lineSpacing = lineSpacing
            c.applied = nil
            c.version += 1
            c.measured = nil
        }
        if let lm = tv.layoutManager, c.applied != decorations {
            let full = NSRange(location: 0, length: (tv.string as NSString).length)
            for key in [NSAttributedString.Key.backgroundColor, .foregroundColor, .underlineStyle, .underlineColor] {
                lm.removeTemporaryAttribute(key, forCharacterRange: full)
            }
            func fits(_ r: NSRange) -> Bool { NSMaxRange(r) <= full.length }
            for f in decorations.fills where fits(f.range) {
                lm.addTemporaryAttribute(.backgroundColor, value: f.color, forCharacterRange: f.range)
            }
            // Find: over the coding, so every match shows.
            for r in decorations.found where fits(r) {
                lm.addTemporaryAttribute(.backgroundColor, value: NSColor.findHighlightColor.withAlphaComponent(0.45),
                                         forCharacterRange: r)
            }
            if let r = decorations.currentFound, fits(r) {
                lm.addTemporaryAttribute(.backgroundColor, value: NSColor.findHighlightColor, forCharacterRange: r)
            }
            for u in decorations.underlines where fits(u.range) {
                lm.addTemporaryAttribute(.underlineStyle, value: NSUnderlineStyle.thick.rawValue, forCharacterRange: u.range)
                lm.addTemporaryAttribute(.underlineColor, value: u.color.withAlphaComponent(0.8), forCharacterRange: u.range)
            }
            for h in decorations.headers where fits(h.range) {
                lm.addTemporaryAttribute(.foregroundColor, value: h.color, forCharacterRange: h.range)
            }
            // After the speaker headers, so irrelevant text is greyed out
            // whole, speaker names included.
            for r in decorations.dimmed where fits(r) {
                lm.addTemporaryAttribute(.foregroundColor, value: TextCodingView.irrelevantColor, forCharacterRange: r)
            }
            c.applied = decorations
            c.place(in: tv, force: true)
        } else {
            c.place(in: tv, force: false)
        }
        if clearRevision != c.clearRevision {
            c.clearRevision = clearRevision
            if !initial {
                let r = tv.selectedRange()
                c.programmatic = true
                tv.setSelectedRange(NSRange(location: NSMaxRange(r), length: 0))
                c.programmatic = false
            }
        }
        if let reveal, reveal.revision != c.revealRevision {
            c.revealRevision = reveal.revision
            c.restored = true
            model.consumeReveal(reveal.revision)
            if let first = reveal.spans.first, let last = reveal.spans.last {
                let range = NSRange(location: first.start, length: last.end - first.start)
                if NSMaxRange(range) <= (tv.string as NSString).length {
                    DispatchQueue.main.async { c.scrollToCentre(range, in: tv, flash: true) }
                }
            }
        } else if !c.restored {
            c.restored = true
            if let position, position > 0, position < (tv.string as NSString).length {
                DispatchQueue.main.async { c.scrollToTop(position, in: tv) }
            }
        }
        if initial {
            c.clearRevision = clearRevision
            DispatchQueue.main.async { tv.window?.makeFirstResponder(tv) }
        }
    }

    /// The text with the reading font and spacing; Markdown headings bold.
    static func styled(_ text: String, markdown: Bool, font: NSFont, lineSpacing: Double) -> NSAttributedString {
        let paragraph = NSMutableParagraphStyle()
        paragraph.lineHeightMultiple = CGFloat(lineSpacing)
        paragraph.paragraphSpacing = font.pointSize * 0.5
        let s = NSMutableAttributedString(string: text, attributes: [
            .font: font,
            .foregroundColor: NSColor.labelColor,
            .paragraphStyle: paragraph,
        ])
        if markdown {
            let ns = text as NSString
            var location = 0
            while location < ns.length {
                let line = ns.lineRange(for: NSRange(location: location, length: 0))
                let content = ns.substring(with: line)
                if content.hasPrefix("#") {
                    let level = content.prefix(while: { $0 == "#" }).count
                    let size = font.pointSize + CGFloat(max(0, 4 - level)) * 1.5
                    let bold = NSFontManager.shared.convert(NSFont(descriptor: font.fontDescriptor, size: size) ?? font,
                                                            toHaveTrait: .boldFontMask)
                    s.addAttribute(.font, value: bold, range: line)
                }
                location = NSMaxRange(line)
            }
        }
        return s
    }

    @MainActor
    final class Coordinator: NSObject, NSTextViewDelegate {
        var parent: CodingTextView?
        var text = ""
        var font: NSFont?
        var lineSpacing: Double = 0
        var applied: TextDecorations?
        var clearRevision = -1
        var revealRevision = -1
        var restored = false
        /// On while the app itself changes the text or selection.
        var programmatic = false
        var version = 0
        var measured: (width: CGFloat, version: Int, height: CGFloat)?
        var placedFor: (version: Int, width: CGFloat, decorations: TextDecorations?)?
        var lastStripes: [PlacedMark] = []
        var lastTurns: [PlacedMark] = []
        var lastSegments: [PlacedMark] = []

        /// Works out where stripes and speaker names go, from the text laid
        /// out at the view's actual width; reports them when they change.
        func place(in tv: NSTextView, force: Bool) {
            guard let lm = tv.layoutManager, let tc = tv.textContainer, tv.frame.width > 0, let parent else { return }
            let width = tv.frame.width
            if !force, let p = placedFor, p.version == version, abs(p.width - width) < 0.5, p.decorations == applied { return }
            placedFor = (version, width, applied)
            let length = (tv.string as NSString).length
            guard length > 0 else { return }
            lm.ensureLayout(for: tc)
            let originY = tv.textContainerInset.height
            func yRange(_ r: NSRange) -> (CGFloat, CGFloat) {
                let a = max(0, min(r.location, length - 1))
                let b = max(a, min(NSMaxRange(r) - 1, length - 1))
                let top = lm.lineFragmentRect(forGlyphAt: lm.glyphIndexForCharacter(at: a), effectiveRange: nil)
                let bottom = lm.lineFragmentRect(forGlyphAt: lm.glyphIndexForCharacter(at: b), effectiveRange: nil)
                return (originY + top.minY, originY + bottom.maxY)
            }
            // Stripes in lanes: each takes the first lane free at its top.
            var laneEnds: [CGFloat] = []
            var stripes: [PlacedMark] = []
            for s in parent.decorations.stripes.sorted(by: { $0.range.location < $1.range.location }) {
                let (y0, y1) = yRange(s.range)
                var lane = laneEnds.firstIndex { $0 < y0 - 2 } ?? laneEnds.count
                if lane >= 5 { lane = 4 }
                if lane == laneEnds.count { laneEnds.append(y1) } else { laneEnds[lane] = max(laneEnds[lane], y1) }
                stripes.append(PlacedMark(id: s.key, y: y0 + 3, height: y1 - y0 - 6, lane: lane, color: s.color,
                                          text: s.help, focused: s.focused, label: s.label, badges: s.badges,
                                          dashed: s.dashed))
            }
            var turns: [PlacedMark] = []
            for (i, t) in parent.decorations.turns.enumerated() {
                let (y0, y1) = yRange(t.range)
                turns.append(PlacedMark(id: "t\(i)", y: y0, height: y1 - y0, lane: 0, color: t.color, text: t.name, focused: false,
                                        person: t.person))
            }
            // Segments in lanes too (nested or overlapping segments are rare).
            var segmentEnds: [CGFloat] = []
            var segments: [PlacedMark] = []
            for g in parent.decorations.segments.sorted(by: { $0.range.location < $1.range.location }) {
                let (y0, y1) = yRange(g.range)
                var lane = segmentEnds.firstIndex { $0 < y0 - 2 } ?? segmentEnds.count
                if lane >= 3 { lane = 2 }
                if lane == segmentEnds.count { segmentEnds.append(y1) } else { segmentEnds[lane] = max(segmentEnds[lane], y1) }
                segments.append(PlacedMark(id: g.key, y: y0 + 2, height: y1 - y0 - 4, lane: lane, color: .protocolSegment,
                                           text: g.help, focused: g.focused, label: g.label, dashed: g.prompt,
                                           caption: g.caption, layer: g.layer, item: g.item, reference: g.reference))
            }
            guard stripes != lastStripes || turns != lastTurns || segments != lastSegments else { return }
            lastStripes = stripes
            lastTurns = turns
            lastSegments = segments
            // Not during a view update.
            DispatchQueue.main.async { [weak self] in self?.parent?.onPlaced(stripes, turns, segments) }
        }

        func scrollToCentre(_ range: NSRange, in tv: NSTextView, flash: Bool) {
            guard let lm = tv.layoutManager, let tc = tv.textContainer else { return }
            lm.ensureLayout(for: tc)
            let glyphs = lm.glyphRange(forCharacterRange: range, actualCharacterRange: nil)
            var rect = lm.boundingRect(forGlyphRange: glyphs, in: tc)
            rect.origin.y += tv.textContainerInset.height
            let visible = tv.visibleRect.height > 0 ? tv.visibleRect.height : 600
            let pad = max(0, (visible - min(rect.height, visible)) / 2)
            tv.scrollToVisible(rect.insetBy(dx: 0, dy: -pad))
            if flash { tv.showFindIndicator(for: range) }
        }

        func scrollToTop(_ offset: Int, in tv: NSTextView) {
            guard let lm = tv.layoutManager, let tc = tv.textContainer else { return }
            lm.ensureLayout(for: tc)
            let glyph = lm.glyphIndexForCharacter(at: offset)
            let line = lm.lineFragmentRect(forGlyphAt: glyph, effectiveRange: nil)
            tv.scroll(NSPoint(x: 0, y: max(0, line.minY + tv.textContainerInset.height - 12)))
        }

        func reportPosition(_ tv: NSTextView) {
            let visible = tv.visibleRect
            guard visible.height > 0 else { return }
            let index = tv.characterIndexForInsertion(at: NSPoint(x: 10, y: visible.minY + tv.textContainerInset.height + 4))
            parent?.onPosition(index)
        }

        /// Context-menu items for the selection under the pointer.
        func menuItems() -> [NSMenuItem] {
            parent?.model.documentMenuItems() ?? []
        }

        func textViewDidChangeSelection(_ notification: Notification) {
            guard !programmatic, let tv = notification.object as? NSTextView else { return }
            let range = tv.selectedRange()
            // A double-click the text view took itself, selecting a word: if
            // it was on a coded selection, it shows the open codes in the
            // chart instead. (CodingNSTextView.mouseDown is the first way in;
            // this catches a double-click that didn't come through it.)
            if range.length > 0, let event = NSApp.currentEvent, event.type == .leftMouseDown,
               event.clickCount == 2, event.window === tv.window,
               let parent, parent.onDoubleClick(range.location) {
                programmatic = true
                tv.setSelectedRange(NSRange(location: range.location, length: 0))
                programmatic = false
                return
            }
            let spans = range.length > 0 ? [TextSpan(start: range.location, length: range.length)] : []
            // Defer: SwiftUI state must not change during a view update.
            DispatchQueue.main.async { [weak self] in
                guard let parent = self?.parent else { return }
                parent.onSelection(spans)
                if range.length == 0 {
                    parent.onClick(range.location)
                }
                parent.onPosition(range.location)
            }
        }
    }
}
