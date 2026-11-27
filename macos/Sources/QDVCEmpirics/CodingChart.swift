import AppKit
import EmpiricsCore
import SwiftUI

/// Reports › Inductive Coding Chart: the active layer's empirical files on the
/// left, linked (M:N) to the open codes with evidence in them, linked to
/// the theorising codes they are evidence for; theorising codes built on other theorising
/// codes sit further right.
///
/// Reports › Interactions Chart: researchers on the left, empirical files in
/// the middle, interviewees on the right, linked where a person is assigned
/// to one of a file's speakers: who has crossed paths with whom, and where.
///
/// Every item is as many lines tall as the toolbar's Lines menu says (icon,
/// title, working identifier). Click an item to see it in the inspector and
/// light up what it is linked to; double-click to open it. Either chart can
/// open in a window of its own (Open in New Window); while it is there, its
/// page in the main window says so, and closing the window brings it back.
///
/// Like every page, it starts with its scrolling content at the top, with
/// the bar below (docs/MAINTENANCE.md §Layout).
struct ChartPageHost: View {
    @Environment(AppModel.self) private var model
    let kind: ChartKind

    var body: some View {
        if model.poppedOut.contains(kind) {
            ContentUnavailableView {
                Label("The \(kind.title) Is in Its Own Window", systemImage: "macwindow")
            } description: {
                Text("Close that window to bring the chart back here.")
            } actions: {
                Button("Show Window") { model.showChartWindow(kind) }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            ChartPage(kind: kind, inOwnWindow: false).id(kind)
        }
    }
}

/// A chart's own window (EmpiricsApp): the chart, without the main window
/// around it. Closing it puts the chart back in the main window.
struct ChartWindowContent: View {
    @Environment(AppModel.self) private var model
    let kind: ChartKind

    var body: some View {
        Group {
            if model.isOpen {
                ChartPage(kind: kind, inOwnWindow: true)
            } else {
                ContentUnavailableView("No Project Open", systemImage: kind.symbol,
                                       description: Text("Open a project, then open the chart from its page."))
            }
        }
        .navigationTitle(kind.title)
        .navigationSubtitle(model.isOpen ? model.project.settings.title : "")
        .background(WindowReader(model: model, role: .chart(kind)))
    }
}

struct ChartPage: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    let kind: ChartKind
    /// In its own window: its selection is its own (the main window's
    /// inspector doesn't follow it), and opening an item brings the main
    /// window forward.
    let inOwnWindow: Bool
    @State private var includeUnlinked = false
    @State private var ownSelection: String?
    @State private var flash: ChartFlash?

    static let nodeWidth: CGFloat = 220
    /// One line: the item's frame around the callout font's line.
    static let nodeHeight: CGFloat = 26
    /// Each further line (the callout font's line height, rounded up).
    static let lineStep: CGFloat = ceil(NSLayoutManager().defaultLineHeight(for: .systemFont(ofSize: NSFont.systemFontSize - 1)))
    static let rowGap: CGFloat = 8
    static let columnGap: CGFloat = 96
    static let headerHeight: CGFloat = 34
    static let margin: CGFloat = 20

    static func nodeHeight(lines: Int) -> CGFloat {
        nodeHeight + CGFloat(max(0, lines - 1)) * lineStep
    }

    func makeChart() -> CodingChart {
        switch kind {
        case .coding:
            return CodingChart.make(model.project, layer: model.inductiveLayer?.key ?? "", includeUnlinked: includeUnlinked)
        case .interactions:
            // Speakers as the files show them, matched by name or saved.
            return InteractionsChart.make(model.project, speakers: model.speakersByFile(),
                                          includeUnlinked: includeUnlinked)
        }
    }

    var selection: Binding<String?> {
        if inOwnWindow { return $ownSelection }
        let model = model
        return Binding(get: { model.tableSelection }, set: { model.tableSelection = $0 })
    }

    var body: some View {
        let chart = makeChart()
        VStack(spacing: 0) {
            if chart.columns.allSatisfy(\.isEmpty) {
                empty(chart)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ChartCanvas(model: model, kind: kind, chart: chart, selection: selection, flash: flash,
                            lines: model.rowLines, inOwnWindow: inOwnWindow)
            }
            footer(chart)
        }
        .onAppear { takeFlash() }
        .onChange(of: model.chartFlash?.revision) { _, _ in takeFlash() }
    }

    /// Takes a flash request for this chart: shows what it asks for (with
    /// the unlinked items, if it is one of them) and hands it to the canvas.
    func takeFlash() {
        guard let request = model.chartFlash, request.chart == kind else { return }
        model.consumeFlash(request.revision)
        let shown = Set(makeChart().columns.flatMap { $0 })
        if !includeUnlinked, request.keys.contains(where: { !shown.contains($0) }) { includeUnlinked = true }
        flash = request
    }

    @ViewBuilder
    func empty(_ chart: CodingChart) -> some View {
        switch kind {
        case .coding:
            let layerName = model.inductiveLayer?.name ?? "this layer"
            ContentUnavailableView("Nothing to Chart Yet", systemImage: kind.symbol,
                                   description: Text(chart.unlinked > 0
                                       ? "Nothing in \(layerName) is linked yet. Apply open codes to text, and build theorising codes from them."
                                       : "Apply open codes to text in \(layerName), and build theorising codes from them."))
        case .interactions:
            ContentUnavailableView("No Interactions Yet", systemImage: kind.symbol,
                                   description: Text("Assign each transcript's speakers to researchers and interviewees (in a file's inspector), and who met whom, in which file, shows here."))
        }
    }

    func footer(_ chart: CodingChart) -> some View {
        VStack(spacing: 0) {
            Divider()
            HStack(spacing: 10) {
                if kind == .coding {
                    LayerMenu(model: model)
                        .fixedSize()
                }
                Toggle("Show Unlinked Items", isOn: $includeUnlinked)
                    .toggleStyle(.checkbox)
                    .help(kind == .coding
                          ? "Also show empirical files, open codes and theorising codes that nothing links to yet"
                          : "Also show researchers, empirical files and interviewees that no speaker links to yet")
                Spacer(minLength: 8)
                Text(summary(chart))
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
                    .lineLimit(1)
                if !inOwnWindow {
                    Button {
                        openWindow(id: kind.windowID)
                    } label: {
                        Label("Open in New Window", systemImage: "macwindow.badge.plus")
                    }
                    .help("Show the chart in a window of its own (close that window to bring it back here)")
                }
            }
            .controlSize(.small)
            .padding(8)
        }
    }

    func summary(_ chart: CodingChart) -> String {
        func count(_ n: Int, _ noun: String) -> String { "\(n) \(noun)\(n == 1 ? "" : "s")" }
        let first = chart.columns.first?.count ?? 0
        let second = chart.columns.count > 1 ? chart.columns[1].count : 0
        let rest = chart.columns.dropFirst(2).reduce(0) { $0 + $1.count }
        var text: String
        switch kind {
        case .coding:
            text = "\(count(first, "file")) · \(second) open · \(count(rest, "theorising code"))"
        case .interactions:
            text = "\(count(first, "researcher")) · \(count(second, "file")) · \(count(rest, "interviewee"))"
        }
        if chart.unlinked > 0, !includeUnlinked { text += " · \(chart.unlinked) unlinked not shown" }
        return text
    }
}

/// The chart itself: column headings, Bézier links in a Canvas, and the
/// items. (Takes the model directly: its items carry context menus.)
struct ChartCanvas: View {
    let model: AppModel
    let kind: ChartKind
    let chart: CodingChart
    var selection: Binding<String?>
    var flash: ChartFlash?
    var lines: Int
    var inOwnWindow: Bool
    @State private var flashing: Set<String> = []
    @State private var flashOn = false

    typealias P = ChartPage

    struct Layout {
        var frames: [String: CGRect] = [:]
        var size: CGSize = .zero
        var headers: [(title: String, x: CGFloat)] = []
    }

    static func titles(_ kind: ChartKind, columns: Int) -> [String] {
        switch kind {
        case .coding:
            return (0..<columns).map { (c: Int) -> String in
                switch c {
                case 0: return "Empirical Files"
                case 1: return "Open Codes"
                default: return columns > 3 ? "Theorising Codes · Level \(c - 1)" : "Theorising Codes"
                }
            }
        case .interactions:
            return Array(["Researchers", "Empirical Files", "Interviewees"].prefix(columns))
        }
    }

    static func layout(_ chart: CodingChart, kind: ChartKind, lines: Int) -> Layout {
        var l = Layout()
        let nodeHeight = P.nodeHeight(lines: lines)
        let tallest = chart.columns.map(\.count).max() ?? 0
        let fullHeight = CGFloat(tallest) * (nodeHeight + P.rowGap) - P.rowGap
        let headings = titles(kind, columns: chart.columns.count)
        for (c, column) in chart.columns.enumerated() {
            let x = P.margin + CGFloat(c) * (P.nodeWidth + P.columnGap)
            let height = CGFloat(column.count) * (nodeHeight + P.rowGap) - P.rowGap
            let top = P.margin + P.headerHeight + max(0, (fullHeight - height) / 2)
            for (r, key) in column.enumerated() {
                l.frames[key] = CGRect(x: x, y: top + CGFloat(r) * (nodeHeight + P.rowGap),
                                       width: P.nodeWidth, height: nodeHeight)
            }
            l.headers.append((c < headings.count ? headings[c] : "", x))
        }
        l.size = CGSize(width: P.margin * 2 + CGFloat(chart.columns.count) * (P.nodeWidth + P.columnGap) - P.columnGap,
                        height: P.margin * 2 + P.headerHeight + max(0, fullHeight))
        return l
    }

    var body: some View {
        let layout = Self.layout(chart, kind: kind, lines: lines)
        let selected = selection.wrappedValue.flatMap { layout.frames[$0] != nil ? $0 : nil }
        let lit: Set<String> = selected.map { chart.connected(to: $0) } ?? []
        ScrollViewReader { proxy in
            ScrollView([.horizontal, .vertical]) {
                ZStack(alignment: .topLeading) {
                    // Clicking the background clears the selection.
                    Color(nsColor: .textBackgroundColor)
                        .contentShape(Rectangle())
                        .onTapGesture { selection.wrappedValue = nil }
                    links(layout, lit: lit, selected: selected)
                        .allowsHitTesting(false)
                    // Where each item is, for scrolling to it: placed (not
                    // offset), so the scroll view knows where they are.
                    ForEach(Array(layout.frames.keys).sorted(), id: \.self) { key in
                        if let frame = layout.frames[key] {
                            Color.clear
                                .frame(width: frame.width, height: frame.height)
                                .id(key)
                                .position(x: frame.midX, y: frame.midY)
                                .allowsHitTesting(false)
                        }
                    }
                    ForEach(Array(layout.headers.enumerated()), id: \.offset) { _, h in
                        Text(h.title)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .frame(width: P.nodeWidth, alignment: .leading)
                            .offset(x: h.x + 4, y: P.margin)
                    }
                    ForEach(chart.columns.flatMap { $0 }, id: \.self) { key in
                        if let frame = layout.frames[key] {
                            ChartNode(model: model, key: key, lines: lines, selected: key == selected,
                                      dimmed: selected != nil && !lit.contains(key),
                                      flashing: flashOn && flashing.contains(key),
                                      onSelect: { selection.wrappedValue = key },
                                      onOpen: { open(key) })
                                .frame(width: frame.width, height: frame.height)
                                .offset(x: frame.minX, y: frame.minY)
                        }
                    }
                }
                .frame(width: layout.size.width, height: layout.size.height, alignment: .topLeading)
            }
            .background(Color(nsColor: .textBackgroundColor))
            .task(id: flash?.revision ?? 0) {
                guard let request = flash, let first = request.keys.first(where: { layout.frames[$0] != nil })
                    ?? request.keys.first else { return }
                // Let the page (and any items just let in) settle first.
                try? await Task.sleep(nanoseconds: 120_000_000)
                selection.wrappedValue = first
                withAnimation(.easeInOut(duration: 0.35)) { proxy.scrollTo(first, anchor: .center) }
                flashing = Set(request.keys)
                for step in 0..<6 {
                    withAnimation(.easeInOut(duration: 0.18)) { flashOn = step % 2 == 0 }
                    try? await Task.sleep(nanoseconds: 300_000_000)
                }
                flashOn = false
                flashing = []
            }
        }
    }

    func open(_ key: String) {
        if inOwnWindow { model.openKeyInMainWindow(key) } else { model.openKey(key) }
    }

    func links(_ layout: Layout, lit: Set<String>, selected: String?) -> some View {
        let edges = chart.edges
        let colours: [String: Color] = Dictionary(uniqueKeysWithValues: edges.map(\.to).uniqued().compactMap { k in
            model.project.code(k).map { (k, $0.color) }
        })
        return Canvas { context, _ in
            for e in edges {
                guard let a = layout.frames[e.from], let b = layout.frames[e.to] else { continue }
                let start = CGPoint(x: a.maxX, y: a.midY)
                let end = CGPoint(x: b.minX, y: b.midY)
                let dx = max(40, (end.x - start.x) / 2)
                var path = Path()
                path.move(to: start)
                path.addCurve(to: end, control1: CGPoint(x: start.x + dx, y: start.y),
                              control2: CGPoint(x: end.x - dx, y: end.y))
                let on = selected != nil && lit.contains(e.from) && lit.contains(e.to)
                let colour = colours[e.to] ?? .gray
                if selected == nil {
                    context.stroke(path, with: .color(colour.opacity(0.45)), lineWidth: 1.2)
                } else if on {
                    context.stroke(path, with: .color(colour.opacity(0.95)), lineWidth: 2.2)
                } else {
                    context.stroke(path, with: .color(Color.gray.opacity(0.12)), lineWidth: 1)
                }
            }
        }
        .frame(width: layout.size.width, height: layout.size.height)
    }
}

/// One item in the chart (icon, title, working identifier), as many lines
/// tall as asked, its text centred top to bottom however short it is.
struct ChartNode: View {
    let model: AppModel
    var key: String
    var lines: Int
    var selected: Bool
    var dimmed: Bool
    var flashing: Bool
    var onSelect: () -> Void
    var onOpen: () -> Void

    var body: some View {
        ItemLine(model: model, key: key, iconWidth: 16, lines: lines)
            .font(.callout)
            .padding(.horizontal, 7)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 6)
                    .fill(flashing ? Color.accentColor.opacity(0.35)
                          : selected ? Color.accentColor.opacity(0.16) : Color(nsColor: .controlBackgroundColor))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 6)
                    .strokeBorder(flashing || selected ? Color.accentColor : Color.primary.opacity(0.14),
                                  lineWidth: flashing ? 2.5 : selected ? 1.5 : 0.5)
            )
            .opacity(dimmed && !flashing ? 0.35 : 1)
            .contentShape(Rectangle())
            .onTapGesture(count: 2) { onOpen() }
            .simultaneousGesture(TapGesture().onEnded { onSelect() })
            .contextMenu {
                Button("Open") { onOpen() }
                if let item = model.item(forKey: key) {
                    Button("Add to Working Area") { model.addToWorkingArea(item) }
                        .disabled(model.workingArea.contains(item))
                }
            }
    }
}

extension Sequence where Element: Hashable {
    /// The elements in order, without repeats.
    func uniqued() -> [Element] {
        var seen = Set<Element>()
        return filter { seen.insert($0).inserted }
    }
}
